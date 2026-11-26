# FleetMesh fleet simulation

**This is a SIMULATION calibrated from measured Week 1 numbers. It is not a measured result.** Every trace and summary carries a disclaimer; do not present its outputs as measurements.

Discrete-event, seeded, stdlib-only Python (3.9+). Vehicles release periodic observations with deadlines; Jetson-like helpers have a bounded FIFO, one worker and a foreground periodic task; links have latency, jitter, loss and bandwidth; scenarios can fail helpers and degrade links. Policies: B0 local-only, B1 remote-only, B2 estimated fastest, B3 fixed reserve, B4 foreground-informed admission, B5 remote-first with local fallback (YOLOX-Nano local fallback where the design allows).

## Run
```
python -m fleetmesh_sim list
python -m fleetmesh_sim run city-rush-hour --seeds 1,2,3     # or: all
python -m fleetmesh_sim run helper-failure-t60 --policies B0,B3,B4 --out out
python -m unittest discover -s tests
```
Scenarios: `city-rush-hour`, `helper-failure-t60`, `link-degradation`, `lab-pair`. Output: `out/<scenario>/summary.json` and `out/<scenario>/seed<first>/<policy>.trace.json` (format in SCHEMA.md). The same seed gives identical output.

## Measured vs assumed
Measured (from run summaries): Pi Tiny and Nano 4-thread service distributions, Jetson CUDA Tiny service distribution, direct-link RTT of about 0.29 ms. Everything else is assumed: wireless link, payload size, workload rates, deadlines, foreground parameters, queue bounds, failure detection, B3/B4 settings, mobility, and the shared-FIFO contention model. Full table with source run IDs: CALIBRATION.md.

## Caveats
Nano fallback results count as timely useful with no accuracy penalty. B3 was not tuned on calibration data. Foreground and borrowed work share one FIFO in the model, while the real foreground is a separate process. Fleet-scale numbers illustrate mechanisms; they are not predictions.
