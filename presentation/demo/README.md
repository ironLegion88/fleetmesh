# FleetMesh live demo backend

DEMO PROTOTYPE OF THE FALLBACK IDEA. Not the reviewed Week 2 runtime. Lives outside the fleetmesh repo history. Schema: [SCHEMA.md](SCHEMA.md).

| File | Role |
| --- | --- |
| `requester.py` | Pi requester: LOCAL, REMOTE, FALLBACK policies, per-request deadline, reuses `fleetmesh` detector/rpc/manifests. |
| `common.py` | Telemetry emitter (TCP newline-JSON or HTTP POST). |
| `stats_agent.py` | Read-only 1 Hz CPU/GPU/temperature and helper-log tail (Pi or Jetson). |
| `server.py`, `mock.py`, `record.py`, `static/index.html` | Laptop FastAPI + WebSocket server, mock source, recorder, placeholder UI. |
| `fake_helper.py` | Loopback gRPC helper with a stub detector (workstation only). |
| `board/*.sh`, `scripts/helper_ctl.sh` | Board start scripts (not yet run) and laptop-side kill/restart over key-based ssh. |

Setup (workstation): `python -m venv .venv`, install `fleetmesh/requirements-cpu.txt`, `fastapi uvicorn websockets`, then `pip install --no-deps <copy of fleetmesh>`. Run from this folder with the venv python.

## Modes
- No boards: `python server.py --mock`, open http://localhost:8000/, POST `/api/stream/start`.
- Replay: `python server.py --mock`, POST `/api/replay/start {"file":"x.jsonl","speed":2}`.
- Record: `python record.py --out recordings/x.jsonl --seconds 120`, or POST `/api/record/start`.
- Loopback rehearsal: `python fake_helper.py`, `python server.py`, `python requester.py --fake --telemetry tcp://127.0.0.1:9100`.
- Live: `python server.py` on the laptop with `JETSON_SSH=user@jetson-mgmt-ip` exported. `DEMO_HELPER_KILL_CMD` / `DEMO_HELPER_START_CMD` override the kill/restart commands.
- Tests: `python -m unittest discover tests`.

Requester behaviour: REMOTE gets the whole remaining deadline. FALLBACK gives remote `remaining - estimated local latency` (EWMA of local runs); if that is under 15 ms it skips remote (`SKIPPED_BUDGET`). Any non-OK remote status runs local Tiny. No retries, no dedup, no queue contract.

## Board test plan (do not run until the owner or Orchestrator says the boards are free)
1. Copy `demo/` to `~/fleetmesh-demo` on both boards (scp, key auth). Confirm the fleetmesh install in each venv imports (`python -c "import fleetmesh.rpc"`) and the artifacts verify (`python -m fleetmesh fetch ...`). The Jetson helper still needs the Pi-only firewall rule from testbed-setup.
2. Laptop: `python server.py` (live). Export `JETSON_SSH`.
3. Jetson: `JETSON_IP=.. PI_IP=.. board/jetson_helper.sh start`, wait for `helper_ready` in `helper.jsonl`, then `LAPTOP_MGMT=.. board/jetson_agent.sh`. Check `gpu_pct` and `temp_c` arrive (tegrastats without sudo; else sysfs fallback).
4. Pi: `JETSON_IP=.. LAPTOP_MGMT=.. board/pi_start.sh`. From the dashboard run 1 req/s per policy: LOCAL, REMOTE, FALLBACK. Expect REMOTE faster than LOCAL and GPU load rising on REMOTE.
5. FALLBACK with helper kill via `/api/helper/kill`: expect `UNAVAILABLE` then `local_fallback` with deadlines mostly met; restart and expect return to `remote`. Verify the stats agent keeps following the helper log after truncation on restart.
6. Tune `--deadline-ms` and the initial `--local-est-ms` from observed Pi Tiny latency; check Pi CPU load does not distort stats at the chosen rate; record a rehearsal with `record.py`.
7. Stop everything (`board/jetson_helper.sh stop`, Ctrl-C the Pi script). Never put the board sudo password in any file or script; nothing here needs sudo.

## Dashboard assets and deck embedding
`server.py` mounts `presentation/assets` at `/assets` (paper tile, tape, cats, doodles); the page still works offline without it (fonts are embedded, the paper falls back to an SVG texture). Embedded in the deck: `/?embed=1&mode=replay[&rec=file.jsonl][&speed=1]` plays a recording in a loop (default `deck-demo.jsonl`, a 46 s mock session with a helper kill and restart); `postMessage({type:'fleetmesh-deck',cmd:'replay'|'live'})` does the same at runtime. During replay the helper Down/Up stamp and cats are driven by the recorded request routes. Navigation keys are forwarded to the parent deck as `fleetmesh-key`.

