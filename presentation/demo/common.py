"""Shared telemetry emitter for the FleetMesh live demo (stdlib only).

Sends newline-delimited JSON events to the laptop dashboard server, either over
TCP (``tcp://host:port``, bidirectional: the server may send control lines back)
or HTTP POST (``http://host:port/ingest``; control returned in the response body).
Sending never blocks the caller: a bounded queue drops the oldest event when the
link is down. Read-only with respect to the boards.
"""
import json
import queue
import socket
import threading
import time
import urllib.request
from urllib.parse import urlparse


class Telemetry:
    def __init__(self, url, on_control=None, hello=None, queue_size=2000):
        self.url = url
        self.on_control = on_control or (lambda msg: None)
        self.hello = hello
        self.q = queue.Queue(maxsize=queue_size)
        self.dropped = 0
        self._stop = threading.Event()
        self._thread = None
        if url:
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()

    def send(self, event):
        if not self.url:
            return
        while True:
            try:
                self.q.put_nowait(event)
                return
            except queue.Full:
                try:
                    self.q.get_nowait()
                    self.dropped += 1
                except queue.Empty:
                    pass

    def close(self, flush_s=1.0):
        deadline = time.monotonic() + flush_s
        while self.url and not self.q.empty() and time.monotonic() < deadline:
            time.sleep(0.02)
        self._stop.set()

    def _run(self):
        parsed = urlparse(self.url)
        if parsed.scheme == "tcp":
            self._run_tcp(parsed.hostname, parsed.port)
        elif parsed.scheme in ("http", "https"):
            self._run_http()
        else:
            raise ValueError(f"unsupported telemetry URL: {self.url}")

    def _run_tcp(self, host, port):
        while not self._stop.is_set():
            try:
                sock = socket.create_connection((host, port), timeout=3)
            except OSError:
                self._stop.wait(1.0)
                continue
            sock.settimeout(None)
            reader = threading.Thread(target=self._read_control, args=(sock,), daemon=True)
            reader.start()
            try:
                if self.hello:
                    sock.sendall((json.dumps(self.hello) + "\n").encode())
                while not self._stop.is_set() and reader.is_alive():
                    try:
                        event = self.q.get(timeout=0.2)
                    except queue.Empty:
                        continue
                    sock.sendall((json.dumps(event) + "\n").encode())
            except OSError:
                pass
            finally:
                try:
                    sock.close()
                except OSError:
                    pass
            self._stop.wait(0.5)

    def _read_control(self, sock):
        buffer = b""
        try:
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    return
                buffer += chunk
                while b"\n" in buffer:
                    line, buffer = buffer.split(b"\n", 1)
                    if line.strip():
                        try:
                            self.on_control(json.loads(line))
                        except ValueError:
                            pass
        except OSError:
            return

    def _run_http(self):
        first = True
        while not self._stop.is_set():
            batch = [self.hello] if (first and self.hello) else []
            first = False
            try:
                batch.append(self.q.get(timeout=0.5))
            except queue.Empty:
                pass
            while len(batch) < 100:
                try:
                    batch.append(self.q.get_nowait())
                except queue.Empty:
                    break
            if not batch:
                continue
            request = urllib.request.Request(self.url, data=json.dumps(batch).encode(),
                                             headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(request, timeout=3) as response:
                    body = json.loads(response.read() or b"{}")
                if body.get("control"):
                    self.on_control(body["control"])
            except (OSError, ValueError):
                self._stop.wait(1.0)
