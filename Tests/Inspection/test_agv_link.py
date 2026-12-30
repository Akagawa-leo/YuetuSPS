"""Local loopback only. Run with --serve to supply the Unity -AgvMock demo."""
import json
import queue
import subprocess
import sys
import threading
import time
import unittest
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def training_heartbeat(action):
    # Same three fields as the supplied vehicle capture, with synthetic values.
    return dict(isRunning=action != "stop", currentPosition=9.3782016, sysTime="2026-01-01 12:00:00")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.answer("heartbeat")

    def do_POST(self):
        self.answer(self.path.split("/")[-1])

    def answer(self, action):
        s = self.server
        prefix = "/prod-api" if s.mode == "stand" else ""
        if (action not in ("heartbeat", "stop", "forward", "backward")
                or self.path != prefix + "/agv/movement/" + action
                or self.command != ("GET" if action == "heartbeat" else "POST")):
            self.send_error(404)
            return
        if action != "heartbeat":
            s.log.append(action)
            if s.demo:
                print("模拟小车", action, flush=True)
            s.direction = action
        state = s.feedback(s.direction)
        if s.mode == "http":
            data = dict(connectionMode=s.mode, upstream=dict(
                code=500 if action == s.reject else 200, data=state))
        else:
            data = dict(connectionMode=s.mode, **state)
        payload = dict(code=200, data=data)
        if s.mode == "stand":
            payload = dict(code=500 if action == s.reject else 200, data=state)
        body = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def server(port=0):
    srv = HTTPServer(("127.0.0.1", port), Handler)
    srv.log = []
    srv.mode = "mock"
    srv.demo = bool(port)
    srv.direction = "stop"
    srv.feedback = lambda action: dict(isRunning=action != "stop", direction=action)
    srv.reject = None
    return srv


class LinkTest(unittest.TestCase):
    def setUp(self):
        self.s = server()
        threading.Thread(target=self.s.serve_forever, args=(.02,), daemon=True).start()
        self.addCleanup(self.s.server_close)
        self.addCleanup(self.s.shutdown)
        self.lines = queue.Queue()

    def start(self, mode="mock"):
        # Inject only the OS-allocated loopback port. Never use an existing AGV backend.
        code = "import sys,agv_link; agv_link.main(sys.argv[1], int(sys.argv[2]))"
        if mode in ("stand","sim"):
            code = """
import sys, agv_link, os, http.client
os.environ["YUETU_AGV_HOST"] = "192.168.77.123"
connection = http.client.HTTPConnection
def local_only(host, port, timeout):
    assert sys.argv[1] == "stand" and host == "192.168.77.123" and port == 80
    return connection("127.0.0.1", int(sys.argv[2]), timeout=timeout)
http.client.HTTPConnection = local_only
agv_link.main(sys.argv[1])
"""
        self.proc = subprocess.Popen([sys.executable,"-B","-u","-c",code,mode,str(self.s.server_port)],
                                     cwd=ROOT/"tools", stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.addCleanup(self.end)
        def receive():
            for line in self.proc.stdout:
                self.lines.put(line.decode().strip())
        self.reader = threading.Thread(target=receive, daemon=True)
        self.reader.start()
        self.send("0 stop")

    def end(self):
        self.proc.stdin.close()
        self.proc.wait(timeout=5)
        self.reader.join(timeout=1)
        self.proc.stdout.close()

    def send(self, command):
        self.proc.stdin.write((command+"\n").encode())
        self.proc.stdin.flush()

    def expect(self, prefix):
        deadline = time.monotonic()+3
        while time.monotonic()<deadline:
            line = self.lines.get(timeout=3)
            if line.startswith(prefix):
                return
            self.assertFalse(line.startswith("fault"), line)
        self.fail(prefix)

    def test_round_trip(self):
        self.start()
        for command, reply in [("0 stop","stop 0"),("1 forward","forward 0"),
                               ("2 stop","stop 2"),("3 forward","forward 2"),
                               ("4 stop","stop 4"),("5 backward","backward 4")]:
            self.send(command)
            self.expect(reply)
        self.proc.stdin.close()
        self.expect("closed stopped")
        self.assertEqual(self.s.log, ["stop","forward","stop","forward","stop","backward","stop"])

    def test_stop_barrier_survives_queued_resume(self):
        self.start()
        self.expect("stop 0")
        self.send("1 forward")
        self.expect("forward 0")
        self.send("2 stop\n3 backward")
        self.expect("backward 2")
        self.assertEqual(self.s.log, ["stop","forward","stop","backward"])

    def test_stall(self):
        self.start()
        self.expect("stop 0")
        self.send("1 forward")
        self.expect("forward 0")
        self.expect("fault")
        self.expect("closed stopped")
        self.assertEqual(self.s.log, ["stop","forward","stop"])

    def test_vehicle_error_inside_success(self):
        self.s.mode = "http"
        self.s.reject = "forward"
        self.start("http")
        self.expect("stop 0")
        self.send("1 forward")
        self.expect("fault vehicle_rejected")
        self.expect("closed stopped")
        self.assertEqual(self.s.log, ["stop","forward","stop"])

    def test_external_stop_never_restarts(self):
        self.s.mode = "http"
        self.start("http")
        self.expect("stop 0")
        self.send("1 forward")
        self.expect("forward 0")
        self.s.direction = "stop"
        self.expect("fault running_mismatch")
        self.expect("closed stopped")
        self.assertEqual(self.s.log, ["stop","forward","stop"])

    def test_mock_does_not_write_real_gateway(self):
        self.s.mode = "http"
        self.start()
        self.expect("fault wrong_mode")
        self.proc.wait(timeout=2)
        self.assertEqual(self.s.log, [])

    def test_rejected_stop_blocks_motion_and_retries(self):
        self.s.mode = "http"
        self.s.reject = "stop"
        self.start("http")
        self.send("1 forward")
        self.expect("fault vehicle_rejected")
        self.expect("fault stop_unconfirmed")
        self.assertEqual(self.s.log, ["stop"]*4)

    def test_builtin_sim_never_uses_http(self):
        self.start("sim")
        self.expect("stop 0")
        self.send("1 forward")
        self.expect("forward 0")
        self.proc.stdin.close()
        self.expect("closed stopped")
        self.assertEqual(self.s.log, [])

    def test_stand_roundtrip_without_java(self):
        self.s.mode = "stand"
        self.start("stand")
        self.expect("stop 0")
        self.send("1 forward")
        self.expect("forward 0")
        self.send("2 stop")
        self.expect("stop 2")
        self.send("3 backward")
        self.expect("backward 2")
        self.proc.stdin.close()
        self.expect("closed stopped")
        self.assertEqual(self.s.log, ["stop","forward","stop","backward","stop"])

    def test_stand_rejects_motion_error(self):
        self.s.mode = "stand"
        self.s.reject = "forward"
        self.start("stand")
        self.expect("stop 0")
        self.send("1 forward")
        self.expect("fault backend_rejected")
        self.expect("closed stopped")
        self.assertEqual(self.s.log, ["stop","forward","stop"])

    def test_stand_three_field_heartbeat_round_trip(self):
        self.s.mode = "stand"
        self.s.feedback = training_heartbeat
        self.start("stand")
        self.expect("stop 0")
        for command, reply in [("1 forward", "forward 0"), ("2 stop", "stop 2"),
                               ("3 forward", "forward 2"), ("4 backward", "backward 2"),
                               ("5 stop", "stop 5")]:
            self.send(command)
            self.expect(reply)
        self.assertEqual(self.s.log, ["stop", "forward", "stop", "forward", "stop", "backward", "stop"])

    def test_gateway_three_field_heartbeat_external_stop(self):
        self.s.mode = "http"
        self.s.feedback = training_heartbeat
        self.start("http")
        self.expect("stop 0")
        self.send("1 forward")
        self.expect("forward 0")
        self.s.direction = "stop"
        self.expect("fault running_mismatch")
        self.expect("closed stopped")
        self.assertEqual(self.s.log, ["stop", "forward", "stop"])

    def test_stand_must_confirm_running(self):
        self.s.mode = "stand"
        self.s.feedback = lambda action: training_heartbeat("stop")
        self.start("stand")
        self.expect("stop 0")
        self.send("1 forward")
        self.expect("fault running_mismatch")
        self.expect("closed stopped")
        self.assertEqual(self.s.log, ["stop", "forward", "stop"])

    def test_stand_does_not_reverse_until_stopped(self):
        self.s.mode = "stand"
        self.s.feedback = training_heartbeat
        self.start("stand")
        self.expect("stop 0")
        self.send("1 forward")
        self.expect("forward 0")
        self.s.feedback = lambda action: training_heartbeat("forward")
        self.send("2 backward")
        self.expect("fault running_mismatch")
        self.expect("fault stop_unconfirmed")
        self.assertEqual(self.s.log, ["stop", "forward"] + ["stop"] * 4)

    def test_stand_non_boolean_running_rejected(self):
        self.s.mode = "stand"
        self.s.feedback = lambda action: dict(isRunning="false")
        self.start("stand")
        self.expect("fault invalid_heartbeat")
        self.proc.wait(timeout=2)
        self.assertEqual(self.s.log, [])

    def test_stand_explicit_opposite_direction_still_stops(self):
        self.s.mode = "stand"
        self.s.feedback = lambda action: dict(training_heartbeat(action),
                                              moveDirection="backward" if action == "forward" else action)
        self.start("stand")
        self.expect("stop 0")
        self.send("1 forward")
        self.expect("fault direction_mismatch")
        self.expect("closed stopped")
        self.assertEqual(self.s.log, ["stop", "forward", "stop"])

    def test_stand_conflicting_directions_stop(self):
        self.s.mode = "stand"
        self.s.feedback = lambda action: dict(training_heartbeat(action), direction=action,
                                              drivingDirection="forward" if action == "backward" else action)
        self.start("stand")
        self.expect("stop 0")
        self.send("1 backward")
        self.expect("fault direction_conflict")
        self.expect("closed stopped")
        self.assertEqual(self.s.log, ["stop", "backward", "stop"])

    def test_read_only_probe_does_not_invent_direction_or_send_post(self):
        self.s.mode = "http"
        self.s.feedback = training_heartbeat
        code = ("import sys,agv_link; "
                "sys.exit(agv_link.heartbeat_only(agv_link.Gateway('http', int(sys.argv[1]))))")
        out = subprocess.check_output([sys.executable, "-B", "-c", code, str(self.s.server_port)],
                                      cwd=ROOT/"tools", timeout=3)
        result = json.loads(out)
        self.assertEqual(result["heartbeat"], "ok")
        self.assertIsNone(result["direction"])
        self.assertEqual(result["state"], training_heartbeat("stop"))
        self.assertEqual(self.s.log, [])


if __name__ == "__main__":
    if "--serve" in sys.argv:
        with server(8088) as mock:
            print("Mock only: 127.0.0.1:8088", flush=True)
            mock.serve_forever()
    else:
        unittest.main()
