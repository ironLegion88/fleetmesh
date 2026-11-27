"""FleetMesh demo dashboard server (laptop). FastAPI + WebSocket + event ingest.

SIMPLIFIED DEMO REQUESTER support code (real boards, not the tested runtime).
Message schema: SCHEMA.md. UI: static/index.html is a placeholder only.

  python server.py --mock                 # no boards
  python server.py                        # live: boards connect to --ingest-port (default 9100)
Then open http://localhost:8000/ ; WebSocket at ws://localhost:8000/ws .
"""
import argparse
import asyncio
import json
import os
import re
import shlex
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from mock import MockSource

HERE = Path(__file__).resolve().parent
RECORDINGS = HERE / "recordings"
POLICIES = ("LOCAL", "REMOTE", "FALLBACK")
KIND_TO_TYPE = {"request": "request", "helper": "helper", "stats": "stats", "log": "log", "hello": "source"}


class Hub:
    def __init__(self, mode):
        self.state = {"mode": mode, "running": False, "rate": 2.0, "policy": "FALLBACK", "deadline_ms": 400.0,
                      "helper_alive": True, "recording": None, "replay": None,
                      "prototype": "DEMO_FALLBACK_PROTOTYPE"}
        self.clients = set()
        self.ingest_writers = set()
        self.n = 0
        self.rec_file = None
        self.rec_start = 0.0
        self.replay_task = None
        self.live_mode = mode if mode in ("live", "mock") else "live"

    async def publish(self, type_, payload, *, ts=None):
        self.n += 1
        msg = {"type": type_, "ws_seq": self.n, "ts": ts if ts is not None else time.time()} | payload
        line = json.dumps(msg)
        if self.rec_file and type_ != "state_ack":
            self.rec_file.write(json.dumps(msg | {"rts": round(msg["ts"] - self.rec_start, 4)}) + "\n")
            self.rec_file.flush()
        dead = []
        for ws in list(self.clients):
            try:
                await ws.send_text(line)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)

    async def publish_state(self):
        await self.publish("state", {"state": self.state})

    def control_message(self):
        s = self.state
        return {"cmd": "config", "running": s["running"], "rate": s["rate"], "policy": s["policy"],
                "deadline_ms": s["deadline_ms"]}

    async def push_control(self):
        if self.state["mode"] != "live":
            return
        data = (json.dumps(self.control_message()) + "\n").encode()
        for writer in list(self.ingest_writers):
            try:
                writer.write(data)
                await writer.drain()
            except Exception:
                self.ingest_writers.discard(writer)

    async def ingest(self, event):
        if self.state["mode"] != "live" or not isinstance(event, dict):
            return
        kind = event.pop("kind", None)
        type_ = KIND_TO_TYPE.get(kind)
        if type_ is None:
            return
        if type_ == "helper":
            if event.get("event") == "stopped":
                self.state["helper_alive"] = False
                await self.publish_state()
            elif event.get("event") == "ready":
                self.state["helper_alive"] = True
                await self.publish_state()
        await self.publish(type_, event)

    async def set_mode(self, mode):
        if mode not in ("live", "mock"):
            raise HTTPException(400, "mode must be live or mock")
        await self.stop_replay()
        self.live_mode = self.state["mode"] = mode
        await self.publish_state()

    # recording ----------------------------------------------------------
    def start_recording(self, name=None):
        if self.rec_file:
            raise HTTPException(409, "already recording")
        RECORDINGS.mkdir(exist_ok=True)
        name = re.sub(r"[^A-Za-z0-9_.-]", "_", name or time.strftime("session-%Y%m%d-%H%M%S.jsonl"))
        if not name.endswith(".jsonl"):
            name += ".jsonl"
        self.rec_file = open(RECORDINGS / name, "a", encoding="utf-8")
        self.rec_start = time.time()
        self.state["recording"] = name
        return name

    def stop_recording(self):
        if self.rec_file:
            self.rec_file.close()
        self.rec_file, self.state["recording"] = None, None

    # replay -------------------------------------------------------------
    async def start_replay(self, file, speed, loop=False):
        path = (RECORDINGS / Path(file).name)
        if not path.exists():
            raise HTTPException(404, f"no recording {path.name}")
        await self.stop_replay()
        self.state["mode"] = "replay"
        self.state["replay"] = {"file": path.name, "speed": speed, "loop": loop, "done": False}
        await self.publish_state()
        self.replay_task = asyncio.create_task(self._replay(path, speed, loop))

    async def stop_replay(self):
        if self.replay_task:
            self.replay_task.cancel()
            self.replay_task = None
        if self.state["mode"] == "replay":
            self.state["mode"] = self.live_mode
            self.state["replay"] = None
            await self.publish_state()

    async def _replay(self, path, speed, loop):
        try:
            while True:
                last = 0.0
                with open(path, encoding="utf-8") as f:
                    for line in f:
                        try:
                            msg = json.loads(line)
                        except ValueError:
                            continue
                        rts = float(msg.pop("rts", last))
                        await asyncio.sleep(max(0.0, rts - last) / speed)
                        last = rts
                        type_ = msg.pop("type", None)
                        if type_ == "meta":      # provenance line written by the recorder: shown in the band, not streamed
                            self.state["replay"]["meta"] = {k: v for k, v in msg.items() if k != "ws_seq"}
                            await self.publish_state()
                            continue
                        if type_ in (None, "hello", "state"):
                            continue
                        msg.pop("ws_seq", None)
                        orig = msg.pop("ts", None)
                        await self.publish(type_, msg | {"replay": True, "orig_ts": orig})
                if not loop:
                    break
            self.state["replay"]["done"] = True
            await self.publish_state()
        except asyncio.CancelledError:
            pass

    # helper control -----------------------------------------------------
    async def helper(self, action):
        if self.state["mode"] == "replay":
            raise HTTPException(409, "ignored in replay mode")
        if self.state["mode"] == "mock":
            self.state["helper_alive"] = action == "restart"
            await self.publish("helper", {"source": "mock-jetson", "event": "ready" if action == "restart" else "stopped"})
            await self.publish_state()
            return {"ok": True, "simulated": True}
        env_name = "DEMO_HELPER_START_CMD" if action == "restart" else "DEMO_HELPER_KILL_CMD"
        default = f"bash {shlex.quote(str(HERE / 'scripts' / 'helper_ctl.sh'))} {'restart' if action == 'restart' else 'kill'}"
        cmd = os.environ.get(env_name, default)
        proc = await asyncio.create_subprocess_shell(cmd, stdout=asyncio.subprocess.PIPE,
                                                     stderr=asyncio.subprocess.STDOUT)
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=60)
        except asyncio.TimeoutError:
            proc.kill()
            out = b"timeout"
        ok = proc.returncode == 0
        await self.publish("log", {"source": "server", "level": "info" if ok else "error",
                                   "message": f"helper {action}: rc={proc.returncode} {out.decode(errors='replace')[-300:]}"})
        if ok:
            self.state["helper_alive"] = action == "restart"
            await self.publish_state()
        return {"ok": ok, "returncode": proc.returncode}


hub = Hub("live")
ARGS = argparse.Namespace(mock=False, ingest_port=9100, ingest_host="127.0.0.1", host="127.0.0.1", port=8000, record=None)


async def handle_ingest_conn(reader, writer):
    hub.ingest_writers.add(writer)
    try:
        await hub.push_control()
        while line := await reader.readline():
            try:
                await hub.ingest(json.loads(line))
            except ValueError:
                pass
    except (ConnectionError, asyncio.IncompleteReadError):
        pass
    finally:
        hub.ingest_writers.discard(writer)
        writer.close()


@asynccontextmanager
async def lifespan(app):
    hub.state["mode"] = hub.live_mode = "mock" if ARGS.mock else "live"
    if not ARGS.mock:   # board-measured demo setting: see RUNBOOK.md (Pi local Tiny ~103 ms, Jetson CUDA remote ~52 ms)
        hub.state["rate"], hub.state["deadline_ms"] = 6.0, 200.0
    tcp = await asyncio.start_server(handle_ingest_conn, ARGS.ingest_host, ARGS.ingest_port)
    mock = MockSource(hub)
    task = asyncio.create_task(mock.run())
    if ARGS.record:
        hub.start_recording(ARGS.record)
    yield
    task.cancel()
    tcp.close()
    hub.stop_recording()


app = FastAPI(title="FleetMesh demo server", lifespan=lifespan)

# presentation art (paper tile, stickers) is shared with the deck; the dashboard still works without it (CSS falls back)
ASSETS = HERE.parent / "assets"
if ASSETS.is_dir():
    app.mount("/assets", StaticFiles(directory=ASSETS), name="assets")


@app.get("/")
async def index():
    return FileResponse(HERE / "static" / "index.html")


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    await ws.send_text(json.dumps({"type": "hello", "ws_seq": 0, "ts": time.time(), "schema_version": 1,
                                   "state": hub.state}))
    hub.clients.add(ws)
    try:
        while True:
            await ws.receive_text()  # ignore client input; control is via REST
    except WebSocketDisconnect:
        pass
    finally:
        hub.clients.discard(ws)


@app.get("/api/state")
async def get_state():
    return hub.state


async def update(**changes):
    if hub.state["mode"] == "replay":
        raise HTTPException(409, "controls are ignored in replay mode; stop replay first")
    hub.state.update(changes)
    await hub.push_control()
    await hub.publish_state()
    return hub.state


class Rate(BaseModel):
    rate: float


class Policy(BaseModel):
    policy: str


class Deadline(BaseModel):
    deadline_ms: float


class Mode(BaseModel):
    mode: str


class Replay(BaseModel):
    file: str
    speed: float = 1.0
    loop: bool = False


class Record(BaseModel):
    name: str | None = None


@app.post("/api/stream/start")
async def stream_start():
    return await update(running=True)


@app.post("/api/stream/stop")
async def stream_stop():
    return await update(running=False)


@app.post("/api/rate")
async def set_rate(body: Rate):
    if not 0.1 <= body.rate <= 50:
        raise HTTPException(400, "rate must be 0.1..50 requests/s")
    return await update(rate=body.rate)


@app.post("/api/policy")
async def set_policy(body: Policy):
    if body.policy not in POLICIES:
        raise HTTPException(400, f"policy must be one of {POLICIES}")
    return await update(policy=body.policy)


@app.post("/api/deadline")
async def set_deadline(body: Deadline):
    if not 10 <= body.deadline_ms <= 10000:
        raise HTTPException(400, "deadline_ms must be 10..10000")
    return await update(deadline_ms=body.deadline_ms)


@app.post("/api/helper/kill")
async def helper_kill():
    return await hub.helper("kill")


@app.post("/api/helper/restart")
async def helper_restart():
    return await hub.helper("restart")


@app.post("/api/mode")
async def set_mode(body: Mode):
    await hub.set_mode(body.mode)
    return hub.state


@app.post("/api/record/start")
async def record_start(body: Record = Body(default=Record())):
    name = hub.start_recording(body.name)
    await hub.publish_state()
    return {"recording": name}


@app.post("/api/record/stop")
async def record_stop():
    hub.stop_recording()
    await hub.publish_state()
    return hub.state


@app.get("/api/recordings")
async def recordings():
    RECORDINGS.mkdir(exist_ok=True)
    return sorted(p.name for p in RECORDINGS.glob("*.jsonl"))


@app.post("/api/replay/start")
async def replay_start(body: Replay):
    if not 0.1 <= body.speed <= 100:
        raise HTTPException(400, "speed must be 0.1..100")
    await hub.start_replay(body.file, body.speed, body.loop)
    return hub.state


@app.post("/api/replay/stop")
async def replay_stop():
    await hub.stop_replay()
    return hub.state


@app.post("/ingest")
async def http_ingest(request: Request):
    """HTTP alternative to the TCP ingest port. Body: one event or a list of events.
    Response carries the current control config so HTTP emitters can follow it."""
    body = await request.json()
    for event in body if isinstance(body, list) else [body]:
        await hub.ingest(event)
    return {"control": hub.control_message() if hub.state["mode"] == "live" else None}


def main():
    import uvicorn
    p = argparse.ArgumentParser()
    p.add_argument("--mock", action="store_true", help="start in simulated-source mode")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--ingest-port", type=int, default=9100)
    p.add_argument("--ingest-host", default="127.0.0.1", help="board telemetry bind; loopback because boards arrive through ssh -R tunnels")
    p.add_argument("--record", help="record the session to recordings/<name>.jsonl from startup")
    p.parse_args(namespace=ARGS)
    uvicorn.run(app, host=ARGS.host, port=ARGS.port, log_level="warning")


if __name__ == "__main__":
    main()
