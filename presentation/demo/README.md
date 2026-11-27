# FleetMesh live demo backend

SIMPLIFIED DEMO REQUESTER: runs on the real boards, but is not the tested runtime. Committed on branch feat/presentation (demo code 8e274bd); not part of the fleetmesh runtime. Schema: [SCHEMA.md](SCHEMA.md).

| File | Role |
| --- | --- |
| `requester.py` | Pi requester: LOCAL, REMOTE, FALLBACK policies, per-request deadline, reuses `fleetmesh` detector/rpc/manifests. |
| `common.py` | Telemetry emitter (TCP newline-JSON or HTTP POST). |
| `stats_agent.py` | Read-only 1 Hz CPU/GPU/temperature and helper-log tail (Pi or Jetson). |
| `server.py`, `mock.py`, `record.py`, `static/index.html` | Laptop FastAPI + WebSocket server, mock source, recorder, placeholder UI. |
| `fake_helper.py` | Loopback gRPC helper with a stub detector (workstation only). |
| `board/*.sh`, `scripts/helper_ctl.sh` | Board start scripts (run on the boards 2026-11-27) and laptop-side `demo_ctl.sh`, `env.sh`, kill/restart over key-based ssh. |

Setup (workstation): `python -m venv .venv`, install `fleetmesh/requirements-cpu.txt`, `fastapi uvicorn websockets`, then `pip install --no-deps <copy of fleetmesh>`. Run from this folder with the venv python.

## Modes
- No boards: `python server.py --mock`, open http://localhost:8000/, POST `/api/stream/start`.
- Replay: `python server.py --mock`, POST `/api/replay/start {"file":"x.jsonl","speed":2}`.
- Record: `python record.py --out recordings/x.jsonl --seconds 120`, or POST `/api/record/start`.
- Loopback rehearsal: `python fake_helper.py`, `python server.py`, `python requester.py --fake --telemetry tcp://127.0.0.1:9100`.
- Live: `python server.py` on the laptop (binds 127.0.0.1) from a shell that sourced `scripts/env.sh`. `DEMO_HELPER_KILL_CMD` / `DEMO_HELPER_START_CMD` override the kill/restart commands.
- Tests: `python -m unittest discover tests`.

Requester behaviour: REMOTE gets the whole remaining deadline. FALLBACK gives remote `remaining - estimated local latency` (EWMA of local runs); if that is under 15 ms it skips remote (`SKIPPED_BUDGET`). Any non-OK remote status runs local Tiny. No retries, no dedup, no queue contract.

## Board test (done 2026-11-27)
Run on the real boards; operating steps, the chosen setting (deadline 200 ms, 6 req/s) and measured latencies are in [RUNBOOK.md](RUNBOOK.md). Telemetry reaches the laptop through ssh reverse tunnels opened by `scripts/demo_ctl.sh` (`server.py` ingest binds 127.0.0.1 by default; use `--ingest-host 0.0.0.0` only if you add a firewall rule yourself). Board addresses and users are not in Git: copy `scripts/env.example.sh` to the gitignored `scripts/env.local.sh`. Board scripts default to the Week 1 handoff layout (`board/env.sh`). The requester takes `--dataset` (the 64-image calibration manifest on the boards) and a short gRPC reconnect backoff so a restarted helper is noticed (measured: first remote request about 5 s after the helper reports ready). Recordings in `recordings/` start with a `meta` line (label, run ID, date) that the replay band shows.

## Dashboard assets and deck embedding
`server.py` mounts `presentation/assets` at `/assets` (paper tile, tape, cats, doodles); the page still works offline without it (fonts are embedded, the paper falls back to an SVG texture). Embedded in the deck: `/?embed=1&mode=replay[&rec=file.jsonl][&speed=1]` plays a recording in a loop (default `deck-demo.jsonl`, a 46 s mock session with a helper kill and restart); `postMessage({type:'fleetmesh-deck',cmd:'replay'|'live'})` does the same at runtime. During replay the helper Down/Up stamp and cats are driven by the recorded request routes. Navigation keys are forwarded to the parent deck as `fleetmesh-key`.


## Caveats
- The FALLBACK local reserve is a running average (EWMA) of local runs, not a p95.
- A request that raises an exception is recorded as route `failed` (a miss) so it counts in the hit rate.
- Replay shows each request's own deadline and policy; the band shows the recording's `meta.label` (UNLABELLED if absent).
- `demo_ctl.sh up` archives the previous Pi events and Jetson helper logs on the boards instead of deleting them. Raw copies for the recorded sessions are in `raw/` (gitignored).
