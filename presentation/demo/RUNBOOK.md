# Live demo runbook (one page)

SIMPLIFIED DEMO REQUESTER (real boards, not the tested runtime). Measured 2026-11-27 on the real boards (fleetmesh c0c22b3, demo code 8e274bd). All figures below are computed from the recordings in `recordings/` (run IDs `demo-live-20261126T2344Z-steady-remote`, `...T2346Z-helper-kill`, `...T2352Z-contrast`). No `fleetmesh/runs/demo-live-*` evidence directory exists (the independent review found none). The raw Pi request events and the Jetson helper log were copied to `raw/` (gitignored) after the runs; the Jetson log only covers the helper start during the helper-kill run onward, because earlier starts truncated it (starts now archive it instead).

| Figure (200 ms deadline) | Value |
| --- | --- |
| Local Tiny at 6 req/s | 103 ms median, 106 ms p95 (FALLBACK local-fallback route: 104 / 106 ms) |
| Remote Tiny (Jetson CUDA) at 6 req/s | 52 ms median, 57 ms p95 (56 ms is p90) |
| Remote at 12 req/s | 48 ms median |
| Local at 12 req/s | 1.44 s median, 1 of 60 requests on time |
| Helper kill transient | 172 ms worst request |
| Recovery | first remote request about 5 s after the helper reports ready (ready at 61.6 s, first remote at 66.9 s) |

Only 6 and 12 req/s were recorded; nothing else is claimed. **Demo setting: deadline 200 ms, rate 6 req/s** (live-mode defaults). Remote and local both meet 200 ms at 6 req/s, so the helper kill shows latency stepping from 52 to 104 ms with no misses. Pi local alone collapses at 12 req/s (about 9.6 req/s estimated capacity, from 1/103 ms; not measured separately): show that from the recording, not live. Do not kill the helper above 9 req/s. FALLBACK reserves the estimated local time, so keep the deadline at 200 ms or more.

Caveats: the local reserve in FALLBACK is a running average (EWMA) of local runs, not a p95. A request that raises an exception is now recorded as `failed` and counts as a miss in the hit rate (the recordings predate this, where it vanished). The recordings had their state lines stripped and a meta line added by hand; request events are unchanged.

## Before the talk (venue and laptop)
- Laptop on mains power, sleep and hibernate off, hotspot power saving off; test the hotspot at the venue and `ping` both boards (addresses are in your `scripts/env.local.sh`).
- Ports 8000, 9100 and 50051 are free on the laptop (`netstat -ano | grep -E ":8000|:9100|:50051"`); `ssh-add -l` works (or the key file is readable).
- Board access details live only in `scripts/env.local.sh` (gitignored; copy `scripts/env.example.sh`). Never put them in tracked files.

## Startup order (Git Bash in `presentation/demo`)
1. `V="D:/Ashoka/Monsoon 2026/ML Systems/Final Project/FleetMesh-Presentation/.venv/Scripts/python.exe"`
2. `. scripts/env.sh; export DEMO_SSH_BIN` (strict ssh settings, key auth, no passwords anywhere). Start the server only from this env-sourced shell.
3. `"$V" server.py --host 127.0.0.1` (leave running; dashboard at http://localhost:8000/, ingest on 127.0.0.1:9100 only)
4. New Git Bash tab: `. scripts/env.sh; export DEMO_SSH_BIN; bash scripts/demo_ctl.sh deploy` (only if code changed), then `bash scripts/demo_ctl.sh up`. It opens ssh reverse tunnels, starts the CUDA helper (about 6 s warmup), the Jetson stats agent and the Pi requester, and archives (never deletes) the previous Pi events and Jetson helper logs on the boards. `demo_ctl.sh status` shows processes.
5. Open the dashboard: band says LIVE, the SIMPLIFIED DEMO REQUESTER stamp is visible, Jetson GPU/CPU/TEMP and Pi CPU/TEMP meters move, helper stamp Up. Press Start.

## Demo script (fits the 3:30 slide budget; LOCAL at 12 req/s is never run live)
- 0:00 (30 s) Say: LIVE means the real boards; this is a simplified requester written for the stage, on the real boards, not the tested runtime. Policy FALLBACK at 6 req/s, press Start: about 52 ms, green, Jetson GPU meter rises, Pi CPU low.
- 0:30 (30 s) Click LOCAL for about 15 s: about 103 ms, Pi CPU high, GPU idle. Click REMOTE: back to about 52 ms. Then FALLBACK (required: the kill beat only shows local running in FALLBACK mode).
- 1:00 (60 s) Click Kill helper: "helper down" stamp, latency steps to about 104 ms, all deadlines still met (worst request 172 ms).
- 2:00 (30 s) Click Restart helper (about 6 s to warm up and report ready). Remote returns about 5 s after it reports ready; say so while waiting.
- 2:30 (45 s) Show the collapse from the recording, not live: Replay `board-contrast-local-remote-20261127.jsonl`. LOCAL at 12 req/s reaches a 1.44 s median with 1 of 60 on time; REMOTE at 12 req/s stays at about 48 ms.
- 3:15 (15 s) Say what it is not: no dedup, no bounded FIFO, no retries (the tested runtime has them). Stop.

## If anything fails
- Replay needs no boards but does need the server: run `"$V" server.py --mock --host 127.0.0.1` and switch the deck scene to Replay (or press Replay on the dashboard). Default recording `board-helper-kill-20261127.jsonl`; others `board-steady-remote-60s-20261127.jsonl`, `board-contrast-local-remote-20261127.jsonl` (POST `/api/replay/start {"file":..,"speed":1}`). Replay shows each request's own deadline and policy and the recording's meta label.
- Keep an MP4 screen recording of the replay as a backup, in case the server itself will not start.
- Tunnel drop (band LIVE but meters show `--`): `bash scripts/demo_ctl.sh tunnels`; if forwarding fails, kill the stale listener on port 9100 on the board, then run `tunnels` again.
- Band DISCONNECTED: restart the server, then press Start.
- ssh timeout: the Pi or Jetson dropped off the hotspot. Helper restart fails: check `~/fleetmesh-demo/helper.err` on the Jetson.

## Stop and clean (afterwards)
1. Copy the logs off the boards first (read-only scp of `~/fleetmesh-demo/requester-events*.jsonl`, `helper.jsonl*`, `*.err`, `*.log` into `raw/`, gitignored).
2. `bash scripts/demo_ctl.sh down` stops the requester, both stats agents, the helper (50051 closed), tegrastats and the tunnels; then Ctrl-C the server. It adds no firewall rules, never touches chrony, power mode or network profiles, and needs no sudo.
3. Kill leftover laptop `ssh.exe` processes (`tasklist | grep ssh.exe`, then `taskkill //F //PID ..`). Verify with `demo_ctl.sh status`. Code stays in `~/fleetmesh-demo` on both boards.

## Pre-talk checklist
- [ ] Hotspot up and tested at the venue; both boards answer ping; boards charged and cool (Jetson 25 W mode, unchanged).
- [ ] `"$V" -m unittest discover tests` passes.
- [ ] `server.py --host 127.0.0.1` running, `demo_ctl.sh up` finished, dashboard LIVE with all meters live, helper Up.
- [ ] Start at 6 req/s FALLBACK for 10 s: about 52 ms and 100 percent hit rate.
- [ ] One rehearsal kill and restart; confirm recovery to remote about 5 s after ready.
- [ ] Deck Live Demo slide loads (Live and Replay); replay of the contrast and helper-kill recordings plays; MP4 backup recorded.

Recording a new session: `POST /api/record/start {"name":"x"}` ... `/api/record/stop`, then add a first line `{"type":"meta","rts":0,"label":"MEASURED","run_id":"...","date":"...","demo_revision":"<git sha>"}` so the replay band shows provenance (without a label it shows UNLABELLED). Board layout used: assets `~/fleetmesh-handoff/c0c22b3/evidence/week1-load-pilot-20261126T214615Z/assets`, Jetson venv `~/fleetmesh-accel/venv-1.32.0` (onnxruntime-gpu 1.32.0), Pi venv `~/fleetmesh-handoff/c0c22b3/.venv` (onnxruntime 1.22.0).
