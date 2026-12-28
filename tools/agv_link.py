"""Unity owns the pipe. Only the existing local AGV service talks to the vehicle."""
import argparse
import http.client
import json
import os
import sys
import threading
import time

LEASE = 0.8
POLL = 0.25


class Gateway:
    def __init__(self, mode, port=8088):
        self.mode = mode
        self.port = port

    def request(self, action):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=0.4)
        try:
            method = "GET" if action == "heartbeat" else "POST"
            conn.request(method, "/agv/movement/" + action)
            response = conn.getresponse()
            if response.status != 200:
                raise ValueError("HTTP_" + str(response.status))
            result = json.loads(response.read(65537))
        finally:
            conn.close()
        if result.get("code") != 200:
            raise ValueError("backend_rejected")
        data = result["data"]
        if data.get("connectionMode") != self.mode:
            raise ValueError("wrong_mode")
        if self.mode == "http":
            upstream = data.get("upstream") or {}
            if upstream.get("code") != 200:
                raise ValueError("vehicle_rejected")
            return upstream.get("data")
        return data

    def verify(self, direction):
        data = self.request("heartbeat")
        if not isinstance(data, dict) or data.get("isRunning") is not (direction != "stop"):
            raise ValueError("running_mismatch")
        if direction != "stop" and data.get("direction") != direction:
            raise ValueError("direction_mismatch")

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
        report(current + " " + str(stopped))
        check_at = time.monotonic() + POLL


def run(gateway, commands, report):
    # A mock rehearsal must not write to a backend configured for the real car.
    try:
        gateway.request("heartbeat")
    except Exception as exc:
        report("fault " + (str(exc) if isinstance(exc, ValueError) else type(exc).__name__))
        return
    try:
        follow(gateway, commands, report)
    except Exception as exc:
        report("fault " + (str(exc) if isinstance(exc, ValueError) else type(exc).__name__))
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


def main(mode, port=8088):
    mailbox = Commands()
    threading.Thread(target=mailbox.read, daemon=True).start()
    run(Gateway(mode, port), mailbox, send)
    # Do not wait for a blocked stdin reader after the final stop attempt.
    os._exit(0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("mock", "http"), required=True)
    main(parser.parse_args().mode)
