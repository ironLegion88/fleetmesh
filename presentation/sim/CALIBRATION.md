# CALIBRATION (SIMULATION, not a measured result)

All numbers below feed a simulation. "measured" = taken from the run summaries; "derived" = computed from measured values; "assumed" = chosen by the simulator author, no measurement exists. Source of truth in code: `fleetmesh_sim/calibration.py` (`PARAMS`).

Run IDs: CPU = `week1-cpu-warm-c0c22b3-20261126T205636Z`; CUDA = `week1-jetson-accel-3fea0df-20261126T212015Z`; CLOCK = `week1-clock-20261126T205355Z`.

## Measured (service_ms, min / p50 / p95 / p99 / max)
| Model | Value (ms) | Source |
|---|---|---|
| Pi YOLOX-Tiny, 4 threads (local primary) | 101.26 / 103.66 / 107.00 / 120.58 / 141.43 | CPU `summary.json` |
| Pi YOLOX-Nano, 4 threads (local fallback) | 48.63 / 50.94 / 53.08 / 54.71 / 72.08 | CPU `summary.json` |
| Jetson YOLOX-Tiny, CUDAExecutionProvider (helper and foreground) | 21.22 / 24.78 / 27.49 / 30.43 / 31.03 | CUDA `profile-20261126T213339Z/summary.json` (1-thread config; 6-thread p50 25.01, p95 27.74) |
| Direct wired link RTT | 0.29 ms (direct link 0.25-0.5 ms observed) | CLOCK README; the 0.29 ms ICMP figure came from the task brief and was not located verbatim in the README |
| All-core CPU tails | Pi Tiny t4 p99 is 13% above p95 and max 141 ms; Nano tail is tight | CPU `summary.json`; reproduced by the quantile sampler |

## Derived
- Service sampler: piecewise-linear quantile function through the five quantiles above (interpolation shape is an assumption).
- Fallback reserve = Nano p95 + 2 ms = 55.1 ms (CPU).
- Foreground service = helper service distribution (CUDA run).

## Assumed (NOT measured)
Wireless link base latency 4 ms one-way, 0.5 ms/km, lognormal jitter sigma 0.3; 100 Mbps wireless (bandwidth also scaled down with distance); gigabit wired; per-message loss 1% with a 50 ms retransmit penalty (max 4); request payload 160 KB, response 2 KB; no cross-vehicle bandwidth contention; observation periods 80-200 ms per vehicle; deadline 140 ms; foreground period 100 ms (+-5 ms jitter), deadline 60 ms, in-flight cap 2; helper borrowed-queue bound 4; local waiting cap 1; failure detection 50 ms; suspect window 2 s; telemetry freshness 1 s and a stale default of one job ahead at p95; B3 depth allowance 2; vehicle speeds 6-14 m/s on a 250 m grid; helper foreground schedule known to B4; the reading of B3's "fixed rolling service-time allowance" as reserve plus depth allowance; helper placement (centre plus ring). Loaded-helper variance and cross-process GPU contention are not measured; the simulator models foreground and borrowed work as sharing one FIFO worker.

B3 settings were NOT swept or frozen on calibration data, and no miss budget was approved, so B3/B4 results are an illustration, not a tuned comparison.
