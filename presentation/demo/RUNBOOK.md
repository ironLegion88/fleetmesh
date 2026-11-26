# Live demo runbook (one page)

DEMO PROTOTYPE OF THE FALLBACK IDEA, not the reviewed Week 2 runtime. Measured 2026-11-27 on the real boards (fleetmesh c0c22b3): Pi local Tiny about 103 ms, Jetson CUDA remote about 52 ms end to end.

**Demo setting: deadline 200 ms, rate 6 req/s** (dashboard defaults in live mode). Remote (52 ms) and local (103 ms) both meet 200 ms at 6 req/s, so the helper kill shows latency stepping 52 to 104 ms with no misses. Pi local alone collapses above about 9.5 req/s (queue grows to seconds): press Rate up to 12 under LOCAL to show misses; REMOTE and FALLBACK hold 12 and 20 req/s at about 50 ms. Do not kill the helper above 9 req/s (local cannot keep up). FALLBACK reserves the estimated local time, so keep the deadline at 200 ms or more (at 150 ms it times remote out at 45 ms and always falls back).

## Startup order (laptop on the hotspot 192.168.137.1; Git Bash in `presentation/demo`)
1. `V="D:/Ashoka/Monsoon 2026/ML Systems/Final Project/FleetMesh-Presentation/.venv/Scripts/python.exe"`
2. `. scripts/env.sh; export DEMO_SSH_BIN` (strict ssh settings; key `~/.ssh/id_ed25519_fleetmesh`, no passwords anywhere)
3. `"$V" server.py` (leave running; dashboard at http://localhost:8000/, ingest listens on 127.0.0.1:9100 only)
4. New Git Bash tab: `. scripts/env.sh; export DEMO_SSH_BIN; bash scripts/demo_ctl.sh deploy` (only if code changed), then `bash scripts/demo_ctl.sh up`. It opens ssh reverse tunnels (boards reach the laptop through them, so no Windows firewall change), starts the CUDA helper (waits for warmup, about 6 s), the Jetson stats agent, and the Pi requester. `bash scripts/demo_ctl.sh status` shows processes.
5. Open the dashboard: band says LIVE, Jetson GPU/CPU/TEMP and Pi CPU/TEMP meters move, helper stamp Up. Press Start.

## 5-minute script (deck slide "Live Demo", or the dashboard directly)
- 0:00 Say: LIVE band means real boards; this is a prototype of the fallback idea. Policy FALLBACK, press Start: about 50 ms, green, GPU meter rises on the Jetson, Pi CPU near zero.
- 0:45 Click LOCAL: about 103 ms, Pi CPU about 60 percent, GPU idle. "Local alone is fine at this rate."
- 1:30 Click Rate up to 12 (hold LOCAL 5-8 s): latency explodes, deadline hit rate drops. Click REMOTE: back to about 50 ms. "The Jetson absorbs the load."
- 2:30 Rate back to 6, click FALLBACK. Click Kill helper: "helper down, falling back" stamp, latency steps to about 104 ms, deadlines still met (the first one or two requests in flight may cost up to about 150 ms).
- 3:45 Click Restart helper (about 5 s to warm up and report ready); route returns to remote within about 3 s, latency back to about 52 ms.
- 4:30 Say what it is not: no dedup, no bounded FIFO, no retries (Week 2 runtime). Stop.

## If anything fails: replay
Replay needs no boards. Stop the board side (`demo_ctl.sh down`) or skip it, run `"$V" server.py --mock`, and in the deck switch the scene to Replay (or press Replay on the dashboard). Default recording `board-helper-kill-20261127.jsonl` is labelled "MEASURED 2026-11-27, run demo-live-...-helper-kill". Mock-only data stays labelled MOCK. Others: `board-steady-remote-60s-20261127.jsonl`, `board-contrast-local-remote-20261127.jsonl` (POST `/api/replay/start {"file":..,"speed":1}`).
Common faults: ssh timeout means the Pi or Jetson dropped off the hotspot (check `ping 192.168.137.201 / .105`); dashboard shows no stats means a tunnel is down (`demo_ctl.sh tunnels`); helper restart fails means look at `~/fleetmesh-demo/helper.err` on the Jetson.

## Stop and clean
`bash scripts/demo_ctl.sh down` stops the requester, both stats agents, the helper (listener on 50051 closed), tegrastats and the tunnels; then Ctrl-C the server. It adds no firewall rules, never touches chrony, power mode or network profiles, and needs no sudo. Verify: `demo_ctl.sh status` shows no processes. Code stays in `~/fleetmesh-demo` on both boards (delete with `rm -rf ~/fleetmesh-demo` if wanted).

## Pre-talk checklist
- [ ] Hotspot up; `ping 192.168.137.201` and `.105` answer; boards charged and cool (Jetson 25 W mode, unchanged).
- [ ] Venv ok: `"$V" -m unittest discover tests` passes (about 30 s).
- [ ] `server.py` running, `demo_ctl.sh up` finished, dashboard LIVE with all meters live, helper Up.
- [ ] Press Start at 6 req/s FALLBACK for 10 s: about 50 ms and 100 percent hit rate.
- [ ] One rehearsal kill and restart; confirm recovery to remote.
- [ ] Deck Live Demo slide loads (Live and Replay toggles); replay of the helper-kill recording plays.
- [ ] Browser zoomed so the Kill/Restart buttons are reachable; replay as the fallback is one click away.

Recording a new session: `POST /api/record/start {"name":"x"}` ... `/api/record/stop`, then add a first line `{"type":"meta","rts":0,"label":"MEASURED","run_id":"...","date":"..."}` so the replay band shows provenance. Board layout used: assets `~/fleetmesh-handoff/c0c22b3/evidence/week1-load-pilot-20261126T214615Z/assets` (pinned model, COCO annotation and 64 images), Jetson venv `~/fleetmesh-accel/venv-1.32.0` (onnxruntime-gpu 1.32.0), Pi venv `~/fleetmesh-handoff/c0c22b3/.venv` (onnxruntime 1.22.0).
