# FleetMesh Week 3 planning draft (archived record)

Copied from the working plan `runs/week3-plan-draft/plan.md` at `ec2a6eb`; superseded on 2026-11-30 by [the master plan](../master-plan.md). Its decisions are recorded in the architecture runtime details, [policy evaluation](../policy-evaluation.md), the [held-out freeze](../week3-heldout-freeze.md) and the [decision log](../decisions-and-talking-points.md). The body below is unedited and in the drafting voice of the time.

---

# FleetMesh Week 3 plan: policies and calibration (draft, revision 2)

Status: Planner draft revised after the independent Reviewer's verdict ("revise first; the design stands"). Not approved. Workstation-only planning: no board contact, no source edits and no commits. Worktree `fleetmesh-wt-week3`, branch `feat/week-three-policies`, base `23757fc`. Two branches are merged in before T1 (§6, T0): the Week 2 fix pass, now committed on `feat/week-two-runtime` (`d077067..eddd62e`), and `main` (`a036bda`, five docs commits ahead).

Revision 2 changes, one per Reviewer finding:

1. Foreground tail and slack are now reported, with a slot in §2 for the heavier pair and two new OD1 c options.
2. The OD1 e B4 estimates are re-derived from service times.
3. Workstation curves are labelled "harness exercised" only.
4. The `TRANSIENT_FAILURE` eligibility question is now OD5.
5. T0 merges both branches before T1, and the T1/T2 overlap option is dropped.
6. C4 and the split are gated on OD2.
7. Low fixes to P5, `STALE4`, `pair` and C1.

Owner constraints for this window (2026-11-27, relayed by the Orchestrator; already recorded on `main` in `09bb400`, so T4 does not re-record them):

1. The owner is away for 3 to 4 hours. Plan approval is delegated to the Orchestrator only if the independent Opus Reviewer approves the plan and it contains no undocumented decision.
2. B3 is reported as a tradeoff curve with **no miss budget**. **Nothing is frozen** as a final setting in this window.
3. Any real undocumented decision is skipped and recorded for the owner (§11). This plan adopts none.
4. Usage limits: about four large implementation tasks for Sonnet-class implementers and few, batched review passes.
5. The board stage is optional. It runs only if at least 90 minutes of board time remain after the Week 2 board acceptance session. It must be a scripted, resumable run with run IDs and the same clock-qualification rules as Week 1.

Sources read: `AGENT.md` (workspace root); `docs/repository-map.md`; `docs/checkpoint-1/specification.md`; `docs/checkpoint-1/architecture-and-contracts.md` including "Version 1 runtime details"; `docs/checkpoint-1/implementation-and-evaluation-plan.md` (policies, held-out evaluation, commissioning record); `docs/runtime-acceptance.md`; `docs/performance-profiling.md` and `docs/decisions-and-talking-points.md` on `main` at `3d55121` (`main` is now at `a036bda`; `09bb400` and `a036bda` were not read for this revision); `src/{requester_core,requester,rpc,helper_admission,runtime_config,telemetry,fake_detector,acceptance,acceptance_scenarios,profiling,__main__}.py` (skimmed where noted); the diff stat and the requester, telemetry and rpc hunks of the open Week 2 fix pass; `runs/week1-load-pilot-20261126T214615Z/{analysis.txt,RUN-NOTES.md}`; the paired-run driver logs, arguments and `.done` markers; `runs/week1-constrained-c0c22b3-20261127T010554Z/{README.md,analysis-rows.json,driver-log.txt}` (the only analysis output there); `fleetmesh-wt-presentation/presentation/sim/{README,CALIBRATION}.md`; `FleetMesh-Knowledge-Archive/09-Decisions-Assumptions-and-Open-Questions.md` (open questions only).

## 0. One-read summary

- **Goal (Milestone 3).** Implement B0–B5 on the Week 2 runtime. Exercise the two separate fallback variants: sequential Nano fallback and immediate parallel. Produce the B3 allowance tradeoff curve with paired helper-only controls. Check the B4 foreground guard. Build the held-out evaluation harness and a **draft** held-out manifest. Under the owner's constraint, the milestone's "obtain approval for the settings used in held-out comparisons" stays open. Nothing is frozen.
- **Design (§3).** A `Policy` interface replaces the Week 2 fixed `RoutePolicy.initial`. The retry gate, reserve, fallback, commit and terminal machinery stay as reviewed. A `RouteCostEstimator` combines calibrated profiles, the Pi lane state and a `ReplyTimingTracker` of recent OK Jetson reply timings, and falls back to the conservative calibrated estimate when feedback is stale or missing. B3 (`fixed-allowance`) and B4 (`foreground`) guards plug into the existing helper guard hooks, extended to receive the coordinator's in-lock time and a dispatch callback. A separate Jetson foreground process (schema-v1 trace) publishes its state to the helper over a loopback datagram channel. A workstation fake-service model, a shared fake device, gives loopback contention between foreground and borrowed work. No `.proto` change.
- **Tasks (§6).** In T0 the Orchestrator merges `feat/week-two-runtime` and `main` into this branch before T1. Then four Implementer tasks land in sequence on `feat/week-three-policies`:
  - **T1**, the Pi policy engine and the shared Week 3 schema;
  - **T2**, the helper guards, foreground stream and fake-service model;
  - **T3**, workstation scenarios, the trace checker, calibration and the evaluation harness;
  - **T4**, the resumable board-stage driver, the draft held-out manifest and docs.

  Reviews: R1 covers T1 and T2, R2 covers T3 and T4 with the workstation evidence, and QA runs once (Q1). A second QA pass runs only if the board stage runs.
- **Evidence (§7).** Three layers:
  - **U**, unit tests with fake clocks;
  - **L**, workstation loopback with the fake-service model (`runs/week3-workstation-<rev>-<UTC>/`);
  - **B**, an optional board stage (`runs/week3-board-<rev>-<UTC>/`). B is gated on 90 minutes of board time after the Week 2 board acceptance and on owner decision OD1.

  Every exit item (§9) is marked *met on workstation*, *met on boards* or *not run*. Anything not run on boards is labelled as such (§10).
- **Owner decisions (§11).** Each has a recommendation:
  - OD1, the board-stage parameter package;
  - OD2, the quality rule and the calibration/held-out split;
  - OD3, the held-out analysis rules;
  - OD4, the freeze of held-out settings, deferred by owner instruction;
  - OD5, whether a `TRANSIENT_FAILURE` channel keeps remote eligible. This is for later; the Week 2 behavior ships. Work that depends on an open decision is gated and recorded as not run. It is never run on an assumed answer.

## 1. Scope and non-goals

**In scope:**

- B0–B5 placement rules on the Pi and the estimator with staleness handling;
- B3 and B4 helper guards with dispatch recheck;
- the Jetson foreground stream as a schema-v1 process with a state channel;
- the sequential Nano fallback and immediate parallel variants (kept separate);
- the policy configuration file;
- trace additions;
- the trace checker's policy, guard and foreground invariants;
- the calibration harness (B3 sweep curve, B4 guard check, a draft quality-rule table on the workstation);
- the held-out evaluation harness (metrics, pairing, manifest builder);
- the workstation driver and the resumable board-stage driver;
- docs.

**Out of scope:**

- held-out comparisons (Week 4);
- the monitoring view, report and demo (Week 4);
- freezing any setting (owner instruction);
- a miss budget or a single B3 operating point (owner instruction);
- Jetson queue polling, Wi-Fi, TensorRT, MAXN_SUPER and stricter all-class scoring (time-permitting extensions);
- changes to the approved contract semantics, including the B4 serial timeline (see §10);
- the constrained-link condition (pending Week 1 item; not exercised in Week 3).

`remote-fallback` remains a Week 2 test harness mode and is not B5. Week 2 modes `local`, `remote` and `remote-fallback` keep their exact behavior so that the Week 2 acceptance evidence stays valid.

## 2. Evidence base

Measured inputs (draft settings, none frozen):

| Quantity | Value | Run ID |
| --- | --- | --- |
| Pi Tiny service, 4 threads, p50 / p95 / p99 | 103.7 / 107.0 / 120.6 ms | `week1-cpu-warm-c0c22b3-20261126T205636Z` |
| Pi Nano service, 4 threads | 50.9 / 53.1 / 54.7 ms | same |
| Jetson CUDA Tiny service, 1 thread | 24.8 / 27.5 / 30.4 ms | `week1-jetson-accel-3fea0df-20261126T212015Z` |
| Pi-to-Jetson remote latency at 8 per second, p50 / p95 / p99 (Pi submission to validated reply) | 52.0 / 58.1 / 63.4 ms; helper worker p50 47.0 ms | `week1-load-pilot-20261126T214615Z` |
| Remote capacity | Clean to 16.1 per second; knee 16 to 20; beyond it fast `RESOURCE_EXHAUSTED` refusals, no timeouts | same |
| Foreground interference (100 ms period, 100 ms deadline, cap 2, 300 offers, CUDA, 25 W) | 0 of 300 misses in all 24 arms (0.0 pp) at 8 and 16 borrowed per second; foreground p95 51 to 57–60 ms at 8 per second; 36–44 percent of borrowed ONNX overlapped foreground ONNX | `week1-paired-c0c22b3-20261126T235708Z`, `week1-paired-c0c22b3-20261127T003015Z` |
| Week 2 runtime test profile (approved as test-only, not for policy comparisons) | Deadline and freshness 1500 ms, local estimate 121 ms, helper max pending 25; handoff 25 ms and connect 10 ms provisional and probe-guarded | `main` `3d55121` |

Two Week 1 items are not yet usable as evidence:

- **Heavier-foreground pair, `week1-paired-c0c22b3-20261127T014355Z`** (50 ms period, 100 ms deadline, 8 per second borrowed). Still running at revision 2. As relayed by the Reviewer, its first pair (steady, repeat 1) had 0 of 300 misses in both arms, and foreground p99 rose only from 46 to 52 ms against the 100 ms deadline. So zero misses now look likely even under the heavier regime.

  > **SLOT, to fill when the run finishes:** per-pair misses (helper-only and shared), the delta in pp, foreground p95 and p99 per arm, minimum slack, overlap and clock bound. Until then, §4 C1, OD1 c and §10 assume a possibly flat miss curve.

- **Constrained link.** `week1-constrained-c0c22b3-20261127T010554Z` is now recorded on `main` at `a036bda`, which this revision did not read. Week 3 uses it for no setting.

Implications for the design:

- **Sparse versus busy service.** Sparse borrowed requests run slower on the helper than the busy-state profile (47 ms against 25 ms) because the GPU clocks idle between requests. Remote estimates therefore come from recent reply timings, not from the busy profile.
- **Interference shows in tails, not misses.** The GPU absorbed concurrent borrowed and foreground work with no misses at both measured foreground loads so far. Interference appears in the foreground tail and the remaining slack. The calibration tables therefore report paired foreground p95 and p99 deltas and minimum slack beside the miss delta (§4). Any miss tradeoff needs a tighter foreground deadline or more borrowed load (OD1 c, unadopted options).
- **Estimates and margins.** Fallback reserves and screens need Pi Tiny p99 (120.6 ms) or Nano p99 (54.7 ms) plus validation and handoff. Remote replies at 8 per second fit in about 63 ms at p99 on the direct link.
- **Simulation.** `fleetmesh-wt-presentation/presentation/sim` is a reference, not evidence. It models foreground and borrowed work in one shared FIFO, contradicted by the measured concurrency. It reads B3 as "reserve plus depth allowance", not the contract's rolling service-time allowance. Its B3 and B4 settings were never tuned. Week 3 implements the contract and takes no numbers from the simulation.

## 3. Design specification

Notation follows "Version 1 runtime details". All times are integer ns on the acting node's monotonic clock. `t` is a fresh clock read. `<` never becomes `≤`. No cross-host timestamp subtraction is used anywhere.

### 3.1 Components

| Node | Component | Module | Notes |
| --- | --- | --- | --- |
| Pi | Policy engine | new `src/policy.py` | `ReplyTimingTracker`, `RouteCostEstimator`, policies B0–B5, `seq-nano`, `par-nano` |
| Pi | Requester core | `src/requester_core.py` | Calls `policy.initial(view)`; Week 2 retry gate, reserve, fallback, commit and terminal logic unchanged; adds the parallel branch logic and `LocalLane.withdraw` |
| Pi | Requester runtime | `src/requester.py` | `--policy`, `--policy-config`, local model (Tiny or Nano), cancellable RPC, `--start-at-unix-ns` |
| Jetson | Guards | new `src/guards.py` | `TrackingGuard` base, `FixedAllowanceGuard` (B3), `ForegroundGuard` (B4), `ForegroundStateReceiver` |
| Jetson | Coordinator | `src/helper_admission.py` | Guard hooks receive the in-lock `t`; adds `on_dispatch`; adds `guard` trace events |
| Jetson | Foreground process | new `src/foreground.py` | Separate process with its own detector session; schema-v1 `foreground_*` events; publishes state |
| Both | Policy config | new `src/policy_config.py`, `configs/week3-policy.template.json` | Strict loader; one file, same digest on every node |
| Workstation | Fake-service model | new `src/fake_device.py`, `src/fake_detector.py` | Shared fake device that serializes fake inference across processes |
| Workstation and boards | Harness | new `src/policy_scenarios.py`, `src/evaluation.py`, `src/policy_runs.py`; `src/trace_check.py` | Scenarios, checker, metrics, calibration, manifest, drivers |

The foreground runs in a separate process with its own model session, as approved ("The foreground process runs with its own model session and timing instrumentation"). It uses Week 1 foreground semantics so that Week 3 numbers stay comparable with the paired trials: one worker, an in-flight cap counting queued and running jobs, every admitted job run to completion, and a miss when completion is at or after the deadline, on overflow or on execution failure.

### 3.2 Policy interface on the requester core

`Requester.handle(obs)` builds a `RouteView` at a fresh `t`, calls `policy.initial(view)` and executes the returned `Placement`. Everything after the initial decision reuses the Week 2 paths: `_remote_route` (retry gate, `W`, timeouts), `_after_remote_failure` (fallback recheck), `_enqueue_local`, `step_local` and `_commit`.

```text
RouteView (read-only, built at t):
  t, cutoff_ns (C), lane_pending, lane_active, lane_has_capacity,
  local_estimate_ns, reply_estimate_ns, remote_estimate_ns, estimate_source, estimate_age_ns, feedback_samples,
  reserve_ns = reserve_dispatch(t)      (0 when the policy has no sequential fallback)
  caller_wait_ns = C − reserve_ns − t   (positive time for a remote attempt)
  remote_available                      (§3.4)
Placement:
  decision ∈ {local, remote, parallel, skip}, reason, eligible (route list), excluded (route → reason)
Policy attributes:
  name, fallback_allowed, uses_reserve, parallel, local_model ∈ {tiny, nano}
```

Exactly one `placement` event with `phase=initial` carries the policy decision fields for each routed observation. In `par-nano` an initial `placement` with `decision=parallel` precedes the per-branch events. Week 2 modes map to wrapper policies with Week 2 semantics, so existing tests pass unmodified.

### 3.3 Route-cost estimator and reply-timing tracker

```text
S_local          = LOCAL_SERVICE_ESTIMATE (Tiny lane) or NANO_SERVICE_ESTIMATE (Nano lane)
est_local(t)     = ceil((pending + active + 1) / LOCAL_WORKERS) × S_local + VALIDATION_ESTIMATE
                   (identical to the Week 2 local_reserve form; the Pi's local queue state)

Tracker samples  = (end_ns, rpc_ns) for every remote attempt whose canonical status is OK
fresh(t)         = the newest FEEDBACK_WINDOW samples with t − end_ns < FEEDBACK_STALE
reply(t)         = nearest_rank(rpc_ns over fresh(t), FEEDBACK_QUANTILE)  if |fresh(t)| ≥ FEEDBACK_MIN_SAMPLES
                 = REMOTE_ATTEMPT_ESTIMATE                                  otherwise (conservative calibrated value)
est_remote(t)    = reply(t) + VALIDATION_ESTIMATE
estimate_source  = recent | stale (OK samples exist but too few fresh) | missing (no OK sample yet)
estimate_age_ns  = t − newest OK end_ns (absent when missing)
nearest_rank(x, q‰) = sorted(x)[ceil(q × n / 1000) − 1], with q in 1..1000 (q = 1000 is the maximum)
```

Rules and rationale:

- **OK replies only.** Only replies with status OK feed the tracker. Refusals and transport failures return quickly and would bias the completion estimate downward. They are traced but excluded.
- **Pi-side timings only.** Timings are `rpc_ns` measured on the Pi, so no Jetson queue is polled and no cross-host timestamps are used.
- **Retry gate unchanged.** The retry gate keeps the reviewed Week 2 form `t + REMOTE_ATTEMPT_ESTIMATE < C − reserve_dispatch(t)`. That estimate includes the reconnect allowance an `UNAVAILABLE` retry may need. Week 3 replaces only the initial route decision, as stated in Week 2 ("Week 3 replaces it with the estimator").
- **Thread safety.** The tracker is thread-safe because `rpc_end` events can arrive out of end-time order.

### 3.4 Policy rules

Base eligibility follows the contract: positive observed time, model and route availability, and applicable capacity.

```text
local base-eligible   ⇔ lane_has_capacity ∧ t < C                      else LOCAL_QUEUE_LIMIT | CUTOFF_PASSED
remote base-eligible  ⇔ remote_available ∧ caller_wait_ns > 0          else REMOTE_UNAVAILABLE | CALLER_WAIT_EXHAUSTED
local screen (B3, B4, B5 local)  ⇔ t + est_local(t) < C                else LOCAL_ESTIMATE_LATE
remote screen (B3, B4)           ⇔ t + reply(t) < C − reserve_ns      else REMOTE_ESTIMATE_LATE   (the caller-wait limit W)
fastest(set) = the route with the smaller completion estimate (est_local vs est_remote); a tie goes to local
remote_available ⇔ the run has a channel ∧ its connectivity state ≠ SHUTDOWN
```

This keeps the Week 2 behavior, in which a channel in `TRANSIENT_FAILURE` stays remote-eligible. Whether that should change during an outage is owner decision OD5 (§11), deferred, with no code change now.

| Policy | Initial decision | Fallback | Helper guard |
| --- | --- | --- | --- |
| B0 | Always `local`. Week 2 `local` mode: enqueue refusals end as `CUTOFF_PASSED` or `LOCAL_QUEUE_LIMIT`. | None | none (no RPC) |
| B1 | Always `remote`. Week 2 `remote` mode: no reserve, one budget-gated retry on `UNAVAILABLE`. | None | `common` |
| B2 | `fastest` over base-eligible routes. No cutoff screen. None eligible gives `skip` with `NO_FEASIBLE_ROUTE`. | Week 2 sequential Tiny fallback | `common` |
| B3 | `fastest` over routes that are base-eligible and pass their screen. None gives `NO_FEASIBLE_ROUTE`. | Same | `fixed-allowance` |
| B4 | Same object as B3 (requester parity) | Same | `foreground` |
| B5 | Remote if base-eligible. Otherwise local if base-eligible and screened. Otherwise `NO_FEASIBLE_ROUTE`. That case is reachable only with no usable channel or at `t ≥ C`, because an infeasible local route sets the reserve to 0 and remote then stays eligible. | Same | `common` |

The **local-first terminal rule** applies to B2–B5: a local initial attempt is terminal, and no remote attempt follows it. Remote decisions under B2–B5 compute `reserve_dispatch` and `W` exactly as Week 2 `remote-fallback`. **Parity:** B3 and B4 instantiate one `SharedPlacement` class whose `name` differs. A unit test asserts identical decisions over a grid of views. The trace checker asserts the rule class recorded in `run_start`.

New terminal reasons:

- **`NO_FEASIBLE_ROUTE`:** no route was eligible at the initial decision. This applies to B2–B5 and to `par-nano`.
- **`ALL_ROUTES_FAILED`:** in `par-nano` only, both branches ended without a commit.

The existing reasons keep their Week 2 meanings. `CUTOFF_PASSED` and `LOCAL_QUEUE_LIMIT` now also cover a local initial decision under any policy, which loses a capacity race between the decision and the enqueue.

### 3.5 Fallback variants (separate experiments)

- **`seq-nano`** (sequential smaller-model fallback). Remote Tiny first, then one local **Nano** fallback, using exactly the Week 2 `remote-fallback` mechanics. The lane runs Nano. The reserve uses `NANO_SERVICE_ESTIMATE` (the profiled Nano interval). `app_terminal` records `winner_model=nano` and the new `winner_model_manifest_sha256`. Nano is never chosen initially, so the variant stays directly comparable with `par-nano`.
- **`par-nano`** (immediate parallel). At the initial decision:
  - Enqueue one local Nano attempt if it is local base-eligible. There is no estimate screen, but the same validity and lane bounds apply.
  - Start the remote Tiny route if it is remote base-eligible. The remote branch follows B1 rules: no reserve, timeout `C − t_s`, and one budget-gated retry on `UNAVAILABLE` with reserve 0.
  - If neither branch can start, the decision is `NO_FEASIBLE_ROUTE`.
  - The first candidate to pass validation and commit strictly before `C` wins (the existing `Observation.commit`).
  - On a **local win**, the requester cancels the in-flight RPC through the cancellable call handle. `rpc_end` then carries `status=CANCELLED`, `status_source=library` and `requester_cancelled=true`. Cancellation never triggers a retry. The helper sees `CALL_CANCELLED`, and its running work stays charged through physical completion (Week 2 behavior).
  - On a **remote win**, the requester calls `LocalLane.withdraw(obs)`. If the item is still queued it is removed (`queue` with `action=withdraw`). If it is running, it finishes and its result is traced with `committed=false`.
  - A **remote refusal** leaves the local branch running.
  - The observation ends with `ALL_ROUTES_FAILED` only after both branches have ended without a commit. The branch counter lives on the observation under its lock.
  - The run drain waits until the lane is idle, so losing work is traced before `run_end`.

Both variants use the `common` guard. They run with the same foreground and helper-only controls as the policies but are kept out of the six-policy comparison.

### 3.6 Helper guard hook extension (no wire change)

Week 2 exposes `reserve(key)`, `recheck(key)`, `charge(key, dispatch_ns, physical_done_ns)` and `release(key)`. Week 3 extends them as follows:

- `reserve(key, t)` and `recheck(key, t)` receive the coordinator's in-lock `t`, the same read used for the admission or dispatch decision, so boundary tests are exact.
- `on_dispatch(key, dispatch_ns)` is called after a successful recheck, when the entry becomes `RUNNING`.
- `release(key)` is called on every exit of a reserved entry that never dispatched: head expiry or guard refusal, as in Week 2.
- `detail()` returns the last decision's trace fields. The coordinator emits one `guard` event per guard action (§3.11).
- `CommonGuard` keeps its no-op behavior under the new signatures. Week 2 helper tests stay unmodified.
- Guards run under the coordinator lock and never block. `ForegroundGuard` reads a snapshot copied under the receiver's own lock.
- `TrackingGuard` keeps the borrowed-work view both guards need: queued keys with their reservation, active keys with `dispatch_ns`, and completed charges `(physical_done_ns, service_ns)`.

### 3.7 B3 fixed rolling service-time allowance

The rules follow the contract text for B3 ("reserved borrowed service estimates for queued and active work plus actual completed borrowed service charged in the frozen rolling window").

```text
E3 = B3 service estimate,  A3 = allowance (ns of borrowed service per window),  W3 = window
usage(t) = Σ_queued E3
         + Σ_active max(E3, t − dispatch_ns)                       (running reservation never below elapsed service)
         + Σ_charges{ t − W3 < physical_done_ns ≤ t } service_ns  (window start boundary excluded)
reserve(key, t):  refuse FIXED_ALLOWANCE  if usage(t) + E3 > A3,  else record key as queued at E3
recheck(key, t):  refuse FIXED_ALLOWANCE  if usage(t) > A3          (key's own E3 already counted)
on_dispatch:      queued → active with dispatch_ns
charge(key, d, p): active → charge (p, p − d)                       (reservation replaced by actual service)
release(key):     drop the queued reservation                        (expired or guard-refused, never ran)
```

- **Equality is allowed.** "Refuse work that would leave the configured budget exceeded" means exceeded is strictly `> A3`, so `usage = A3` is admitted. With `A3 = 0` every new key is refused.
- **What is traced.** `guard` events trace every reservation, recheck, charge (with `service_ns` and `overrun_ns = max(0, service_ns − E3)`), release and refusal with `usage_ns`, `allowance_ns`, `window_ns` and `estimate_ns`.

### 3.8 B4 foreground-informed guard

**Snapshot.** The foreground process publishes snapshots (§3.9) with these fields:

- `sample_ns` and `seq`;
- `boot_id`;
- the unfinished admitted jobs, each with `release_ns`, `deadline_ns`, `state` (queued or running) and `remaining_ns`. A queued job's `remaining_ns` is `FG_SERVICE_ESTIMATE`. A running job's is `max(FG_SERVICE_ESTIMATE − (sample_ns − start_ns), 0)`;
- the next scheduled release strictly after `sample_ns`, with its deadline.

The guard does **not** age `remaining_ns` by the sample age, which is the conservative choice.

```text
E4 = B4 borrowed service estimate,  M4 = safety margin,  STALE4 = staleness threshold
stale(t) ⇔ no snapshot ∨ t − sample_ns ≥ STALE4                 → refuse STALE_FOREGROUND_STATE
committed(t) at admission = Σ_queued E4 + Σ_active max(E4 − (t − dispatch_ns), 0)
committed(t) at dispatch  = Σ_active max(E4 − (t − dispatch_ns), 0)     (the candidate is the FIFO head)
cursor = t + committed(t) + E4 + M4                              (the candidate counted once)
for job in (unfinished jobs ∪ {next}) sorted by release_ns:      (next.remaining = FG_SERVICE_ESTIMATE)
    cursor = max(cursor, job.release_ns) + job.remaining_ns
    require cursor < job.deadline_ns                             → otherwise refuse FOREGROUND_RISK
```

- **Traced fields.** The guard traces the binding job: its `binding_release_ns` and `binding_deadline_ns`, `min_slack_ns` when every job fits, `deficit_ns = cursor − deadline` when one fails, `sample_ns`, `sample_age_ns`, `fg_backlog` and `snapshot_seq`. Signed quantities are split into the two nonnegative fields because the trace writer requires every `*_ns` value to be nonnegative.
- **Recheck.** The guard rechecks immediately before dispatch (`recheck`). A refusal there closes the entry without dispatch and releases it, so the Week 2 `queue` event with `action=guard_refuse` appears.
- **Conservative by design.** The timeline is serial, as approved, while the measured GPU runs borrowed and foreground work concurrently (§2). B4 is therefore conservative on hardware, and §10 records this.
- **Staleness bounds.** `STALE4` must be at most the minimum release gap of the arm's foreground schedule, so at most one release can occur unobserved after a sample. Three places enforce this:
  - the foreground process at start, since it loads both the policy config and the schedule;
  - the workstation and board drivers before each arm;
  - the policy-config loader, for `STALE4 > publish interval`.
- **Idle-admission check.** Before each arm the drivers also record whether `E4 + M4 + FG_SERVICE_ESTIMATE < FG deadline` holds. If it does not, B4 refuses borrowed work even when the foreground is idle. The arm still runs, but its README flags the condition.

### 3.9 Foreground stream process and state channel

`python -m fleetmesh.foreground` runs with a node role of `jetson` and writes a separate trace file using the arm's helper run ID (one run, several files, as in Week 2).

- **Schedule and anchor.** It reads a seeded `profiling schedule` file (format version 1) and uses the shared start anchor `--start-at-unix-ns`.
- **Admission and execution.** At each release, if queued plus running is below `FG_IN_FLIGHT_CAP` the job is enqueued. Otherwise it ends at once as missed with reason `OVERFLOW`. One worker runs jobs in FIFO order on its own detector session: Tiny on CUDA on the boards, the fake detector on the workstation.
- **Outcome.** A job is `on_time` iff `physical_done_ns < deadline_ns`. Otherwise it is `missed`: `LATE` for a completion at or after the deadline, `EXECUTION_FAILED` for a failure.
- **Publishing.** The process publishes a snapshot after every release, start and completion, and every `FG_PUBLISH_INTERVAL`.
- **Channel.** UDP datagrams go to `127.0.0.1:FG_STATE_PORT` as compact JSON with fields `v=1`, `seq`, `sample_ns`, `boot_id`, `jobs`, `next_release_ns` and `next_deadline_ns`, at most 2 KB each. UDP loopback works on Windows and Linux, unlike `AF_UNIX` on Windows Python.
- **Receiver rules.** The helper's `ForegroundStateReceiver` accepts only loopback sources and its own `boot_id`, so both processes share one monotonic clock. It ignores `seq` at or below the last accepted value and oversize or malformed datagrams. It keeps only the latest snapshot. The run's `seq` restarts per process. A new foreground process in a new arm uses a new helper process, so this does not matter.
- **Test-only modes.** These modes are inert without `--allow-fault-injection`, following the Week 2 Q2 precedent (hooks allowed on boards for acceptance, never for E1–E3):
  - `--script` publishes canned snapshots at set times without running jobs, for the loopback B4 stale and dispatch-recheck scenarios;
  - the fault hook `pause_publish` (`from_ms`, `to_ms`) is used for the board stale check.
- **Resource samples.** An optional `--resource-sample-ms` reads sysfs files named in the private deployment file and emits `resource_sample` events. It is off on the workstation and best-effort on the boards. Its absence is not a failure.

### 3.10 Policy configuration (`policy_config.py`)

Policy settings live in a new strict JSON file loaded by every node, with the same digest everywhere, beside the Week 2 runtime profile. The Week 2 runtime profile file and its digest stay untouched. Durations are in ms in the file and ns in the object. The loader rejects unknown, missing, null, boolean, non-integer and below-minimum values. `status` is `test-provisional` or `approved`. The committed template `configs/week3-policy.template.json` is all nulls, so it cannot load until a profile exists.

| Section | Field | Unit | Minimum | Read by |
| --- | --- | --- | --- | --- |
| `estimator` | `feedback_window`, `feedback_min_samples` | count | 1 | Pi |
| `estimator` | `feedback_quantile_permille` | count | 1 (maximum 1000) | Pi |
| `estimator` | `feedback_stale_ms` | ms | 1 | Pi |
| `variants` | `nano_service_estimate_ms` | ms | 1 | Pi |
| `b3` | `window_ms`, `service_estimate_ms` | ms | 1 | Jetson helper |
| `b3` | `allowance_ms` | ms | 0 | Jetson helper |
| `b4` | `service_estimate_ms`, `stale_ms`, `foreground_service_estimate_ms` | ms | 1 | helper; foreground reads the last |
| `b4` | `margin_ms` | ms | 0 | helper |
| `foreground` | `deadline_ms`, `publish_interval_ms` | ms | 1 | foreground |
| `foreground` | `in_flight_cap` | count | 1 | foreground |
| `foreground` | `state_port` | count | 1 (maximum 65535) | helper and foreground |

The loader enforces two relations: `feedback_min_samples ≤ feedback_window` and `b4.stale_ms > foreground.publish_interval_ms`. `b4.stale_ms ≤` the schedule's minimum release gap is checked where the schedule is known (§3.8). `run_start` records `policy_config_sha256` and `policy_settings_status` on every node. The B3 sweep writes one config per allowance point. Each point therefore has its own digest.

### 3.11 Trace additions (schema version 1, additive)

| Event | Additions |
| --- | --- |
| `run_start` | `policy` (B0–B5, `seq-nano`, `par-nano`, or the Week 2 mode), `rule` (for example `shared-placement`), `guard` (`none`, `common`, `fixed-allowance`, `foreground`), `local_model`, `policy_config_sha256`, `policy_settings_status`, `foreground_schedule_sha256`; new `role` value `foreground` |
| `placement` | `policy`, `local_estimate_ns`, `estimate_age_ns`, `feedback_samples`, `eligible` (list), `excluded` (object route → reason); `decision` adds `parallel`; `reason` adds `NO_FEASIBLE_ROUTE`; `estimate_source` values `recent`, `stale`, `missing` (Week 2 `fixed` stays for Week 2 modes) |
| `rpc_end` | `requester_cancelled` (bool) |
| `queue` (requester lane) | `action` adds `withdraw` |
| `dispatch`, `work_end` (requester lane) | `model` (`tiny` or `nano`) |
| `app_terminal` | `winner_model_manifest_sha256`; reasons add `NO_FEASIBLE_ROUTE`, `ALL_ROUTES_FAILED` (the Week 2 fix pass adds `winner_detections`, used by scoring) |
| new `guard` (helper) | `request_id`, `guard`, `action` (`reserve`, `refuse`, `recheck`, `recheck_refuse`, `dispatch`, `charge`, `release`), `reason`, `decision_ns`, `usage_ns`, `allowance_ns`, `window_ns`, `estimate_ns`, `service_ns`, `overrun_ns`, `committed_ns`, `min_slack_ns`, `deficit_ns`, `binding_release_ns`, `binding_deadline_ns`, `sample_ns`, `sample_age_ns`, `fg_backlog`, `snapshot_seq` |
| new `foreground_release` | `schedule_index`, `observation_id`, `jpeg_sha256`, `release_ns`, `deadline_ns`, `handled_ns`, `backlog`, `admitted` |
| new `foreground_terminal` | `schedule_index`, `outcome` (`on_time`, `missed`), `reason` (`LATE`, `OVERFLOW`, `EXECUTION_FAILED`), `release_ns`, `deadline_ns`, `dispatch_ns`, `physical_done_ns`, `service_ns`, `response_ns`, `decode_ns`, `preprocess_ns`, `onnx_ns`, `postprocess_ns` |
| new `resource_sample` | `source`, `values` (object of nonnegative integers, validated like `counters`) |

New instant `_ns` names are added to the contract's instant list: `decision_ns`, `sample_ns`, `binding_release_ns` and `binding_deadline_ns`. New count fields are added to `COUNT_FIELDS`: `backlog`, `fg_backlog`, `feedback_samples` and `snapshot_seq`. A foreground job missing a terminal event at `run_end` (disrupted run) is counted as missed with the analysis-level reason `NOT_COMPLETED`.

### 3.12 Workstation fake-service model

`python -m fleetmesh.fake_device --port P --concurrency K` is a tiny TCP loopback server. Each request carries a service time and blocks until a FIFO slot among `K` is free and the time has elapsed. `FakeDetector` gains `device=(host, port)` and a deterministic per-JPEG jitter: `service = base + digest[0] % (jitter + 1)` ms. The helper and the fake foreground share one device with `K = 1`, so borrowed work delays foreground work, which reproduces the simulator's serial assumption on purpose. The Pi lane's fake detector sleeps locally.

This model exists to exercise the guards, the sweep and the pairing pipeline. It is not FleetMesh behavior and is never cited as a result.

## 4. Calibration harness

All calibration outputs are **draft and unfrozen** (owner instruction). Every report table states the layer: workstation fake-service model, or boards.

- **C1 · B3 allowance sweep: tradeoff curve.** Inputs: a calibration requester schedule, a foreground schedule, a fixed window `W3` and an allowance grid. Each point is a B3 treatment arm paired with its own helper-only control arm (helper ready, foreground running, no requester process). Arms share the foreground schedule, start-anchor method, link and configs except `b3.allowance_ms`. Arm order alternates per point and per repeat. The grid includes two reference endpoints: `A3 = 0` (no borrowing) and a no-allowance reference (B3 requester rule with the `common` guard). Output `sweep.{json,csv,txt}` lists, per point and repeat:
  - offered count;
  - timely valid rate;
  - timely useful rate when scoring is meaningful (§5);
  - foreground miss rate in the treatment and the control, and the paired delta in pp;
  - `FIXED_ALLOWANCE` refusal rate;
  - fallback rate;
  - borrowed service per second;
  - foreground response p95 and p99 per arm and their paired deltas in ms;
  - minimum foreground slack per arm, `min(deadline_ns − physical_done_ns)` over completed jobs, which may be negative in analysis output;
  - success latency p50 and p95;
  - clock bound (boards).

  The harness selects nothing, applies no budget and marks no point as preferred. Because misses may stay at zero (§2), the tail deltas and slack are the expected visible signal.
- **C2 · Foreground guard check (B4).** Arms:
  - a B4 treatment with its helper-only control;
  - B0 with its control (the noise floor of the paired delta);
  - a stale-signal arm: `pause_publish` on the boards, `--script` on the workstation;
  - a dispatch-recheck arm: layer U deterministic, plus a scripted-monitor loopback scenario.

  Evidence:
  - `FOREGROUND_RISK` refusals at admission, with binding release and deficit;
  - `STALE_FOREGROUND_STATE` refusals;
  - at least one `recheck_refuse` with `queue` `action=guard_refuse` and zero dispatch for that key;
  - the paired foreground miss delta in pp, the paired p95 and p99 response deltas in ms, and the minimum slack per arm;
  - requester fallbacks.

  This covers S4 ("B4 insufficient-slack and stale-signal refusals, and B4 recheck just before dispatch") and S3 (refused work never reaches a worker).
- **C3 · Estimator calibration evidence.** Per arm, `evaluation summarize` reports the estimator inputs actually seen: `estimate_source` shares, `feedback_samples`, reply-estimate distribution against realized `rpc_ns`, local-estimate error against realized local completion, and screen exclusions. On the boards this is the evidence for proposing estimator values. It proposes and freezes nothing.
- **C4 · Quality rule table (code only in Week 3, run gated on OD2).** `evaluation quality` will run the workstation Tiny detector (CPU, labelled as such) over the calibration split. Per score threshold and overlap threshold it reports the person-detection rate on present images and the false-alarm rate on absent images. Running it needs an approved split: a draft split could put threshold-tuning images into held-out. T3 therefore builds the code and the fixture tests only, and **C4 is recorded as not run** until OD2 is answered.

## 5. Held-out evaluation harness and metrics

`python -m fleetmesh.evaluation` subcommands:

| Subcommand | Function |
| --- | --- |
| `score` | Joins `app_terminal` (`winner_detections`, Week 2 fix) with COCO person annotations for the dataset manifest's image IDs. **Present** image: at least one person detection at or above the score threshold whose IoU with an eligible (`iscrowd=0`) person annotation is at or above the overlap threshold. **Absent** image: zero person detections at or above the score threshold. Detections overlapping only crowd regions are ignored. Parameters come from a scoring file with a `status` (`draft` until OD2). |
| `summarize` | Per run, from retained traces. Counts offered (all `offer` events), timely valid (committed `SUCCESS`) and timely useful (`SUCCESS` and the scorer passes), with **rates over all offered observations**: overflow, `NO_FEASIBLE_ROUTE`, refusals, expiry, late and invalid outcomes stay in the denominator. Breaks results down by winner route and model. Reports success latency and terminal-failure latency separately, refusals by reason, retry and fallback rates, request and response bytes, losing work (count and service, Pi lane and helper `work_end` joined by request ID), helper guard actions, and estimator diagnostics (C3). |
| `foreground` | Per foreground trace: scheduled jobs from the schedule file; misses (late, overflow, execution failure, not completed) over **all scheduled jobs**; response p50, p95 and p99; minimum slack over completed jobs. |
| `pair` | Matches a treatment and its control. Requires equal foreground schedule digest and seed, link condition, provider and device settings, runtime and policy config digests apart from the swept field, and one helper revision. Rejects a control with any borrowed `admission` or `dispatch` inside its foreground window. Requires **borrowed activity** in the treatment except for B0, where activity means at least one helper `admission` event of any action. A `A3 = 0` point, where every attempt is refused, therefore still pairs. With a clock bound, checks cross-host coverage as Week 1 did. Reports `delta_pp = 100 × (miss_treatment − miss_control)`, the p95 and p99 response deltas in ms, and both arms' minimum slack. |
| `sweep` | Assembles C1 tables from pairs. |
| `split` | Deterministic calibration and held-out manifests with the existing selection rule (exclude listed IDs, sort by SHA-256 of `seed:id`), disjointness check and digests. Week 3 ships the code and fixture tests only. **No split is generated until OD2** gives the sizes, seeds and exclusions. |
| `manifest` | Builds a held-out run manifest from a design file. Each block repeats every policy B0–B5 once. **Each policy arm is paired with its own helper-only control** (E2: "Pair each policy trial with a helper-only trial"). Within a block the policy order is shuffled by the seed, and the control-first or control-second order alternates by repeat (the Week 1 method). The manifest records arm IDs, wire run ID derivation, config, dataset, schedule and model digests, and the link condition. Variants go in a separate manifest. Fields that depend on OD1–OD3 stay explicit `pending` markers. The output is labelled `draft`. |

Uncertainty and disrupted-run handling (OD3) are parameters of `summarize`, `pair` and `manifest`. Until OD3, outputs report per-repeat paired deltas, their mean and their min–max, and make no significance claims.

## 6. Tasks

Every Implementer works as follows:

- Read `docs/repository-map.md` and this plan's referenced sections first.
- Commit small scoped Conventional Commits on `feat/week-three-policies` only, with subjects of 50 characters or fewer and no co-author trailers (`AGENT.md`).
- Update `docs/repository-map.md` in the same commit as each new module.
- Hand back the exact commit range, reproduction commands and test output paths under `runs/`.
- Never commit to `main` or `feat/week-two-runtime`.

### T0 · Merges before T1 (Orchestrator does T0)

1. Merge `feat/week-two-runtime` (the committed Week 2 fix pass `d077067..eddd62e`, head `eddd62e`) into `feat/week-three-policies`. Then merge `main` (`a036bda`). Use `git merge --no-ff` for both, each with a Conventional subject of 50 characters or fewer and a bullet-list body.
2. After both merges, at the merged head, `python -m unittest discover tests` must pass and `python -m fleetmesh.acceptance workstation` must exit 0. T1 starts from that head.
3. Ask OD1–OD3 one at a time when the owner returns (§11). OD5 is for later. Nothing in T1–T3 waits on them.

### T1 · Pi policy engine and shared Week 3 schema

**Files.**

- New:
  - `src/policy.py`;
  - `src/policy_config.py`;
  - `configs/week3-policy.template.json`;
  - `tests/test_policy.py`;
  - `tests/test_policy_config.py`.
- Modified:
  - `src/requester_core.py`: `RouteView`, policy call, parallel branches, `withdraw`, model identity, new terminal reasons, tracker feed, lane-idle drain;
  - `src/requester.py`: `--policy` (mutually exclusive with `--mode`), `--policy-config`, Tiny or Nano lane detector, cancellable attempt, `--start-at-unix-ns`;
  - `src/rpc.py`: a `start_attempt` that returns a cancellable handle; `call_attempt` stays for existing callers;
  - `src/wire_status.py`: classify a client cancel as `CANCELLED` from source `library`;
  - `src/telemetry.py`: **all** §3.11 additions, including the helper and foreground events, so later tasks never touch the schema;
  - `src/__main__.py`: requester flags;
  - `tests/test_requester_core.py`, `tests/test_telemetry.py`, `tests/test_requester_loopback.py`;
  - `docs/checkpoint-1/architecture-and-contracts.md`: new subsection "Week 3 policy details" under Version 1 runtime details, covering §3.2–3.5, 3.10 and 3.11 as written here;
  - `docs/repository-map.md`.

**Named tests (must exist and pass).**

- In `test_policy.py`:
  - `test_tracker_nearest_rank_quantile_over_last_k_ok_replies`
  - `test_tracker_ignores_non_ok_and_reports_stale_and_missing`
  - `test_tracker_freshness_boundary_is_strict`
  - `test_local_estimate_counts_queue_waves_and_validation`
  - `test_remote_estimate_uses_conservative_value_when_stale_or_missing`
  - `test_b0_always_local_b1_always_remote`
  - `test_b2_picks_lower_estimate_and_ties_go_local`
  - `test_b2_does_not_screen_against_cutoff`
  - `test_b3_b4_local_screen_is_strict_at_cutoff`
  - `test_b3_b4_remote_screen_uses_caller_wait_limit`
  - `test_b3_and_b4_decisions_are_identical_over_a_view_grid`
  - `test_b5_prefers_remote_then_screened_local_else_no_feasible_route`
  - `test_remote_unavailable_only_without_channel_or_on_shutdown`
  - `test_policy_flags_fallback_reserve_parallel_and_model`
- In `test_policy_config.py`:
  - `test_template_is_all_null_and_rejected`
  - `test_valid_profile_converts_ms_to_ns_and_records_digest`
  - `test_unknown_missing_null_bool_and_bounds_rejected`
  - `test_relations_min_samples_and_stale_versus_publish_interval`
- In `test_requester_core.py`:
  - `test_initial_placement_carries_estimates_eligible_and_excluded`
  - `test_rpc_end_feeds_tracker_only_on_ok`
  - `test_local_first_choice_is_terminal_for_b2_to_b5`
  - `test_no_feasible_route_emits_one_terminal`
  - `test_seq_nano_reserve_uses_nano_estimate_and_records_manifest`
  - `test_parallel_local_wins_and_cancels_rpc_without_retry`
  - `test_parallel_remote_wins_and_withdraws_queued_local`
  - `test_parallel_remote_wins_while_local_runs_local_is_trace_only`
  - `test_parallel_remote_refusal_leaves_local_running`
  - `test_parallel_both_fail_gives_all_routes_failed_once`
  - `test_withdraw_races_pop_without_slot_leak`
  - `test_drain_waits_for_losing_local_work`
- In `test_telemetry.py`:
  - `test_week3_events_and_fields_validate`
  - `test_signed_quantities_use_split_nonnegative_fields`
- In `test_requester_loopback.py` (real gRPC loopback, fake helper):
  - `test_b2_moves_to_local_after_slow_replies`
  - `test_parallel_cancel_reaches_helper_as_call_cancelled`

**Done when:**

- `python -m unittest discover tests` passes with every existing Week 2 test unmodified;
- `python -m fleetmesh.acceptance workstation` exits 0 at the T1 head (Week 2 regression);
- no `.proto` change;
- helper behavior is unchanged (no helper module edits beyond `rpc.start_attempt`);
- the contract subsection matches §3.

### T2 · Helper guards, foreground stream and fake-service model

**Files.**

- New:
  - `src/guards.py`;
  - `src/foreground.py`, with a pure core (schedule, admission, miss rule, snapshot, injected clock) and a runtime with threads, detector, publisher, trace and CLI;
  - `src/fake_device.py`;
  - `tests/test_guards.py`;
  - `tests/test_foreground.py`;
  - `tests/test_fake_device.py`.
- Modified:
  - `src/helper_admission.py`: hook signatures, `on_dispatch`, `guard` events, release on every non-dispatch exit;
  - `src/rpc.py`: pass the guard and receiver into `InferenceService` and `serve`;
  - `src/fake_detector.py`: device client and deterministic jitter;
  - `src/__main__.py`: helper `--guard`, `--policy-config`, `--fake-device`; guard and policy fields in `run_start`;
  - `tests/test_helper_admission.py`, `tests/test_rpc_loopback.py`;
  - `docs/checkpoint-1/architecture-and-contracts.md`: extend "Week 3 policy details" with §3.6–3.9 and 3.12;
  - `docs/repository-map.md`.

**Named tests.**

- In `test_guards.py`:
  - `test_b3_usage_counts_queued_active_and_window_charges`
  - `test_b3_window_excludes_start_boundary_and_includes_t`
  - `test_b3_running_reservation_grows_with_overrun`
  - `test_b3_charge_replaces_reservation_with_actual_service`
  - `test_b3_equality_admits_and_excess_refuses`
  - `test_b3_release_on_expiry_or_guard_refusal_frees_allowance`
  - `test_b3_dispatch_recheck_refuses_when_budget_exceeded`
  - `test_b3_zero_allowance_refuses_every_new_key`
  - `test_b4_fit_walks_jobs_in_release_order_counting_candidate_once`
  - `test_b4_completion_equal_to_deadline_refuses`
  - `test_b4_committed_work_includes_queued_ahead_and_active_remaining`
  - `test_b4_dispatch_recheck_uses_active_only_and_sees_new_snapshot`
  - `test_b4_stale_and_missing_snapshot_refuse_stale_reason`
  - `test_b4_trace_reports_binding_release_slack_and_deficit`
  - `test_receiver_drops_old_seq_foreign_boot_oversize_and_non_loopback`
- In `test_helper_admission.py`:
  - `test_guard_receives_in_lock_time_and_dispatch_time`
  - `test_guard_refusal_at_dispatch_closes_without_dispatch_and_releases`
- In `test_foreground.py`:
  - `test_releases_follow_schedule_and_deadline`
  - `test_overflow_at_cap_is_a_miss_without_execution`
  - `test_completion_at_deadline_is_a_miss_and_one_ns_before_is_on_time`
  - `test_execution_failure_is_a_miss`
  - `test_snapshot_lists_unfinished_jobs_and_next_release`
  - `test_snapshot_published_on_change_and_heartbeat`
  - `test_script_and_pause_hooks_require_fault_injection_flag`
  - `test_stale_threshold_above_min_release_gap_refuses_to_start`
- In `test_fake_device.py`:
  - `test_concurrency_one_serializes_fifo`
  - `test_service_time_is_deterministic_per_digest`
- In `test_rpc_loopback.py`:
  - `test_fixed_allowance_refusal_maps_to_resource_exhausted_with_detail`
  - `test_foreground_guard_without_publisher_refuses_stale`

**Done when:**

- the unit suite passes;
- `python -m fleetmesh.acceptance workstation` exits 0;
- a helper started with `--guard common` (the default) passes every Week 2 scenario unchanged;
- refused and guard-refused work has zero `dispatch` events (tested);
- the foreground core reproduces the Week 1 miss rule exactly (tested).

### T3 · Workstation policy acceptance, calibration and evaluation harness

**Files.**

- New:
  - `src/policy_scenarios.py`: the catalog as data, the workstation fixture values (§7.2) and expectations;
  - `src/evaluation.py`: §5 subcommands and C3 diagnostics. `quality` and `split` ship as code with fixture tests only, and are not run (OD2);
  - `src/policy_runs.py` with the `workstation` subcommand. It reuses `acceptance.build_workspace` and `LocalHost`, starts the fake device, helper, foreground and requester per scenario, runs the checker, runs C1 and C2 on loopback, and writes the run directory. It checks `STALE4` against the schedule's minimum gap and records the idle-admission check (§3.8);
  - `tests/test_evaluation.py`;
  - `tests/test_policy_runs.py`;
  - `tests/fixtures/week3-annotations.json`: a synthetic person-annotation fixture;
  - `docs/policy-evaluation.md`: a new public guide covering commands, outputs and how to read the curve.
- Modified:
  - `src/trace_check.py`: `--foreground` input and the policy, guard, parallel and foreground invariants in §7.2;
  - `tests/test_trace_check.py`;
  - `docs/repository-map.md`.

**Named tests.**

- In `test_evaluation.py`:
  - `test_present_needs_matched_noncrowd_person_at_iou_threshold`
  - `test_absent_needs_zero_person_alarms_and_crowd_overlap_is_ignored`
  - `test_rates_use_all_offered_including_overflow_and_no_route`
  - `test_foreground_miss_rate_counts_late_overflow_failure_and_not_completed`
  - `test_pair_delta_pp_and_control_with_borrowing_is_rejected`
  - `test_pair_accepts_all_refused_treatment_as_borrowing_activity`
  - `test_pair_reports_tail_deltas_and_minimum_slack`
  - `test_pair_requires_matching_schedule_link_and_digests`
  - `test_sweep_keeps_every_point_and_selects_nothing`
  - `test_manifest_pairs_each_policy_arm_with_a_control_and_balances_order`
  - `test_split_is_deterministic_and_disjoint`
  - `test_quality_table_counts_detection_and_false_alarm_per_threshold`
- In `test_trace_check.py`:
  - `test_policy_invariants_accept_valid_and_flag_each_violation`
  - `test_foreground_invariants_one_release_and_terminal_per_job`
- In `test_policy_runs.py`:
  - `test_catalog_shapes_and_unique_ids`
  - `test_sweep_points_get_distinct_configs_and_controls`

**Done when:**

- `python -m fleetmesh.policy_runs workstation` exits 0 and writes `runs/week3-workstation-<rev>-<UTC>/`, with every L scenario passing its checker and C1 and C2 outputs present;
- the unit suite passes;
- the README labels the layer "workstation loopback, fake-service model, harness exercised, not a result";
- the README records C4 and the split as not run, pending OD2.

### T4 · Board-stage driver, draft held-out manifest and records

**Precondition:** T3 is done. T0 is already in place: the fixed Week 2 `acceptance.py` and the `main` docs are on the branch.

**Files.**

- `src/policy_runs.py` gains a `boards` subcommand (§7.3) and a `stand-in` kind that runs the same orchestration on loopback with a synthetic clock collector, labelled not board evidence.
- `configs/week3-board-plan.template.json`: arm and stage plan as data, all settings null.
- Additions to `tests/test_policy_runs.py`.
- Docs:
  - `docs/policy-evaluation.md`: the board section;
  - `docs/checkpoint-1/implementation-and-evaluation-plan.md`: the Week 3 status in the commissioning record (implemented, verified on workstation, not run on boards, pending decisions);
  - `docs/decisions-and-talking-points.md`: Week 3 talking points only (B4 conservatism under measured GPU concurrency; tails rather than misses). It does not re-record the owner constraints, which are already in `09bb400`;
  - `docs/repository-map.md`.
- Produce `runs/week3-heldout-manifest-draft/` with `evaluation manifest` on a draft design file. The dataset (no split before OD2) and every OD1–OD3 field stay as `pending` markers.

**Named tests.**

- `test_resume_skips_done_arms_and_repeats_failed_as_aN`
- `test_budget_gate_pauses_before_an_arm_that_does_not_fit`
- `test_clock_bound_failure_rejects_arm_and_keeps_raw_data`
- `test_preflight_flags_policy_guard_digest_and_revision_mismatch_with_exit_3`
- `test_stand_in_run_completes_on_loopback`

**Done when:**

- the stand-in run passes on the workstation;
- the unit suite passes;
- the docs describe exactly what was verified at which layer;
- the draft manifest exists with its pending markers listed.

## 7. Evidence plan

### 7.1 Layer U: unit tests

These are the named tests in §6, deterministic with injected clocks, fake transports, fake monitors and fake detectors. They cover every boundary in §3: the strict cutoff screen, B3 equality and the window start, the B4 deadline equality, staleness at exactly `STALE4`, and the tracker freshness boundary. They also cover the races: withdraw versus pop, commit versus cancel, and branch-end accounting. Output: `unit/unittest.txt` in the workstation run.

### 7.2 Layer L: workstation loopback with the fake-service model

Processes run separately on `127.0.0.1`: fake device (`K = 1`), helper (guard per policy), foreground (fake detector on the device), and requester (fake Pi lane). Each run directory carries:

- `README.md`, `commands.txt` and `revision.txt`;
- `digests.txt`: runtime and policy configs, schedules and workspace;
- `unit/`;
- `scenarios/<id>/{config.json,policy.json,pi.jsonl,jetson.jsonl,foreground.jsonl,check.json}`;
- `calibration/{b3-sweep,b4-guard-check}/`, labelled harness exercised;
- `summary.json`, which records C4 and the split as not run, pending OD2.

Failed attempts get new directories.

**Fixture values.** These are Planner-specified test-only values, following the precedent of the Week 2 `BASE_CONFIG`. They are not settings, not approved and never cited as results. The Implementer may adjust them for determinism and records any change in the catalog.

- **Runtime:** Week 2 `BASE_CONFIG` with deadline and freshness 400 ms, local estimate 110 ms and remote attempt estimate 150 ms.
- **Fake services:** Pi Tiny 100 ms, Pi Nano 50 ms, helper 25 ms and foreground 25 ms, the last two on the shared device with jitter 5.
- **Policy profile:** estimator window 8, minimum 3, quantile 900‰, stale 1000 ms; Nano estimate 60 ms; B3 window 1000 ms and estimate 30 ms; B4 estimate 30 ms, margin 5 ms, stale 40 ms, foreground estimate 30 ms; foreground deadline 100 ms, cap 2, publish interval 10 ms. The idle-admission check holds: 30 + 5 + 30 = 65 < 100.
- **Schedules:** requester 8 per second for 30 s; steady foreground schedules (no jitter) of 100 ms period (light) and 50 ms period (heavy). Both have a minimum release gap of at least 50 ms, which is at least `STALE4`.

Scenarios (the trace checker asserts every expectation listed):

| ID | Setup | Expectation |
| --- | --- | --- |
| P0 | B0 | Zero `rpc_start`; zero helper admissions; one terminal per offer |
| P1 | B1, helper `max_pending=0` with a burst | `WORKER_CAPACITY` refusals reach the Pi as `RESOURCE_EXHAUSTED`; zero lane enqueues; `REMOTE_FAILED` terminals; refused keys have zero dispatch |
| P2a | B2, fast helper | After `FEEDBACK_MIN_SAMPLES` OK replies, placements show `estimate_source=recent` and choose remote while `est_remote < est_local` |
| P2b | B2, helper fake service 300 ms | Feedback moves placements to local; no cutoff-screen exclusions appear under B2 |
| P3 | B3, `A3` below demand | `FIXED_ALLOWANCE` refusals, `guard` usage never above `A3` after a reserve, fallbacks to local Tiny, a placement record consistent with the screens |
| P4 | B4, heavy foreground | `FOREGROUND_RISK` refusals with binding release and deficit; fallbacks |
| P4s | B4, scripted monitor goes silent | `STALE_FOREGROUND_STATE` refusals while `sample_age_ns ≥ STALE4` |
| P4d | B4, scripted monitor: admit two keys while idle, then publish a tight job before the second dispatch | `recheck_refuse` and `queue` `guard_refuse` for the second key; zero dispatch for it |
| P5 | B5 with a refusing helper, then a deadline leaving `0 < slack ≤ handoff` | Fallback after refusal; initial local when remote is ineligible. `NO_FEASIBLE_ROUTE` is not reachable on loopback under B5 (§3.4) and is covered at layer U only. |
| VS | `seq-nano`, refusing helper | Nano fallback wins; `winner_model=nano` and the Nano manifest digest; reserve uses the Nano estimate |
| VP1 | `par-nano`, slow helper | Local Nano wins; `rpc_end` `requester_cancelled=true`; helper `waiter_end` `cancelled`; helper `work_end` charged |
| VP2 | `par-nano`, slow lane | Remote wins; queued local withdrawn, or running local `committed=false` |
| VP3 | `par-nano`, refusing helper | Local continues and wins after the remote refusal |
| C1 | B3 grid {0, 100, 200, 400 ms per 1000 ms} plus a no-allowance reference, each with its control, heavy foreground | `sweep.{json,csv,txt}` complete with the miss delta, tail deltas and minimum slack; every point paired (the `A3 = 0` point pairs through refused admissions); no selection; labelled harness exercised |
| C2 | B4 and B0, each with its control, heavy foreground; P4s and P4d evidence linked | Guard-check table with the miss delta in pp, tail deltas, minimum slack and refusal counts; labelled harness exercised |

Checker invariants added to `trace_check.py`, applied per `run_start.policy` and `run_start.guard`:

- B0 has no RPC.
- B1 has no lane enqueue.
- B2–B5 have at most one fallback, only after a remote failure, and no remote after a local initial attempt.
- B3 and B4 initial choices satisfy the recorded screens.
- B2 never records a screen exclusion.
- Guard reasons appear only under the matching guard.
- The requester policy and helper guard pairing is valid (B3 with `fixed-allowance`, B4 with `foreground`, otherwise `common`).
- Policy config digests are equal across files.
- `par-nano` has at most one commit, and every losing attempt is traced.
- Every foreground schedule index has exactly one `foreground_release` and at most one `foreground_terminal`.
- Week 2 invariants are unchanged.

### 7.3 Layer B: optional board stage

**Gate.** All of the following must hold:

1. The Week 2 board acceptance session has finished and passed.
2. At least 90 minutes of board time remain after it (the Orchestrator confirms the figure with the owner; it is passed as `--budget-min`).
3. OD1 is approved.
4. T4 is done and the stand-in passed.

If any condition fails, layer B is recorded as **not run** with the reason, and every board column in §9 stays not run.

**Script.**

```text
python -m fleetmesh.policy_runs boards --deployment runs/<private>.json --plan runs/<private>/week3-board-plan.json --budget-min N
python -m fleetmesh.policy_runs boards --resume runs/week3-board-<rev>-<UTC> --budget-min N
```

- **Run directory.** The run ID is `week3-board-<rev>-<UTC>`. The directory holds `state.json` (per-arm status), `<arm>/` subdirectories and `.done` markers. A failed or rejected arm keeps its raw data and repeats as `<arm>-aN`, at most once.
- **Wire run IDs.** Each arm gets a fresh helper wire run ID derived from the run name and the arm ID (`acceptance.wire_run_id`), registered in the closed-runs file.
- **Budget gate.** Before each arm, the driver checks that the remaining budget is at least the arm estimate plus 5 minutes. Otherwise it stops with `paused-budget` and is resumable.

**Preflight (exit 3 on any failure).** This is the Week 2 `evaluate_preflight` plus:

- the exact Week 3 revision on both boards;
- equal runtime and policy config digests on the Pi and Jetson;
- policy and guard pairing per arm;
- the Nano artifact digest on the Pi;
- the foreground and helper in the CUDA venv with CUDA first in session providers;
- power mode 25 W;
- Pi `get_throttled` reading `0x0`;
- a Jetson loopback UDP state-channel probe;
- the chrony reference check;
- per arm, `STALE4` at most the foreground schedule's minimum release gap, and the idle-admission check recorded (§3.8).

**Clock rules, the same as Week 1.**

- The Jetson is the Pi's sole local chrony reference (reference ID `7F7F0101`), NTP is never shaped, and there is no time smoothing.
- `clock_qualification collect` runs on both boards at 5 s intervals with before, during and after phases per arm.
- `clock_qualification bound` uses the frozen drift-based model, and the arm's bound must be at most 5 ms and at most 10 percent of the arm's smallest cross-host timing margin.
- No step, daemon restart, reboot or source switch may occur inside the measured window.
- The shared start anchor is taken from the Pi clock with a 60 s lead, as in the Week 1 paired runs.
- An arm failing any rule is **rejected**: retained, excluded and repeated once as `-aN` if the budget allows.

All timing and deadline decisions use host-local monotonic clocks. Wall-clock alignment supports only the shared start and the coverage check.

**Stages, in value order (the driver stops cleanly between arms on budget).**

| Stage | Arms | Estimate |
| --- | --- | --- |
| B-0 | Preflight, then Week 2 board scenario `B01` (success per mode) at the Week 3 revision as a regression check | about 15 min |
| B-2 | Guard check: B4 with its control, B0 with its control, one B4 stale arm (`pause_publish`) | 5 arms, about 13 min |
| B-3 | B3 sweep: OD1 grid (5 points including the no-allowance reference), each with its control, 1 repeat | 10 arms, about 25 min |
| B-1 | Policy and variant smoke: B1, B2, B3, B5, `seq-nano`, `par-nano` with the foreground running and no controls (B0 and B4 already ran in B-2) | 6 arms, about 15 min |
| B-4 | Only if budget remains: a second repeat of B-2 and B-3 in reversed order | as budget allows |

Arm estimates use about 2.5 min per 30 s arm, based on the Week 1 paired arms in `week1-paired-c0c22b3-20261127T003015Z` (about 2.8 min per arm including the 60 s lead, run, drain and after-phase clock collection). B-0 to B-1 come to about 68 min plus contingency, within 90.

Each accepted arm gets per-arm `trace_check` and `evaluation summarize`, `pair` and `foreground` outputs, and the stage README is written as the stage runs. Q2 (QA) verifies a run only if it ran.

## 8. Failure modes and tests

| Failure mode | Effect if missed | Guard in design | Test or check |
| --- | --- | --- | --- |
| Tracker fed by refusals or failures | Remote estimate too low; B2 keeps choosing a refusing helper | OK-only feed | `test_rpc_end_feeds_tracker_only_on_ok`, P2b |
| Stale feedback treated as fresh | Optimistic screens | Strict freshness; `stale` and `missing` fall back to `REMOTE_ATTEMPT_ESTIMATE` | `test_tracker_freshness_boundary_is_strict`, `test_remote_estimate_uses_conservative_value_when_stale_or_missing` |
| B3 and B4 requester drift | Comparison confounded | One class; parity test; checker rule check | `test_b3_and_b4_decisions_are_identical_over_a_view_grid` |
| Screen off by one at C | Late commits or wasted attempts | Strict `<` | `test_b3_b4_local_screen_is_strict_at_cutoff` |
| B3 reservation leak (expiry, guard refusal) | Allowance shrinks, all borrowing stops | `release` on every non-dispatch exit | `test_b3_release_on_expiry_or_guard_refusal_frees_allowance` |
| B3 overrun under-counted | Borrowing exceeds allowance | Running reservation `max(E3, elapsed)` | `test_b3_running_reservation_grows_with_overrun` |
| B3 window boundary wrong | Double or missed charges | `(t − W3, t]` | `test_b3_window_excludes_start_boundary_and_includes_t` |
| B4 stale or missing state admitted | Unprotected foreground | Refuse `STALE_FOREGROUND_STATE`; loader enforces `stale > publish interval` | `test_b4_stale_and_missing_snapshot_refuse_stale_reason`, P4s |
| `STALE4` above the schedule's minimum release gap | A release goes unobserved and B4 admits into an unseen job | Checked at foreground start and per arm by the drivers | `test_stale_threshold_above_min_release_gap_refuses_to_start` |
| B4 estimates too large for the deadline | B4 refuses all borrowed work | Idle-admission check recorded per arm; fit replay before OD1 | Driver README flag; OD1 e replay |
| Foreground process crash | State goes stale | B4 refuses, Pi falls back; foreground run disrupted and excluded | P4s; `pair` rejects a disrupted foreground |
| State datagram loss, reorder or spoof | Wrong snapshot | `seq`, `boot_id`, loopback-only, size cap, latest wins | `test_receiver_drops_old_seq_foreign_boot_oversize_and_non_loopback` |
| B4 dispatch recheck skipped | Queued work runs into a new foreground release | `recheck` before `RUNNING` | `test_b4_dispatch_recheck_uses_active_only_and_sees_new_snapshot`, P4d |
| Guard-refused work dispatched | S3 violated | Coordinator closes before dispatch | `test_guard_refusal_at_dispatch_closes_without_dispatch_and_releases`; checker zero-dispatch rule |
| Parallel double commit or second terminal | S6 or S7 violated | Single `Observation.commit`; branch counter under lock | `test_parallel_*`, VP1–VP3 |
| Withdraw versus pop race | Slot leak or lost item | Both under lane lock | `test_withdraw_races_pop_without_slot_leak` |
| Cancel misread as retryable | Extra RPC | Retry only on `UNAVAILABLE`; cancel is `CANCELLED` | `test_parallel_local_wins_and_cancels_rpc_without_retry` |
| Losing work untraced at `run_end` | Undercounted cost | Drain waits for an idle lane | `test_drain_waits_for_losing_local_work` |
| Policy and guard mismatch across nodes | Invalid arm | Preflight and checker pairing rule | `test_preflight_flags_policy_guard_digest_and_revision_mismatch_with_exit_3` |
| Control arm with borrowed activity | Biased delta | `pair` rejects | `test_pair_delta_pp_and_control_with_borrowing_is_rejected` |
| `A3 = 0` treatment rejected for lack of borrowing | Curve endpoint lost | Activity means any helper admission event | `test_pair_accepts_all_refused_treatment_as_borrowing_activity` |
| Denominator shrinks (overflow, no route dropped) | Inflated useful rate | All offered | `test_rates_use_all_offered_including_overflow_and_no_route` |
| Clock disqualification | Coverage claim invalid | Arm rejected and repeated | `test_clock_bound_failure_rejects_arm_and_keeps_raw_data` |
| Board time runs out | Partial stage | Budget gate; resumable | `test_budget_gate_pauses_before_an_arm_that_does_not_fit`, `test_resume_skips_done_arms_and_repeats_failed_as_aN` |
| Week 2 regression | Week 2 evidence invalid | Week 2 tests and acceptance at every task | T1–T4 done conditions; B-0 `B01` |

## 9. Exit criteria

Every item ends in one of three states: **met on workstation** (layer U plus L evidence at the exact revision), **met on boards** (an accepted layer B arm), or **not run**. X10 and X11 have no "met on workstation" state. On the workstation they can only reach **harness exercised**, because their fake-model outputs are never results. All items are *not run* at plan time. The final report copies this table with the run IDs filled in. "Workstation" never implies hardware behavior.

| ID | Item (spec, milestone) | Workstation evidence | Board evidence |
| --- | --- | --- | --- |
| X1 | B0–B5 implemented with the specified routing and fallback semantics (S9, M3 "Implement B0–B5") | T1 tests; P0–P5; checker | B-1 plus the B-2 B0 and B4 arms |
| X2 | Estimator with calibrated profiles, lane state, reply timings and conservative stale handling (S3) | T1 tests; P2a, P2b | C3 diagnostics from B-1 to B-3 |
| X3 | B3 rolling allowance: reserve, overrun, charge, window, release, dispatch recheck, `FIXED_ALLOWANCE` (S4) | T2 tests; P3 | B-3 |
| X4 | B4 insufficient-slack and stale refusals and dispatch recheck (S4) | T2 tests; P4, P4s, P4d | B-2 (slack, stale); dispatch recheck on boards only if observed, otherwise W only |
| X5 | B3 and B4 requester parity | Parity test; checker | Same rule in board `run_start` |
| X6 | Helper admission applies to all remote work including B1; refused work never dispatches (S3) | P1; checker | B-1 B1 arm (refusals only if load provokes them) |
| X7 | Foreground stream with matched releases and baseline traces (S4, Week 3 exit) | T2 tests; C1 and C2 pairs | B-2, B-3 pairs |
| X8 | Sequential Nano fallback variant (M3 "exercise the separate fallback variants") | VS | B-1 `seq-nano` |
| X9 | Parallel variant: local winner, remote winner, remote refusal, losing work (S8) | VP1–VP3 | B-1 `par-nano` (the outcomes that occur) |
| X10 | B3 sweep as a tradeoff curve with paired controls, no budget, nothing frozen (S9, M3 "tune fixed reserve" under the owner constraint) | **Harness exercised only** (C1, fake model) | B-3: the only source of a citable curve |
| X11 | Foreground guard check (M3) | **Harness exercised only** (C2, fake model) | B-2 |
| X12 | Metrics recomputed from traces: timely useful over all offered, the foreground miss delta in pp, tail deltas and minimum slack (S10) | T3 tests; L summaries (timely valid only, since the fake detector is not scorable) | B arms; timely useful only under OD2-approved scoring |
| X13 | Quality rule table on the calibration split (Week 3 row "tune ... quality rule") | Code and fixture tests only; **C4 not run, pending OD2** | Not planned |
| X14 | Held-out run manifest (Week 3 exit) | Draft manifest with pending markers | Not applicable |
| X15 | Week 2 regression at the Week 3 revision | `acceptance workstation` passes | B-0 `B01` |
| X16 | Approved and frozen settings for held-out comparisons (M3 "obtain approval") | **Not met by instruction**: pending OD4 | Not met |
| X17 | Docs: contract subsection, `policy-evaluation.md`, repository map, commissioning record, decisions | T1–T4 | Board results added if B ran |
| X18 | Independent review and QA | R0 (plan), R1, R2, Q1 | Q2 if B ran |

## 10. Honest limits and claim ledger

Limits to state wherever results appear:

- **Fake model.** The workstation model serializes foreground and borrowed work on a fake device. The measured Jetson GPU ran them concurrently with no misses at the Week 1 loads. Workstation C1 and C2 outputs show only that the harness and guard mechanics were exercised. They are never cited as a tradeoff or as a guard result.
- **Fake detections.** Workstation detections are fake. Loopback runs report timely *valid* rates. Timely *useful* rates exist only for runs on the real detector under OD2-approved scoring. Until then they are labelled draft.
- **B4 conservatism.** B4 implements the approved serial timeline. On hardware, measured concurrency makes it conservative. Relaxing it would be a contract change needing owner approval. Week 3 does not do it.
- **No probing.** Primary policies never poll the helper. A B2 or B5 requester learns only from its own OK replies. If the calibrated conservative remote estimate exceeds the local estimate, B2 never tries remote and never gains feedback. This property of the approved design must be reported.
- **Small board stage.** Any board stage is small: one repeat per cell, calibration settings under OD1, not held-out, not frozen. The B3 board curve's miss delta may be zero at every point, even under the 50 ms regime (§2). The tail deltas and slack then carry the tradeoff. That would be a finding, not a failure.
- **Not exercised.** Neither the constrained link, Wi-Fi, MAXN_SUPER nor TensorRT appears in Week 3. Resource samples are best-effort.
- **Freeze.** Settings for held-out comparisons are not approved or frozen (owner instruction). Week 3 therefore cannot close the milestone's approval item.

Claims the report may make, filled from §9:

- "B0–B5, the estimator, the B3 and B4 guards, the foreground stream and both fallback variants are implemented at `<rev>` on `feat/week-three-policies`."
- "Verified on the workstation (unit tests; loopback with a fake-service model, run `<id>`): `<X items>`."
- "Run on the boards in `<id>` under calibration-only settings approved as OD1 on `<date>`, one repeat: `<X items>`." Otherwise: "Not run on the boards: `<X items>`."
- "On the boards, the B3 allowance tradeoff (no miss budget, nothing frozen, one repeat) is `<table>` from `<board run id>`." This claim exists only for layer B. For the workstation the only allowed wording is "the sweep and guard-check harness was exercised on a fake-service model in `<id>`".

Claims the report must not make:

- any held-out result;
- any workstation curve presented as a tradeoff or as guard evidence;
- any frozen or selected B3 setting;
- any timely-useful number without OD2;
- any generalization from the fake model or from a single repeat;
- any statement that an item ran on the boards when §9 says not run.

## 11. Owner decisions and the undocumented-decision register

None of these is adopted by this plan. Each is asked one at a time when the owner returns, in the order below. Work that depends on an open decision stays gated and is recorded as not run.

**OD1 · Board-stage parameter package** (only if the board stage can run). The settings are for calibration only and are not frozen. Recommendation, with the derivation from §2:

- **(a) Deadline and freshness: 250 ms.** This makes the screens and fallbacks bind. The sum is local Tiny p99 120.6, plus handoff 25 (provisional), plus validation, plus remote p99 63.4 at 8 per second, plus about 40 ms margin. Alternative: reuse the 1500 ms test profile, which gives correctness only and no policy differentiation.
- **(b) Offered rate: 8 per second** (the approved primary borrowed rate). 16 per second is stress, run only if the budget allows.
- **(c) Foreground regime.** Recommendation:
  - B-2 uses the approved Week 1 regime: 100 ms period, 40 ms jitter (variable), 100 ms deadline, cap 2.
  - B-3 uses the 50 ms-period regime approved for the heavier pair.
  - The miss delta may be zero throughout (§2 slot), so tail deltas and minimum slack carry the comparison.

  Two **unadopted options** for the owner, both of which change the foreground task, so Week 1 comparability is lost for those arms:
  - **(c-ii) Tighter foreground deadline** near the shared-arm foreground p99 of the heavier pair (about 52 ms in its first pair; the exact value is taken from the finished run). Misses become possible, and the B3 curve can show a miss tradeoff.
  - **(c-iii) 16 borrowed requests per second**, the approved stress rate at the knee, combined with the 50 ms regime. At the 100 ms regime it already gave 0 misses, and helper refusals start to dominate.
- **(d) B3: window 1000 ms, allowance grid {0, 100, 200, 400} ms plus the no-allowance reference.** It brackets the measured demand of about 376 ms of borrowed service per second (8 per second × 47 ms worker p50).
- **(e) B4.** The §3.8 timeline adds each job's remaining **service** time (dispatch to physical completion), not its response time. Revision 1 wrongly used the 51 ms foreground p95 response, which already includes queueing. With a 50 ms period that would make B4 refuse almost everything. Corrected derivation:
  - **Foreground estimate:** the foreground service-time p99 from the retained helper-only paired arms. The Planner computes it before asking. The CUDA host-local service of 24.8 / 27.5 / 30.4 ms (p50 / p95 / p99) is the reference, so roughly 25 to 31 ms is expected.
  - **Borrowed estimate:** the helper worker-time p99 at 8 per second from `week1-load-pilot-20261126T214615Z`. The Planner computes it before asking. The p50 is 47 ms.
  - **Margin:** 5 ms.
  - **Stale threshold and publish interval:** at most the arm schedule's minimum release gap, with a 10 ms publish interval. For the 100 ms regime with 40 ms jitter the gap is at least 60 ms, so 50 ms. For the 50 ms regime the value follows from its schedule.
  - **Feasibility check before asking.** The values must satisfy `E4 + M4 + FG_E < 100 ms` for an idle foreground. The Planner also replays the §3.8 fit over the retained helper-only foreground traces with the proposed values, and reports the predicted admission fraction per regime. The owner can then see whether the serial timeline would refuse most work in the 50 ms regime.
- **(f) Estimator:** window 16, minimum 4, quantile 900‰, stale 2000 ms. The conservative remote estimate comes from the approved test profile's `remote_attempt_estimate`.
- **(g) Nano estimate:** 54.7 ms (Nano p99).
- **(h) Runtime limits:** the approved Week 2 test-profile limits.
- **(i) Run shape:** one repeat, the stage order in §7.3, 30 s requester arms with 300-job foreground schedules.

Main tradeoff: tighter settings show policy differences, but every value is provisional and specific to the board stage.

**OD2 · Quality rule and calibration/held-out split.** Recommendation:

- IoU of at least 0.5 against non-crowd person annotations, with detections on crowd regions ignored;
- the score threshold proposed from the C4 table, which runs only after the split is approved, so it is not chosen now;
- images whose only person annotations are crowd excluded by the selection rule;
- calibration 200 and held-out 300 images with distinct seeds, smoke IDs excluded, and the Week 1 profiling images allowed only in calibration.

Alternative: the detector's pinned output threshold as the score threshold, with no extra calibration. This decision is needed before:

- any split is generated;
- C4 runs;
- any "timely useful" number is reported;
- the held-out manifest leaves draft.

The split comes first so that threshold-tuning images can never land in the held-out set.

**OD3 · Held-out analysis rules.** Recommendation:

- report per-repeat paired deltas (pp) with their mean and min–max over at least 3 repeats, and make no significance claims at 3 repeats;
- disrupted arms (clock rule failure, `run_end` disrupted, drain failure, power-mode change, a control with borrowed activity) are retained, excluded and repeated once as `-aN`, following the Week 1 practice, with exclusions reported.

Alternative: a paired bootstrap interval over the repeats.

**OD4 · Freeze and approval of held-out settings.** This is deferred by owner instruction. It is not asked in this window and stays open (X16).

**OD5 · Remote eligibility while the channel is in `TRANSIENT_FAILURE`** (for later; ask before the Week 4 E4 fault runs and the demo). This sets B2–B5 behavior during a helper outage.

- **Shipped default: Week 2 behavior, no code change.** The channel stays remote-eligible. Each attempt fails fast with `UNAVAILABLE`. One `wait_for_ready` retry may then wait up to `W`, and the reserved local fallback follows. This keeps the fallback path exercised, but each outage observation holds an in-flight slot until about `W`.
- **Alternative:** treat `TRANSIENT_FAILURE` as remote-ineligible at the initial decision, so B2–B5 go local at once during an outage. This gives faster outage handling but adds a new requester rule, and B1 must still attempt.

Recommendation: keep the default for Week 3, then decide with the E4 design.

**Undocumented-decision register.** Questions found in the sources where the plan deliberately decides nothing:

- the foreground regime for calibration and held-out runs (OD1 c);
- the useful-result thresholds (OD2; also archive open question 6);
- the split sizes and seeds (OD2);
- the uncertainty method (OD3; archive open question 9);
- the predeclared disrupted-run rule for held-out runs (OD3);
- every numeric setting in OD1;
- outage eligibility under `TRANSIENT_FAILURE` (OD5). The Week 2 behavior ships unchanged.

Filling the heavier-pair slot in §2 is an execution step, not a new decision.

## 12. Planner-specified details for the Reviewer

These are routine details inside the approved design, under the Planner's remit for trace fields, units and error mappings, or direct readings of contract text. **Each item is flagged for the Reviewer to confirm or reclassify.** Any item reclassified as an owner decision moves to §11. Its dependent code path then ships disabled, or with the Week 2 behavior, until the owner answers.

1. **Estimator statistic form.** A windowed nearest-rank quantile of OK reply timings with `M`, `K`, `q` and `H`. Values are workstation fixtures and OD1 f for the boards. The family includes the median and the maximum.
2. **OK-only tracker feed** (§3.3).
3. **Retry gate unchanged** on `REMOTE_ATTEMPT_ESTIMATE`, the reviewed Week 2 form.
4. **Names** of the terminal reasons `NO_FEASIBLE_ROUTE` and `ALL_ROUTES_FAILED`, and of the exclusion reasons.
5. **B3 equality admits** (`usage ≤ A3`), read from "would leave the budget exceeded".
6. **B4 remaining work.** Active borrowed remaining is `max(E4 − elapsed, 0)`, with an overrun covered only by `M4`. Foreground `remaining_ns` is not aged by sample age.
7. **The B4 dispatch-time committed set** contains active work only, because the candidate is the FIFO head.
8. **State channel:** UDP loopback, `seq`, `boot_id`, latest wins, publish on change plus heartbeat. `STALE4` is at most the schedule's minimum release gap.
9. **Variant rules.** The `par-nano` remote branch follows B1 rules, including one `UNAVAILABLE` retry with reserve 0. `seq-nano` is the Week 2 `remote-fallback` with a Nano lane, and Nano is never chosen initially.
10. **Separate policy config file** with its own digest; the Week 2 runtime profile is untouched.
11. **Guard hook signature extension** (`t`, `on_dispatch`, `detail`) with no wire change.
12. **Fake-device contention model** and the workstation fixture values (test-only).
13. **Pairing design**: one control per policy arm with alternating order, read from E2 and the Week 1 method. Treatment borrowing activity means any helper admission event.

The revision-1 item on remote availability under `TRANSIENT_FAILURE` is now OD5.

## 13. Review, QA and execution sequence

| Step | Who | Input | Output |
| --- | --- | --- | --- |
| R0 | Reviewer (Opus) | This plan and the sources | Verdict; findings; §12 classifications |
| T0 | Orchestrator | `eddd62e`, `a036bda` | Two `--no-ff` merges before T1; tests and `acceptance workstation` pass at the merged head; questions queued |
| T1, then T2 | Implementer (Sonnet), same instance across both if context allows | §3, §6 | Commits, test output, `acceptance workstation` run IDs |
| R1 | Reviewer (same instance as R0) | T1 and T2 diff range | Must-fix list; one fix round by the Implementer |
| T3, then T4 | Implementer | §4–7 | Commits, `week3-workstation-*` run, stand-in run, docs, draft manifest |
| R2 | Reviewer | T3 and T4 diff range plus the workstation run | Must-fix list; one fix round |
| Q1 | QA (Sonnet) | Exact head revision, run IDs | Independent rerun of the unit tests, `acceptance workstation` and `policy_runs workstation`; own checks against §9 |
| B (optional) | Implementer drives; Orchestrator gates | §7.3 gate met | `week3-board-*` run, then Q2 |

The tasks are strictly sequential: T1, T2, T3, T4. T1 owns the shared schema (`telemetry.py`, `policy_config.py`).

Risks:

- T0 merge conflicts. Both merges happen before any Week 3 edit, so only Week 2 and `main` content can conflict.
- Windows loopback timing jitter can make the P4d and VP scenarios flaky. Mitigation: margins of hundreds of ms; scripted monitor; layer U carries the exact boundaries.
- The board miss curve may be flat. Mitigation: tail deltas and slack; the OD1 c options.
- The board stage may never meet its gate in this window. It is optional, and §9 says so.
