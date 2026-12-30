"""Unity pipe relay for the built-in simulator, wheel stand and legacy AGV service."""
import argparse
import http.client
import ipaddress
import json
import os
import sys
import threading
import time

LEASE = 0.8
POLL = 0.25
DIRECTION_FIELDS = ("direction", "moveDirection", "drivingDirection")


def direction_of(data):
    """Only return direction reported by the controller, never the requested action."""
    values = set()
    for field in DIRECTION_FIELDS:
        raw = data.get(field)
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            continue
        value = raw.strip().lower() if isinstance(raw, str) else None
        if value not in ("forward", "backward", "stop"):
            raise ValueError("direction_unknown_" + field)
        values.add(value)
    if len(values) > 1:
        raise ValueError("direction_conflict")
    return next(iter(values), None)


def check_heartbeat(data, expected=None):
    if not isinstance(data, dict) or type(data.get("isRunning")) is not bool:
        raise ValueError("invalid_heartbeat")
    running = data["isRunning"]
    if expected is not None and running != (expected != "stop"):
        raise ValueError("running_mismatch")
    actual = direction_of(data)
    if actual is not None:
        if running != (actual != "stop"):
            raise ValueError("direction_conflict")
        if expected is not None and actual != expected:
            raise ValueError("direction_mismatch")
    return actual


def heartbeat_summary(data):
    if not isinstance(data, dict):
        return {}
    return {k: data[k] for k in ("isRunning", *DIRECTION_FIELDS, "currentPosition", "sysTime")
            if k in data}


def stand_host(value):
    ip = ipaddress.IPv4Address(value)
    if not any(ip in ipaddress.ip_network(block) for block in
               ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")):
        raise ValueError("private_vehicle_ip_required")
    return str(ip)


class Gateway:
    def __init__(self, mode, port=None):
        self.mode = mode
        self.host, self.port = "127.0.0.1", port or 8088
        self.prefix = ""
        self.simulated = "stop"
        self.last_state = None
        if mode == "stand":
            self.host = stand_host(os.environ.get("YUETU_AGV_HOST", ""))
            self.port = 80
            self.prefix = "/prod-api"
        elif mode not in ("sim", "mock", "http"):
            raise ValueError("unknown_mode")

    def request(self, action):
        if action not in ("heartbeat", "stop", "forward", "backward"):
            raise ValueError("invalid_action")
        if self.mode == "sim":
            if action != "heartbeat":
                self.simulated = action
            return dict(isRunning=self.simulated != "stop", direction=self.simulated)
        conn = http.client.HTTPConnection(self.host, self.port, timeout=0.4)
        try:
            method = "GET" if action == "heartbeat" else "POST"
            conn.request(method, self.prefix + "/agv/movement/" + action)
            response = conn.getresponse()
            if response.status != 200:
                raise ValueError("HTTP_" + str(response.status))
            result = json.loads(response.read(65537))
        except TimeoutError as exc:
            raise TimeoutError(action + "_timeout") from exc
        except http.client.RemoteDisconnected as exc:
            raise ConnectionError(action + "_empty_reply") from exc
        finally:
            conn.close()
        if not isinstance(result, dict) or result.get("code") != 200:
            raise ValueError("backend_rejected")
        data = result.get("data")
        if self.mode == "stand":
            return data
        if not isinstance(data, dict) or data.get("connectionMode") != self.mode:
            raise ValueError("wrong_mode")
        if self.mode == "http":
            upstream = data.get("upstream")
            if not isinstance(upstream, dict) or upstream.get("code") != 200:
                raise ValueError("vehicle_rejected")
            return upstream.get("data")
        return data

    def initial_heartbeat(self):
        # Only retry the first read. Never repeat a drive command.
        try:
            return self.request("heartbeat")
        except (TimeoutError, ConnectionError):
            if self.mode != "stand":
                raise
            return self.request("heartbeat")

    def verify(self, action):
        self.last_state = self.request("heartbeat")
        actual = check_heartbeat(self.last_state, action)
        # The training vehicle reports only isRunning, currentPosition and sysTime.
        if actual is None and action != "stop" and self.mode not in ("stand", "http"):
            raise ValueError("direction_missing")

    def command(self, action):
        self.request(action)
        self.verify(action)


class Commands:
    """Coalesce motion requests, but never drop an intervening stop."""
    def __init__(self):
        self.lock = threading.Condition()
        self.last = time.monotonic()
        self.desired = "stop"
        self.stop_id = 0
        self.closed = False

    def receive(self, line):
        seq, action = line.split()
        seq = int(seq)
        if action not in ("stop", "forward", "backward"):
            raise ValueError("bad_command")
        with self.lock:
            now = time.monotonic()
            if now - self.last > LEASE:
                raise TimeoutError("unity_timeout")
            self.last = now
            if action == "stop":
                self.stop_id = seq
            self.desired = action
            self.lock.notify()

    def read(self):
        try:
            for line in iter(sys.stdin.buffer.readline, b""):
                self.receive(line.decode("utf-8-sig"))
        finally:
            with self.lock:
                self.closed = True
                self.lock.notify()


def follow(gateway, commands, report):
    current = None
    stopped = -1
    check_at = 0
    while True:
        with commands.lock:
            now = time.monotonic()
            if commands.closed:
                return
            if now - commands.last > LEASE:
                raise TimeoutError("unity_timeout")
            target, barrier = commands.desired, commands.stop_id
            if stopped != barrier or (current != "stop" and current != target):
                target = "stop"
            elif target == current and now < check_at:
                commands.lock.wait(min(check_at - now, LEASE - (now - commands.last)))
                continue
        if target != current or barrier != stopped:
            gateway.command(target)
            current = target
            if current == "stop":
                stopped = barrier
        else:
            gateway.verify(current)
        # The pipe acknowledges Unity's command and run state, not measured heading.
        report(current + " " + str(stopped))
        check_at = time.monotonic() + POLL


def fault_message(exc, gateway):
    reason = str(exc) if isinstance(exc, (ValueError, TimeoutError, ConnectionError)) else type(exc).__name__
    if reason.startswith(("direction_", "running_", "invalid_heartbeat")):
        reason += " " + json.dumps(heartbeat_summary(gateway.last_state), ensure_ascii=True)[:300]
    return "fault " + reason


def run(gateway, commands, report):
    # A mock rehearsal must not write to a backend configured for the real car.
    try:
        initial = gateway.initial_heartbeat()
        gateway.last_state = initial
        if not isinstance(initial, dict) or type(initial.get("isRunning")) is not bool:
            raise ValueError("invalid_heartbeat")
    except Exception as exc:
        report(fault_message(exc, gateway))
        return
    try:
        follow(gateway, commands, report)
    except Exception as exc:
        report(fault_message(exc, gateway))
    finally:
        for _ in range(3):
            try:
                gateway.command("stop")
                report("closed stopped")
                break
            except Exception:
                time.sleep(0.1)
        else:
            report("fault stop_unconfirmed")


def send(line):
    try:
        print(line, flush=True)
    except OSError:
        pass


def main(mode, port=None):
    mailbox = Commands()
    threading.Thread(target=mailbox.read, daemon=True).start()
    run(Gateway(mode, port), mailbox, send)
    # Do not wait for a blocked stdin reader after the final stop attempt.
    os._exit(0)


def heartbeat_only(probe):
    """Single read for the field diagnostic tool. No control loop or stop POST."""
    start = time.monotonic()
    try:
        probe.last_state = data = probe.request("heartbeat")
        actual = check_heartbeat(data)
        print(json.dumps(dict(host=probe.host, fields=list(data), state=heartbeat_summary(data),
                              heartbeat="ok", direction=actual,
                              ms=round((time.monotonic()-start)*1000))))
        return 0
    except (OSError, ValueError, http.client.HTTPException) as exc:
        print(json.dumps(dict(host=probe.host, error=fault_message(exc, probe))))
        return 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("sim", "stand", "mock", "http"), required=True)
    parser.add_argument("--heartbeat-only", action="store_true",
                        help="Read one heartbeat without starting the control loop")
    args = parser.parse_args()
    if args.heartbeat_only:
        try:
            probe = Gateway(args.mode)
        except ValueError:
            sys.exit("invalid_private_ipv4")
        sys.exit(heartbeat_only(probe))
    main(args.mode)
