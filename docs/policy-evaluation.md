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

## Board stage (written, not run on the boards)

```sh
python -m fleetmesh.policy_runs boards --deployment runs/<private>.json --plan runs/<private>/week3-board-plan.json --budget-min N
python -m fleetmesh.policy_runs boards --resume runs/week3-board-<rev>-<UTC> --budget-min N
python -m fleetmesh.policy_runs boards --deployment ... --plan ... --budget-min N --dry-run     # validate and list the arms, start nothing
```

The driver is `src/policy_boards.py`, in the style of the Week 2 board driver (`docs/runtime-acceptance.md`).

- **Private files.** The deployment file (Week 2 keys plus `foreground_providers`, `nano_sha256`, `throttled_query`, per-board `clock_script`, `config_path`, `policy_path`, `nano_path`) and the plan file stay under `runs/`. The plan carries every setting (copy `configs/week3-board-plan.template.json`, all nulls, so the template cannot run); a board run needs plan `status: approved` (owner approval of the calibration settings, OD1). The run directory records only a redacted deployment summary and the file digests. `commands.txt` still lists board commands, so the run directory is private (ignored by Git).
- **Run ID and layout.** `week3-board-<rev>-<UTC>` (`week3-standin-...` for the stand-in). `state.json` holds per-arm status, `arms/<arm>/` the raw data and `.done` marks an accepted arm. Each attempt gets a fresh helper wire run ID derived from the run name and the attempt name and recorded in `wire-run-ids.txt`; a reused ID is refused.
- **Stages, in value order.** B-0 (preflight, then the Week 2 scenario `B01` through `acceptance boards`), B-2 (B4 and B0 each with a control, one B4 stale arm), B-3 (the plan's allowance grid plus the no-allowance reference, each with a control), B-1 (policy and variant smoke without controls) and B-4 (reversed repeat). Pair order alternates per point and per repeat.
- **Budget gate.** Before each arm the remaining `--budget-min` must cover the arm estimate plus the plan's margin, else the run stops as `paused-budget` (exit 4) and resumes later.
- **Resume.** A resumed run skips accepted arms, repeats a failed or rejected arm once as `<arm>-a1` and never a third time. It refuses to resume if the deployment or plan file changed.
- **Preflight (exit 3).** The Week 2 checks plus: equal runtime and policy config digests on both boards (and the runtime copy byte-exact with the approved profile), policy and guard pairing per arm, `STALE4` at most the foreground minimum release gap, the idle-admission check, the Nano digest on the Pi, the foreground providers starting with CUDA, Pi `get_throttled` `0x0`, a Jetson loopback UDP probe and the chrony reference ID.
- **Clock rules (same as Week 1).** Collectors run on both boards through each arm in before, during and after phases; the arm's bound (`clock_qualification bound`, drift-based) must be at most 5 ms and at most 10 percent of the smallest cross-host timing margin, with no step, restart, reboot or source switch. The start anchor is taken from the Pi clock with the plan's lead. An arm failing a rule is rejected: retained, excluded from pairs and repeated once. Deadlines always use host-local monotonic clocks.
- **Board driver limits.** It supports steady foreground schedules only (period and jobs), so OD1 c's recommended 100 ms plus or minus 40 ms regime cannot be expressed yet. Its preflight CUDA check uses the helper's session providers (`foreground_providers`), not each arm's foreground `run_start`.
- **Timeouts and cleanup.** Each arm has a hard timeout; on failure every process is killed by its PID file on its own host and the traces are still fetched.
- **Stand-in.** A deployment with `kind: stand-in` runs the same orchestration on loopback with the fake-service model and a synthetic clock result. It is labelled not board evidence.
- **What was verified at which layer.** Unit tests (`tests/test_policy_boards.py`) and a stand-in run cover the session logic, resume, the budget gate, preflight evaluation, clock evaluation and orchestration on loopback. The ssh paths (host commands, fact collection, the real clock collectors) are written but have not run against hardware.

## Draft held-out manifest

`runs/week3-heldout-manifest-draft/` is produced by `evaluation manifest` from a design file whose seed, block count, dataset, schedule, link condition and digests are all `pending`. It is a draft only (`status: draft`), not an approved or frozen design. Held-out split, approved settings, repeats, uncertainty and disrupted-run rules and the miss budget also stay `pending`.

## Not run (pending owner decisions)

- C4, the quality rule table: `evaluation quality` refuses to run without an approved split (OD2). Only the code and fixture tests exist.
- `evaluation split`: no split has been generated (sizes, seeds and exclusions are OD2).
- Held-out runs, tuning, frozen settings and any significance claim are not run (OD2 to OD4).

## Fixture deviations from the plan (recorded in `policy_scenarios.py`)

- Remote attempt estimate 60 ms (plan 150) and handoff estimate 50 ms (Week 2 base 100), so B3 and B4 borrow at all.
- Heavy foreground period 40 ms (plan 50), so the B4 guard sees risk with the fixture services.
- P2b helper service 120 ms (plan 300): a 300 ms helper never returns an OK reply inside the attempt timeout, so B2 learns nothing.
- Requester schedule shape (bursts), P and V scenarios last 10 s, C1 and C2 last 30 s.
- P5b uses a 150 ms requester deadline and freshness (fixture base 400 ms) so B5's idle estimate exceeds the budget and it places locally.
- The requester's fake Nano uses the same `--fake-service-ms` as its fake Tiny, so the Nano variants run the Pi lane at the Nano service time (50 ms).
