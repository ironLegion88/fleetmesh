"""Workstation fake-service model: one shared fake device that serializes fake inference across processes.

`python -m fleetmesh.fake_device --port P --concurrency K` is a tiny TCP loopback server. A client sends one
line `<service_ms>` and receives `DONE` once a FIFO slot among K is free and the service time has elapsed. The
helper and the fake foreground share one device with K = 1, so borrowed work delays foreground work. That
reproduces a serial device on purpose; it is not FleetMesh behavior and is never cited as a result.
"""

import argparse
from collections import deque
import socket
import socketserver
import sys
import threading
from time import monotonic_ns, sleep


class FakeDevice:
    """FIFO device with `concurrency` slots. `log` records (ticket, start_ns, end_ns) for tests."""

    def __init__(self, port=0, concurrency=1, host="127.0.0.1"):
        if concurrency < 1:
            raise ValueError("concurrency must be at least 1")
        self.concurrency = concurrency
        self._cond = threading.Condition()
        self._waiting = deque()
        self._running = 0
        self._tickets = 0
        self.log = []
        device = self

        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                line = self.rfile.readline(32)
                try:
                    service_ms = float(line.strip())
                except ValueError:
                    return
                if not 0 <= service_ms <= 60_000:
                    return
                device.serve(service_ms)
                self.wfile.write(b"DONE\n")

        class Server(socketserver.ThreadingTCPServer):
            allow_reuse_address = True
            daemon_threads = True

        self._server = Server((host, port), Handler)
        self._thread = None

    @property
    def address(self):
        return self._server.server_address[:2]

    def serve(self, service_ms):
        with self._cond:
            ticket = self._tickets
            self._tickets += 1
            self._waiting.append(ticket)
            self._cond.wait_for(lambda: self._waiting[0] == ticket and self._running < self.concurrency)
            self._waiting.popleft()
            self._running += 1
            self._cond.notify_all()          # the next ticket may also fit when concurrency > 1
        started = monotonic_ns()
        sleep(service_ms / 1000)
        with self._cond:
            self._running -= 1
            self.log.append((ticket, started, monotonic_ns()))
            self._cond.notify_all()

    def start(self):
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True, name="fake-device")
        self._thread.start()
        return self

    def stop(self):
        self._server.shutdown()
        self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=5)


def serve_on_device(address, service_ms, timeout_s=60.0):
    """Client side: block until the device has served `service_ms`."""
    with socket.create_connection(address, timeout=timeout_s) as connection:
        connection.sendall(f"{service_ms}\n".encode())
        if connection.makefile("rb").readline().strip() != b"DONE":
            raise OSError("fake device closed the request")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="fleetmesh.fake_device", description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--concurrency", type=int, default=1)
    parser.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args(argv)
    device = FakeDevice(args.port, args.concurrency, args.host).start()
    print(f"fake device listening on {device.address[0]}:{device.address[1]}", flush=True)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        device.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
