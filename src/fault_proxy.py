"""Userspace TCP fault proxy for transport-fault scenarios (Week 2, productized from the S0 spike).

It listens on 127.0.0.1 and connects upstream from a bound source address, which the helper's peer check
sees as the Pi address. Each accepted connection takes the next scripted mode:

- `pass`: forward both ways.
- `refuse`: accept, then reset at once (the client sees a failed connect, `UNAVAILABLE`).
- `refuse_window` (ms): refuse every connection arriving within `ms` of the first connection, then pass.
- `reset_after` (ms): reset both sides `ms` after the request was forwarded.
- `blackhole`: accept, read and discard, never forward.
- `delay` (ms): hold every client-to-upstream chunk for `ms`, in FIFO order.

The request counts as forwarded once the client sent at least `request_min_bytes` and then stayed quiet for
`QUIET_NS`. Script JSON: {"connections": [{"mode": "refuse"}, ...], "default": {"mode": "pass"}}. Each
connection emits one `fault` event (`hook=proxy`, `action=<mode>#<n>`).
"""

import argparse
import asyncio
import json
from pathlib import Path
import socket
import struct
import sys
import threading
from time import monotonic_ns

MODES = ("pass", "refuse", "refuse_window", "reset_after", "blackhole", "delay")
QUIET_NS = 5_000_000
NS_PER_MS = 1_000_000


class ScriptError(ValueError):
    pass


def parse_script(raw):
    if not isinstance(raw, dict) or set(raw) - {"connections", "default"}:
        raise ScriptError("script is an object with connections and default")

    def one(spec):
        if not isinstance(spec, dict) or spec.get("mode") not in MODES or set(spec) - {"mode", "ms"}:
            raise ScriptError(f"bad mode spec {spec!r}")
        needs = spec["mode"] in ("reset_after", "delay", "refuse_window")
        ms = spec.get("ms")
        if needs != (ms is not None) or (needs and (not isinstance(ms, int) or isinstance(ms, bool) or ms < 0)):
            raise ScriptError(f"mode {spec['mode']} needs exactly {'a nonnegative integer ms' if needs else 'no ms'}")
        return dict(spec)

    return ([one(spec) for spec in raw.get("connections", [])], one(raw.get("default", {"mode": "pass"})))


def _abort(writer):
    sock = writer.get_extra_info("socket")
    if sock is not None:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
    writer.transport.abort()


class FaultProxy:
    """Run with `start()`; `port` is the listening port. `emit(event_type, **fields)` receives `fault` events."""

    def __init__(self, upstream, script=None, *, listen_port=0, source="127.0.0.1", emit=None,
                 request_min_bytes=300, clock=monotonic_ns, drain_s=0.0):
        self.upstream, self.source, self.emit = upstream, source, emit
        self.connections, self.default = parse_script(script or {})
        self.request_min_bytes, self.clock, self.drain_s = request_min_bytes, clock, drain_s
        self.port = listen_port
        self.count = 0
        self._window_start = None
        self._active = set()
        self._loop = asyncio.new_event_loop()
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run, name="fault-proxy", daemon=True)

    def start(self):
        self._thread.start()
        self._ready.wait()
        return self

    def stop(self):
        async def shutdown():
            self._server.close()
            # Let delayed bytes, closes and cancels of connections whose client is gone reach the upstream before
            # the proxy exits (the harness stops it as soon as the client process ends).
            live = [task for task in self._active if not task.done()]
            if live:
                await asyncio.wait(live, timeout=self.drain_s)
            tasks = [task for task in asyncio.all_tasks() if task is not asyncio.current_task()]
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            self._loop.stop()
        asyncio.run_coroutine_threadsafe(shutdown(), self._loop)
        self._thread.join(timeout=self.drain_s + 5)
        self._loop.close()

    def _run(self):
        asyncio.set_event_loop(self._loop)
        self._server = self._loop.run_until_complete(
            asyncio.start_server(self._connection, "127.0.0.1", self.port))
        self.port = self._server.sockets[0].getsockname()[1]
        self._ready.set()
        self._loop.run_forever()

    def _record(self, spec, number, mode):
        if self.emit:
            ns = spec["ms"] * NS_PER_MS if "ms" in spec else None
            self.emit("fault", hook="proxy", action=f"{mode}#{number}", delay_ns=ns)

    async def _connection(self, client_reader, client_writer):
        task = asyncio.current_task()
        self._active.add(task)
        try:
            await self._serve(client_reader, client_writer)
        finally:
            self._active.discard(task)

    async def _serve(self, client_reader, client_writer):
        self.count += 1
        number = self.count
        spec = self.connections[number - 1] if number <= len(self.connections) else self.default
        mode = spec["mode"]
        if mode == "refuse_window":
            now = self.clock()
            self._window_start = self._window_start or now
            mode = "refuse" if now - self._window_start < spec["ms"] * NS_PER_MS else "pass"
        self._record(spec, number, mode)
        if mode == "refuse":
            _abort(client_writer)
            return
        if mode == "blackhole":
            try:
                while await client_reader.read(65536):
                    pass
            except OSError:
                pass
            client_writer.close()
            return
        try:
            upstream_reader, upstream_writer = await asyncio.open_connection(
                *self.upstream, local_addr=(self.source, 0))
        except OSError:
            _abort(client_writer)
            return
        state = {"bytes": 0, "last": 0, "forwarded": asyncio.Event()}
        delay_ns = spec["ms"] * NS_PER_MS if mode == "delay" else 0
        queue = asyncio.Queue()

        async def read_client():
            try:
                while data := await client_reader.read(65536):
                    state["bytes"] += len(data)
                    state["last"] = self.clock()
                    await queue.put((state["last"] + delay_ns, data))
            except OSError:
                pass
            await queue.put(None)

        async def write_upstream():
            while (item := await queue.get()) is not None:
                due, data = item
                wait = (due - self.clock()) / 1e9
                if wait > 0:
                    await asyncio.sleep(wait)
                try:
                    upstream_writer.write(data)
                    await upstream_writer.drain()
                except OSError:
                    return

        async def read_upstream():
            # A client that has gone must not end the connection here: its close (and any cancel before it) is
            # still in the delayed queue and reaches the helper after the same delay as the data before it.
            client_alive = True
            try:
                while data := await upstream_reader.read(65536):
                    if client_alive:
                        try:
                            client_writer.write(data)
                            await client_writer.drain()
                        except OSError:
                            client_alive = False
            except OSError:
                pass
            if not client_alive:
                await asyncio.Event().wait()        # parked until the write side finishes and cancels this task

        async def reset_later():
            while not (state["bytes"] >= self.request_min_bytes
                       and self.clock() - state["last"] >= QUIET_NS + delay_ns):
                await asyncio.sleep(0.001)
            await asyncio.sleep(spec["ms"] / 1000)
            _abort(client_writer)
            _abort(upstream_writer)

        reader = asyncio.ensure_future(read_client())
        # The connection ends when the (delayed) upstream write side drains or the upstream closes, so a
        # client close is delivered after the same delay as the data before it.
        tasks = [asyncio.ensure_future(coro) for coro in (write_upstream(), read_upstream())]
        if mode == "reset_after":
            tasks.append(asyncio.ensure_future(reset_later()))
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in (reader, *tasks):
                task.cancel()
            for writer in (client_writer, upstream_writer):
                try:
                    writer.close()
                except OSError:
                    pass


def main(argv=None):
    from .telemetry import TraceWriter

    parser = argparse.ArgumentParser(description="FleetMesh userspace TCP fault proxy (test-only)")
    parser.add_argument("--listen-port", type=int, required=True)
    parser.add_argument("--upstream-host", required=True)
    parser.add_argument("--upstream-port", type=int, required=True)
    parser.add_argument("--source", default="127.0.0.1", help="source address bound for upstream connections")
    parser.add_argument("--script", type=Path, help="proxy script JSON (default: pass everything)")
    parser.add_argument("--run-id", required=True, help="32 lowercase hex, for the fault trace")
    parser.add_argument("--ready-file", type=Path, help="written once the proxy is listening")
    parser.add_argument("--stop-file", type=Path, required=True, help="stop when this initially absent file appears")
    parser.add_argument("--allow-fault-injection", action="store_true", required=True)
    args = parser.parse_args(argv)
    if args.stop_file.exists():
        parser.error("stop file already exists")
    trace = TraceWriter("pi", args.run_id, sys.stdout, monotonic_ns)
    script = json.loads(args.script.read_text()) if args.script else None
    proxy = FaultProxy((args.upstream_host, args.upstream_port), script, listen_port=args.listen_port,
                       source=args.source, emit=trace.emit, drain_s=5.0).start()
    if args.ready_file:
        args.ready_file.write_text("ready")
    try:
        while not args.stop_file.exists():
            threading.Event().wait(0.05)
    finally:
        proxy.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
