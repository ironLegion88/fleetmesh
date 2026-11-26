/* Calibration facts, transcribed from presentation/sim/CALIBRATION.md. Not data from this viewer. */
window.CALIB = {
  runs: {
    CPU: 'week1-cpu-warm-c0c22b3-20261126T205636Z',
    CUDA: 'week1-jetson-accel-3fea0df-20261126T212015Z',
    CLOCK: 'week1-clock-20261126T205355Z'
  },
  measured: [
    ['Pi YOLOX-Tiny, 4 threads (local primary)', '101.26 / 103.66 / 107.00 / 120.58 / 141.43 ms', 'CPU run summary'],
    ['Pi YOLOX-Nano, 4 threads (local fallback)', '48.63 / 50.94 / 53.08 / 54.71 / 72.08 ms', 'CPU run summary'],
    ['Jetson YOLOX-Tiny, CUDA (helper and foreground)', '21.22 / 24.78 / 27.49 / 30.43 / 31.03 ms', 'CUDA run, profile-20261126T213339Z'],
    ['Direct wired link RTT', '0.29 ms (0.25-0.5 ms observed)', 'CLOCK run README (0.29 ms figure came from the task brief)'],
    ['All-core CPU tails', 'Pi Tiny p99 13% above p95, max 141 ms; Nano tail tight', 'CPU run summary']
  ],
  note: 'Service columns are min / p50 / p95 / p99 / max.',
  derived: [
    'Service sampler: piecewise-linear quantile function through the five measured quantiles (interpolation shape assumed).',
    'Fallback reserve = Nano p95 + 2 ms = 55.1 ms (CPU).',
    'Foreground service = helper service distribution (CUDA run).'
  ],
  assumed: [
    'Wireless link: 4 ms base one-way latency, 0.5 ms/km, lognormal jitter sigma 0.3; 100 Mbps (scaled down with distance); gigabit wired',
    'Per-message loss 1% with a 50 ms retransmit penalty (max 4)',
    'Payloads: request 160 KB, response 2 KB; no cross-vehicle bandwidth contention',
    'Workload: observation periods 80-200 ms per vehicle; deadline 140 ms',
    'Foreground: period 100 ms (+-5 ms jitter), deadline 60 ms, in-flight cap 2',
    'Queues: helper borrowed-queue bound 4; local waiting cap 1',
    'Failure detection 50 ms; suspect window 2 s; telemetry freshness 1 s (stale default: one job ahead at p95)',
    'B3 depth allowance 2 (reading of "fixed rolling service-time allowance" as reserve plus depth allowance); helper foreground schedule known to B4',
    'Mobility: vehicle speeds 6-14 m/s on a 250 m grid; helper placement (centre plus ring)',
    'Not measured: loaded-helper variance and cross-process GPU contention. Foreground and borrowed work share one FIFO worker in the model.'
  ],
  caveat: 'B3 settings were NOT swept or frozen on calibration data and no miss budget was approved, so B3/B4 results are an illustration, not a tuned comparison. Nano fallback counts as timely with no accuracy penalty. Fleet-scale numbers illustrate mechanisms; they are not predictions.'
};
