# Trace schema (version 1)

SIMULATION output, not measured data. One JSON file per scenario/policy/seed: `out/<scenario>/seed<k>/<policy>.trace.json`. A renderer can replay it with no computation. Times are seconds from scenario start (4 decimals) unless named `_ms`. Coordinates are metres on a square map.

Top level: `trace_version`, `disclaimer` (must be displayed), `kind` ("simulation"), `scenario`, `description`, `policy` (B0..B5), `policy_name`, `seed`, `calibration_runs`, `duration_s`, `map` {size_m}, `params`.

- `nodes.vehicles[]`: `{id, period_ms, path: [[t, x, y], ...]}` keyframes; position is linear interpolation (clamp outside range).
- `nodes.helpers[]`: `{id, x, y}`, fixed.
- `events[]` (sorted by t): `{t, kind: "helper_fail", helper, dur}`, `{t, kind: "helper_recover", helper}`, `{t, kind: "link_degrade", scope: "all"|helper id, dur, lat_mult, bw_mult, loss_add}`. A helper is down from helper_fail to helper_recover; degradation applies from t to t+dur.
- `request_fields` / `requests[]`: arrays `[req, veh, t_release, t_deadline, outcome, via, t_commit]`. outcome: `timely` (valid result strictly before deadline), `late`, `rejected`, `unavailable`, `lost`, `expired`, `dropped`, `no_helper`, `unfinished`. `via` is `R:jetson_tiny`, `L:tiny`, `L:nano` or null. Only `timely` counts as a timely useful result.
- `flow_fields` / `flows[]`: one row per attempt, `[req, veh, kind ("R" remote | "L" local), node (helper id, -1 local), model, t_send, t_arr, t_start, t_end, t_resp, outcome]`. For R: request travels vehicle to helper (t_send to t_arr), waits, runs (t_start to t_end), response travels back (t_end to t_resp). For L: t_start to t_end = t_resp. Null when a stage never happened. Attempt outcome: `ok`, `late`, `redundant` (another attempt already won), `superseded`, `rejected`, `unavailable`, `lost` (helper failed with work queued or running), `expired`, `dropped` (local queue full), or null. Flow endpoints: vehicle position at that time, helper position.
- `queue_series`: `{dt_s: 0.1, fields: [waiting_total, waiting_borrowed, busy], helpers: [[[..],[..],...], ...]}`; sample k is at t = k*dt_s, one list per helper. waiting_total includes foreground jobs; the bound applies to waiting_borrowed.
- `series_1s`: per-second arrays `offered`, `timely`, `fg_released`, `fg_missed` (index = whole second of release or commit) for live counters.

Metrics are not in the trace; they are in `out/<scenario>/summary.json`: per policy and seed, timely useful rate over all offered requests, deadline-miss rate (1 - timely rate), outcome breakdown, per-helper utilization and queue depth, foreground miss rate and its percentage-point change versus the no-borrowing baseline (a B0 run with the same seeded foreground schedule and failures), plus a cross-seed `comparison` block.
