# Policy evaluation (Week 3)

How to run and read the Week 3 policy harness: the workstation loopback scenarios, the B3 allowance sweep (C1), the foreground guard check (C2), the evaluation tools and the metrics. The design is in the reviewed Week 3 plan and the Version 1 runtime details of `docs/checkpoint-1/architecture-and-contracts.md`. Every setting used here is a test-only fixture (`status: test-provisional`). Nothing is approved, selected or frozen.

## What this layer is and is not

The workstation layer runs the real helper, foreground stream and requester as separate loopback processes. The device, the services and the detections are fake: a shared fake device (`python -m fleetmesh.fake_device`, concurrency 1) serializes foreground and borrowed work on purpose, which is not how the Jetson GPU behaved at the Week 1 loads. Outputs from this layer carry the label **harness exercised, not a result**. A workstation curve is never a tradeoff, a guard result or a held-out result, and loopback runs report timely valid rates only because fake detections cannot be scored.

## Pieces

| Piece | Command | Role |
| --- | --- | --- |
| Policy run driver | `python -m fleetmesh.policy_runs workstation [--only P0,P4d] [--skip-unit] [--skip-calibration] [--seconds N] [--sweep-seconds N]` | Runs the scenario catalog, C1 and C2 and writes `runs/week3-workstation-<rev>-<UTC>/`. |
| Scenario catalog | `src/policy_scenarios.py` | Data: fixture runtime and policy profiles, fake service times, schedules, scenarios P0 to P5, VS, VP1 to VP3, the C1 grid and the C2 pairs. Records each deviation from the plan's fixture values next to the value. |
| Policy checker | `python -m fleetmesh.policy_check --pi --jetson [--foreground] --expect --out` | Runs the Week 2 `trace_check` and adds the policy, guard, parallel and foreground invariants (`src/policy_check.py`). `trace_check.py` itself is unchanged. |
| Evaluation tools | `python -m fleetmesh.evaluation score\|summarize\|foreground\|pair\|sweep\|split\|manifest\|quality` | Metrics from retained traces (below). |

## Run directory

`README.md`, `commands.txt`, `revision.txt`, `digests.txt`, `unit/`, `scenarios/<id>/{config.json,policy.json,expect.json,pi.jsonl,jetson.jsonl,foreground.jsonl,check.json,summary.json}`, `calibration/b3-sweep/` and `calibration/b4-guard-check/` (each arm in its own directory, plus `sweep.{json,csv,txt}` or `guard-check.{json,txt}`) and `summary.json`, which records C4, the split and the held-out run as not run. A failed attempt gets a new directory.

An arm starts a fake device, the helper (guard per policy), the foreground stream and the requester with one shared start anchor. A helper-only control runs the same processes without the requester. Wire run IDs derive from the run name and the arm ID. The requester schedule is bursty on purpose (two requests 10 ms apart every 250 ms, 8 offers per second) so the Pi lane is busy for the second request and the remote route is exercised.

## Metrics

- **Timely valid rate:** committed `SUCCESS` over all offered observations.
- **Timely useful rate:** `SUCCESS` and the scorer passes, over all offered observations. It needs the real detector and a scoring file (`evaluation score`, parameters `status`, `score_threshold`, `overlap_threshold`; `status` stays `draft` until the owner approves a split and thresholds). Overflow, `NO_FEASIBLE_ROUTE`, refusals, expiry, late and invalid outcomes stay in the denominator.
- **Scoring rule:** a present image (at least one non-crowd person annotation) is useful when a person detection at or above the score threshold has IoU at or above the overlap threshold with an eligible annotation. An absent image is useful when no person detection at or above the threshold remains after ignoring detections whose area lies mostly (at or above the overlap threshold) inside a crowd region.
- **Foreground miss rate:** late, overflow, execution failure and not completed jobs over all scheduled jobs.
- **Paired deltas:** `delta_pp = 100 x (miss_treatment - miss_control)`, the p95 and p99 foreground response deltas in ms, and each arm's minimum slack `min(deadline - physical_done)` over completed jobs (it may be negative). `evaluation pair` rejects mismatched foreground schedule, link, providers, runtime or policy digests or helper revision, rejects a control with any borrowed `admission` or `dispatch` inside its foreground window, and requires borrowed activity in the treatment (any helper admission counts, so an all-refused point still pairs) except for B0.
- **No selection:** `evaluation sweep` lists every point and repeat and selects, ranks and budgets nothing. Misses may stay at zero, so the tail deltas and minimum slack are the expected visible signal.

## Reading the C1 curve and the C2 table

`calibration/b3-sweep/sweep.txt` has one line per allowance point (0, 100, 200, 400 ms per 1000 ms window, plus a no-allowance reference that pairs the B3 requester rule with the common guard), each with its own paired control. `calibration/b4-guard-check/guard-check.txt` has the B4 row (with `FOREGROUND_RISK` refusals) and the B0 row, which is the noise floor of the paired delta. The linked P4s (stale signal) and P4d (dispatch recheck) scenarios are in `scenarios/`. On this layer all of it is labelled harness exercised. Only board runs can produce a citable curve.

## Not run (pending owner decisions)

- C4, the quality rule table: `evaluation quality` refuses to run without an approved split (OD2). Only the code and fixture tests exist.
- `evaluation split`: no split has been generated (sizes, seeds and exclusions are OD2).
- Held-out runs, tuning, frozen settings and any significance claim are not run (OD2 to OD4).

## Fixture deviations from the plan (recorded in `policy_scenarios.py`)

- Remote attempt estimate 60 ms (plan 150) and handoff estimate 50 ms (Week 2 base 100), so B3 and B4 borrow at all.
- Heavy foreground period 40 ms (plan 50), so the B4 guard sees risk with the fixture services.
- P2b helper service 120 ms (plan 300): a 300 ms helper never returns an OK reply inside the attempt timeout, so B2 learns nothing.
- Requester schedule shape (bursts), P and V scenarios last 10 s, C1 and C2 last 30 s.
- Scripted-monitor scenarios (P4s, P4d) pass `--pause-publish-ms` to silence the foreground heartbeat, which otherwise keeps publishing the empty core state in script mode.
- The requester's fake Nano uses the same `--fake-service-ms` as its fake Tiny, so the Nano variants run the Pi lane at the Nano service time (50 ms).
