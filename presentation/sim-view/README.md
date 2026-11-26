# FleetMesh sim viewer

Animated, replayable viewer for the fleet simulation. **SIMULATION calibrated from measured Week 1 numbers, not a measured result** (permanent SIMULATION stamp banner; expandable measured vs assumed panel, from `../sim/CALIBRATION.md`).

## Run
Open `index.html` directly (file:// works: data are `<script>` modules, no fetch). Offline, no CDN, fonts in `fonts/`.

URL params: `scenario` (city-rush-hour, helper-failure-t60, link-degradation, lab-pair), `policy` (B0..B5), `compare=<policy>` (side-by-side, synchronized), `t=<seconds>`, `speed` (1,2,4,8), `autoplay=1`, `embed=1` (hides title and pickers; banner, timeline and metrics stay).

Embed API (`postMessage` to the iframe): `{fm:'set', scenario, policy, compare, t, play, speed}`. Also `window.FMViewer.seek(t)` / `.play(bool)`.

Keys: Space play/pause, Left/Right 2 s, Home restart. 1x = 1 simulated second per second.

## Data
`data/<scenario>__<policy>.js` (compact, delta-encoded integer ms, committed) is built from the raw traces (not in Git):

    python tools/build_data.py --src <path to FleetMesh-Presentation/sim/out>

Counters, utilization, queue series, and fg-miss are exact (per-second arrays from the trace). Drawn request flows and miss stamps are a strided visual sample (counts shown in each panel); vehicle paths and queue series are complete. Seed 1 only. Total about 4.5 MB.

## Test
`node tools/cdp-shot.mjs` (Node 22 + Edge/Chrome; set `BROWSER` to override) writes `screenshots/*.png` at 1920x1080 and prints a playback/error check.

Fonts: Londrina Solid (OFL), Schoolbell (Apache-2.0). Display letters are Londrina Solid, not the original NF Pagkaki.

## Look (v2)
Crumpled paper tile, stamps (SIMULATION banner, SIMULATED, MEASURED/ASSUMED, DEADLINE MISSED), taped polaroid metric tiles, cat stickers (helper cards, policy avatars, event reaction: headset cat on helper failure, stopwatch cat on link degradation). `tokens.css` and `assets/` are a self-contained subset copy of `../tokens.css` and `../assets/` (keep in sync; `python ../tools/contrast_check.py` checks token sync and sim-view CSS contrast). Motion: sticker pop-in, stamp slam on events, paper plane on load and scenario change, hover wiggle.

## Deck embedding
The deck loads `index.html?embed=1` (plus `replay=1` in Replay mode, which autoplays from t=0) and posts `{type:'fleetmesh-deck', cmd:'live'|'replay'}` on load (`replay` restarts and plays). `{fm:'set', ...}` also works. Test: `node tools/embed-test.mjs` (uses `tools/embed-harness.html`, an iframe sized like the deck scene). FPS probe: `node tools/perf.mjs`.
