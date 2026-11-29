# Held-out policy comparison (E3) and policy-level fault runs (E4): frozen design

**Status: frozen and pre-declared on 2026-11-29 under owner decision OD4, before any held-out data exists (rev 3, E4 expectation fixes before any held-out data; see the revision history in section 14). Nothing in this document is a held-out result.** Issues: #3 (E3) and #4 (E4). The private design folder `runs/week3-heldout-design-20261129T115318Z/` (ignored by Git, no board address, user, key or password) holds the machine-readable design, the derivation script and its output, and the digests listed in section 14. The implementer work needed before the boards run is in [the implementer task list](week3-heldout-implementer-tasks.md).

## 1. Labels and scope

Every value carries one label:

- **OWNER**: an owner decision, quoted in section 2.
- **MEASURED-before-freeze**: computed from retained calibration evidence (Week 1 and Week 3 calibration runs) before any held-out data exists, with its run ID. These are inputs, not results.
- **PRE-DECLARED**: a design rule fixed here before the run (order, naming, analysis, E4 parameters).
- **OPEN**: a value the owner decisions do not give and the evidence cannot derive. A recommendation is applied so the design is complete; each is listed in section 12 with its alternative and must be confirmed at gate G0 (task list) before any held-out arm. A changed answer produces a new design folder; this one is never overwritten.

**Post hoc rule.** Every change made after the first held-out arm has run is labelled post hoc wherever it appears. The rev 2 and rev 3 changes were made before any held-out image existed on disk (rev 3 also before any E4 board run) and are not post hoc.

In scope: E3, the six primary policies B0 to B5 with B3 at three allowances and a labelled B4 sensitivity arm, each paired with its own helper-only control, under two foreground conditions with three blocks each; E4, policy-level fault and stress arms and the sequential-versus-parallel Nano fallback comparison, kept separate from E3. Out of scope: anything in section 13.

## 2. Owner decisions (verbatim)

Approved 2026-11-29, as relayed by the Orchestrator:

> OD4 approved: the calibration package becomes the FROZEN, pre-declared settings for held-out runs: deadline and freshness 250 ms, offered 8/s (bursts of two 10 ms apart every 250 ms), 30 s requester arms, score threshold 0.35, IoU 0.5 against non-crowd person annotations, split seeds 20261129 (calibration) and 20261130 (held-out, 300 images, never used for tuning), estimator window 16 / min 4 / quantile 900 permille / stale 2000 ms, Nano estimate 55 ms, remote attempt estimate 100 ms, the approved Week 2 test-profile runtime limits, B3 window 1000 ms, B4 margin 5 ms, E3 57 ms.

> Two foreground CONDITIONS: MAIN (100 ms period, 40 ms jitter, 100 ms deadline, cap 2, seed 7101-style seeded draw) and HEAVY (50 ms period STEADY, 100 ms deadline, cap 2). B4 stale and publish for HEAVY must be derived (the 50 ms steady regime has a 50 ms minimum release gap; stale 50, publish 10 fit) with the per-regime foreground service-time estimate from the retained traces, and the idle-admission note and a replay prediction of admission recorded BEFORE any held-out data exists.

> B3 is run at ALL THREE allowances 100, 200 and 400 ms as a full tradeoff sweep inside every block; no single operating point is selected or frozen as a "winner" (the owner wants the behaviour under each condition analysed and discussed in the report).

> B4: derived primary (whole-job foreground service p99 estimate, the conservative one) plus the ONNX-only sensitivity variant as a separately labelled extra arm in every block. Report both.

> Every policy arm is paired with its OWN helper-only control (alternating control-first/second by repeat, order shuffled by seed). Arms per block per condition: B0, B1, B2, B3-A100, B3-A200, B3-A400, B4, B4-onnx, B5 = 9 policy arms + 9 controls = 18 arms at 2.8 min = about 50 min. 3 blocks per condition. Analysis (OD3): per-repeat paired deltas in pp with mean and min-max over the 3 repeats, no significance claims, disrupted arms (clock rule failure, run_end disrupted, drain failure, power-mode change, control with borrowed activity) excluded and repeated ONCE as -aN with exclusions reported. Report 'timely useful' with the frozen scoring over all offered, the foreground miss delta in pp, foreground p95/p99 deltas and minimum slack, fallback and refusal rates, losing work, and the requester useful rate against incremental foreground misses (the checkpoint's key plot), and when simpler admission matches foreground-informed protection.

> E4 (policy-level fault and stress, issue #4): overload, unavailability, disconnect, timeout (blackhole), cancellation and expiry at policy level with per-attempt traces; compare sequential Nano fallback with parallel local+remote execution SEPARATELY from E3. The owner APPROVED a PROSPECTIVE par-nano checker expectation: for parallel variants an `unobserved_send` is allowed ONLY when the helper reply belongs to a remote attempt the requester withdrew after the local result won (up to the number of such withdrawn attempts); any unobserved send NOT explained by a withdrawal is still a violation. Define it precisely (the rule, the evidence fields, the unit tests, how seq arms remain at 0) and require it to be committed and pushed BEFORE the E4 par-nano arm is run, with the four earlier failed attempts (b1-par-nano, -a1, -a2, -a3) staying excluded as recorded and the new arm separately labelled. Use only faults the existing proxy/fault tools and board driver can already produce (list which); anything needing new tooling goes in the task list with a size estimate.

Priority and stop rule (clock-based cut-off, incomplete blocks excluded): withdrawn by the owner, see the update below. No deadline and no wall-clock cut-off are part of this design.

Owner update of 2026-11-29, relayed by the Orchestrator, which **supersedes the last decision above** (no stop rule and no cut-off are part of this design):

> There is NO deadline and no wall-clock cut-off. Remove the clock-based stop rule and the 'incomplete blocks excluded because of time' language from the freeze doc and task list. Run the FULL design to completion even if it takes well beyond 8 hours: all 3 blocks for both MAIN and HEAVY, then E4. Keep the interleaved run order (block 1 main, block 1 heavy, block 2 main, block 2 heavy, E4, block 3 main, block 3 heavy) only because it keeps partial results balanced if a run is interrupted; quality takes priority over speed, so also allow repeating disrupted arms (once, per OD3) without any time-based skipping. Give total estimated board time without a cap. Everything else is unchanged.

Earlier approvals this design builds on: OD1, OD2, OD3 and OD5 (2026-11-29, `docs/decisions-and-talking-points.md`), the CUDA pins, 1e-3 cross-provider tolerance, TF32 on and 25 W power mode (2026-11-27), and the drift-based clock model and its acceptance criteria (2026-11-27).

## 3. Frozen settings

"E3 57 ms" in OD4 is the B3 borrowed-service estimate `b3.service_estimate_ms`, not experiment E3.

| Setting | Value | Source and derivation | Label |
| --- | --- | --- | --- |
| Requester deadline and freshness | 250 ms | Runtime profile, byte copy of the calibration profile (sha256 `cd10adb8...`) | OWNER |
| Offered load | 8 per second as bursts of two 10 ms apart every 250 ms, 240 offers per arm | OD4; offsets 0, 10, 250, 260, ... ms | OWNER |
| Arm shape | 30 s window, 60 s start lead, 10 s after-phase clock collection, 6 min hard timeout | Calibration plan `week3-board-plan-20261129T023637Z` | OWNER (30 s), calibration package |
| Runtime limits | Week 2 test profile: in-flight cap 4, 1 local worker, 4 local threads, local max pending 11, local estimate 121 ms, validation 1 ms, handoff 25 ms, remote attempt estimate 100 ms, connect timeout 5000 ms, reconnect backoff 20 ms; helper 1 worker, 6 threads, max pending 25, ingress 52 (+2), waiter limit 2, dedup 1024 keys, cache 27 entries / 81432 bytes, 100 detections, 10000 ms RPC cap; 2 MiB JPEG and 4194304 pixel limits | Same runtime profile; its internal label stays `test-provisional` so the bytes stay identical (OQ11) | OWNER |
| Scoring | Score threshold 0.35; IoU at least 0.5 with a non-crowd person annotation for a present image; an absent image is useful when no person detection at or above 0.35 remains after ignoring detections whose area share inside a crowd region is at least 0.5; every offered observation in the denominator; person class 0 | `scoring.json` (status approved, sha256 `18ee5ecc...`), rule in `evaluation.score_image`; threshold from the C4 table on the calibration split (`week3-calibration-split-20261129T0300Z/c4/quality.txt`: detection 0.924, false alarm 0.021), annotation sha256 `e8c7f790...` | OWNER |
| Split | Calibration seed 20261129 (200 images), held-out seed 20261130 (300 images, sha256 `ed731aa1...`), smoke IDs excluded, Week 1 profiling images calibration-only, no crowd-only images | `week3-calibration-split-20261129T0300Z/split.json` (status approved) | OWNER |
| Estimator | Window 16, minimum 4 samples, quantile 900 permille, stale after 2000 ms | Policy file | OWNER |
| Nano estimate | 55 ms | Pi Nano p99 54.7 ms rounded up (`week1-cpu-warm-c0c22b3-20261126T205636Z`) | OWNER |
| B3 | Window 1000 ms, service estimate 57 ms, allowances 100, 200 and 400 ms as three arms, none selected, no miss budget | Policy file plus per-arm `b3.allowance_ms` | OWNER |
| B4 borrowed estimate E4 | 57 ms | Helper worker p99 56.03 ms at 8/s, rounded up (`week1-load-pilot-20261126T214615Z`), calibration package | MEASURED-before-freeze (calibration) |
| B4 margin M4 | 5 ms | OD1, OD4 | OWNER |
| B4 stale STALE4 and publish interval | 50 ms and 10 ms in both conditions | At most the minimum release gap (MAIN 60 ms for any seed, HEAVY 50 ms) and above the publish interval; section 4 | MEASURED-before-freeze |
| B4 foreground estimate FG_E (primary) | MAIN 54 ms, HEAVY 47 ms | MAIN: frozen calibration value (pooled whole-job p99 53.35 ms). HEAVY: 50 ms steady whole-job p99 46.22 ms rounded up. Section 4 | OWNER (MAIN), MEASURED-before-freeze (HEAVY) |
| B4-onnx sensitivity FG_E | MAIN 30 ms, HEAVY 29 ms | MAIN: frozen calibration value (pooled ONNX-only p99 29.06 ms). HEAVY: 50 ms steady ONNX-only p99 28.73 ms rounded up | OWNER (MAIN), MEASURED-before-freeze (HEAVY) |
| Foreground | Deadline 100 ms, in-flight cap 2, state port 50071, one worker, CUDA provider first | Calibration policy file and deployment | OWNER |
| MAIN schedule | Variable, 100 ms period, 40 ms jitter, seed 20261130, 303 releases in 30 s, gaps 60 to 140 ms | Seed OQ2 | OWNER (regime), OPEN (seed) |
| HEAVY schedule | Steady, 50 ms period, 600 releases in 30 s | | OWNER |
| Foreground inputs | The calibration three-image set (observation IDs 1 to 3), never held-out images | OQ4 | OPEN |
| Clock rules | 5 s collectors before, during and after each arm; drift-based bound at most 5 ms and at most 10 percent of the 100 ms timing margin; no step, restart, reboot or source switch; reference `7F7F0101`; Pi minus Jetson wall offset under 1 s at preflight | Week 1 rules, calibration plan, preflight check `70dcccd` | OWNER |
| Hardware and models | Jetson 25 W, onnxruntime-gpu 1.32.0, CUDA first, TF32 on; Tiny model manifest sha256 `52f6f0c5...`; the Nano artifact on the Pi as deployed for calibration; direct wired link, no shaping | Week 1 approvals, calibration `run_start` records | OWNER |
| Fault injection | Inert in every E3 arm: no `--allow-fault-injection`, fault plan or proxy; helper and requester `run_start` `fault_plan_sha256` null, foreground `run_start` `limits.fault_injection_allowed` 0, requester target the helper address | Week 2 rule: hooks never for E1 to E3 | OWNER |

## 4. Conditions and the B4 values per condition

Inputs measured before the freeze (`derivation.md` in the design folder; script `derive.py`, output `derive-out.json`):

- **Foreground service time** from the 18 Week 1 retained helper-only arms (`week1-paired-c0c22b3-20261126T235708Z`, `-20261127T003015Z`, `-20261127T014355Z`), the same source and nearest-rank rule as the calibration derivation (which this script reproduces exactly). 50 ms steady: whole-job p50 / p95 / p99 34.04 / 43.70 / 46.22 ms, ONNX-only p99 28.73 ms. 100 ms variable: whole-job p99 55.42 ms pooled (55.90 ms as the maximum of the per-run p99), ONNX-only p99 29.10 ms.
- **Cross-check on the current foreground process** (Week 3 calibration helper-only controls, revision `885595b`): MAIN regime whole-job p99 49.17 ms, ONNX p99 29.08 ms (5 controls); HEAVY regime 45.42 ms and 28.91 ms (10 controls). The frozen estimates cover both.

| Condition | Arm | FG_E | Idle check E4 + M4 + FG_E against 100 ms | Predicted admission (replay, Week 1 traces) | Replay on Week 3 controls | Measured in calibration |
| --- | --- | --- | --- | --- | --- | --- |
| MAIN | B4 | 54 ms | 116 ms: **does not hold** (B4 refuses even with an idle foreground for part of the timeline; conservative by design) | 38.4 % | 39.2 % | 27.6 % of requests (45 of 163, both repeats) |
| MAIN | B4-onnx | 30 ms | 92 ms: holds | 86.8 % | 87.4 % | 53.0 % (114 of 215) |
| HEAVY | B4 | 47 ms | 109 ms: **does not hold** | 11.2 % | 12.0 % | not measured |
| HEAVY | B4-onnx | 29 ms | 91 ms: holds | 92.1 % | 92.3 % | not measured |

- The replay is the calibration method: the real `ForegroundGuard`, a 1 ms grid of admission instants, snapshots every 10 ms and at every release, start and completion, STALE4 50 ms and an empty helper queue, so it is an upper bound. It reproduces the calibration replay exactly (MAIN 67826 of 176754).
- In MAIN the boards admitted 0.72 times (B4) and 0.61 times (B4-onnx) the replay fraction, because requests arrive in bursts and the second request finds the first already committed. HEAVY B4 is therefore expected to admit fewer than about 11 percent of requests. These predictions are recorded before held-out data, are compared with the held-out measurement in the report, and tune nothing.
- **MAIN FG_E 54 ms against the Week 1 MAIN regime.** 54 ms is below the MAIN-regime Week 1 whole-job p99 of 55.42 ms (pooled); it covers only the Week 3 value of 49.17 ms. It is the frozen calibration value (OD4) and is kept (OQ5).
- **MAIN and HEAVY use different estimation rules.** MAIN uses the frozen calibration value; HEAVY is derived here as the nearest-rank p99 of the 50 ms steady helper-only arms (n = 900), rounded up to 47 ms, a margin of 1.6 ms over the Week 3 HEAVY value of 45.42 ms. HEAVY therefore rests on 900 samples and a thin margin.
- STALE4: the MAIN draw has a minimum release gap of 60 ms for any seed (jitter at most 40 ms; seed 20261130 and 7101 both give 60), HEAVY has 50 ms. STALE4 50 ms is at most both, and above the 10 ms publish interval (the loader relation), so the calibration stale and publish values fit both conditions unchanged.

## 5. Arms, controls and policy files

Nine policy arms per block per condition, each with its own helper-only control (same helper guard, policy file and foreground schedule, helper ready, foreground running, no requester): B0 (local only), B1 (remote only), B2 (estimated fastest), B3-A100, B3-A200, B3-A400 (fixed allowance 100, 200, 400 ms per 1000 ms window, guard `fixed-allowance`), B4 (foreground-informed, guard `foreground`, primary FG_E), **B4-onnx (labelled B4 SENSITIVITY: ONNX-only foreground estimate, MAIN 30 ms and HEAVY 29 ms; always reported next to B4, never in place of it)**, B5 (remote first). B0, B1, B2 and B5 use the `common` guard. B3 and B4 share one requester rule (parity).

Each arm's policy file is the condition base (`policy-MAIN.json`, the calibration file `528defde...`; `policy-HEAVY.json`, `71704fd8...`, which changes only FG_E to 47) with the arm's override, written by the driver as `json.dumps(policy, indent=1)`. The expected `run_start.policy_config_sha256` of every arm (`arm-policies.json`):

| Arm | MAIN | HEAVY |
| --- | --- | --- |
| B0, B1, B2, B3-A200, B4, B5 | `528defde` | `71704fd8` |
| B3-A100 | `6a01ebb7` | `633357f9` |
| B3-A400 | `73250668` | `1caab207` |
| B4-onnx | `883659dc` | `2b1b3799` |

The MAIN B3-A100, B4-onnx and base digests equal those the driver wrote for the calibration arms `b3-A100`, `b2s-b4-onnx` and `b2-b4`, which validates the rule. An arm whose recorded digest differs from this table is not part of the design and is excluded.

Arm names: `<cond>-b<k>-<arm>` and `<cond>-b<k>-<arm>-control` with `<cond>` in `main`, `heavy` and block `k` in 1 to 3 (for example `heavy-b2-B3-A400-control`); a repeat appends `-a1`. Per block per condition: 18 arms; in total 108 E3 arms.

## 6. Blocks, arm order and pair order

PRE-DECLARED (`run-order.json`): the arm order comes from `evaluation.build_manifest` with the nine arms in place of its fixed six policies, seed 20261130 (OQ1), three blocks; the order is shuffled by the seed within each block, the control runs first in blocks 1 and 3 and second in block 2, and MAIN and HEAVY use the same order. The unmodified tool's own output (six policies, hard-coded draft label) is kept as `manifest-MAIN.json` and `manifest-HEAVY.json`.

| Block | Pair order (each pair is control then policy in blocks 1 and 3, policy then control in block 2) |
| --- | --- |
| 1 | B1, B3-A100, B3-A200, B4-onnx, B3-A400, B4, B5, B0, B2 |
| 2 | B5, B2, B3-A100, B4, B4-onnx, B1, B3-A400, B0, B3-A200 |
| 3 | B4-onnx, B2, B3-A100, B0, B3-A400, B5, B4, B1, B3-A200 |

The control runs first in two of the three blocks (1 and 3) and second in one (2), tied to the block, so B0's delta (B0 against its own control) measures this order effect together with noise.

Within a block all 18 arms share one offered trace and one foreground schedule. Both conditions in block k use the same offered trace (section 7).

## 7. Held-out data handling

- **IDs only until the run.** The 300 held-out images exist in this design only as the ID list of the approved split (`heldout-ids.json`, digest checked against `split.json`). No held-out image has been fetched, opened, run or scored, and none will be used for tuning: every setting is frozen above, and nothing is changed in response to held-out outcomes.
- **Verified fetch (task T2).** Before deployment the Implementer fetches the 300 JPEGs from the COCO 2017 validation source on the workstation into a new private folder, checks each for the JPEG marker, the 2 MiB and 4194304-pixel limits and decoded dimensions equal to the annotation's width and height, records each SHA-256, and writes a COCO-format dataset manifest (IDs, `val2017/<file>` paths, digests, annotation entry with sha256 `e8c7f790...`). That manifest's digest is the held-out dataset digest; it is recorded before any arm and never changes during the run.
- **Deployment.** The same bytes go to the Pi only (the requester reads them; the helper receives JPEG bytes over RPC; the foreground uses the calibration images). The requester verifies every digest at start (`artifacts.observations`), and the preflight compares the Pi's manifest digest with the recorded one.
- **Offered trace (OQ3).** Offer i of block k uses `held_out[((k - 1) x 240 + i) mod 300]` in the split's ranked order (`offers-block-{1,2,3}.json`). Each block uses 240 distinct images; over three blocks every held-out image is offered, 120 three times and 180 twice. E4 uses the block 1 trace.
- **Scoring** uses only `scoring.json` and the pinned annotation file, through `evaluation score` and `summarize` on retained traces, after the arms run.

## 8. Session order and time estimate (no cap)

PRE-DECLARED order: **B-0** (preflight and the Week 2 B01 regression at the held-out revision, calibration images), **H-M1**, **H-H1**, **H-M2**, **H-H2**, **E4**, **E4-W** (the Week 2 contract cases, section 11.5, run as their own stage straight after E4; see "The E4-W stage" there), **H-M3**, **H-H3** (H = held-out block, M = MAIN, H = HEAVY). The interleaving exists only so partial results stay balanced if the run is interrupted. There is no deadline, cut-off or time-based skipping: every stage runs to completion, an interrupted session resumes where it stopped, and a disrupted arm repeats once (section 9). The driver's budget gate is used only as a pause tool (any `paused-budget` exit is resumed, never skipped).

Estimates use two rates: the **planning** rate of 2.8 min per arm (runbook) and the **expected** rate of 1.98 min per arm, MEASURED in calibration run `week3-board-885595b-20261129T041620Z` (arm median 116 s from stage start to acceptance, n=37, plus a 2.5 s median gap). Each arm includes the 60 s start lead, the 30 s window, the drain of the requester, foreground and helper, the 10 s after-phase clock collection, the trace fetch and the checks. A stage preflight (when a stage starts a new driver session) took at most 2.6 min in calibration (preflight plus B01).

| Stage | Arms | Expected (min) | Planning (min) |
| --- | --- | --- | --- |
| S0 deployment, held-out dataset push and checks | none | 20 (estimate; the calibration deployment took about 8) | 20 |
| B-0 preflight and B01 | 1 scenario | 2.6 | 15 |
| One held-out block, including its own preflight and drains | 18 | 38.2 | 55.4 |
| Six held-out blocks | 108 | 228.9 | 332.4 |
| E4 policy-level arms, including preflight | 22 | 46.1 | 66.6 |
| E4-W Week 2 contract cases (section 11.5) | up to 14 runs | 18 (estimate from the Week 2 core session, about 1.3 min per run) | 20 |
| Repeats of disrupted arms | about 7 (calibration infrastructure rate: 2 of 39 arms) | 13.8 | 19.6 |
| Cleanup after the session | none | 10 | 10 |
| **Total board time** | 130 arms plus B01 and E4-W | **about 340 min (5.7 h)** | **about 484 min (8.1 h)** |

## 9. Exclusions and repeats (OD3)

- An arm is **disrupted** if any of these holds: the clock rule fails; any trace's `run_end` outcome is not `completed`; a drain fails; the Jetson power mode or either boot ID differs before and after the arm; a helper-only control shows any borrowed `admission` or `dispatch`. A disrupted arm keeps its raw data, is excluded and repeats once as `-a1`. An arm whose checker fails is treated the same way, and the checker failure is also reported as a correctness finding with the failing rule and keys.
- If the repeat is also disrupted, that pair is excluded and reported with both attempts; its cell then has fewer than three repeats, stated with n. No arm runs a third time unless the owner says so for that arm.
- An arm whose recorded policy, runtime, schedule or offered-trace digest differs from the frozen design is excluded and reported.
- Every exclusion is listed with arm, attempt, rule and evidence path. Exclusions never depend on performance metrics (useful rate, miss rate, latency, slack). A checker failure is a disruption by rule, not by outcome, and its failing rule and keys are reported as a correctness finding.
- **Infrastructure halts (not result-based).** The session pauses and the Orchestrator is asked when: a preflight fails (exit 3); a board is unreachable; a boot ID or the power mode changes; an arm's `-a1` repeat fails the clock rule again; or the Pi to Jetson wall offset reaches 1 s. Clocks are never changed without the owner.

## 10. Analysis and reporting (E3)

Erratum (2026-11-30): item 4 states the chance rate of a 3-against-3 range separation (p = 0.1, about 4 of 40). The same-sign rule actually used separates by chance with probability 1/4 (about 10 of 40); see the preamble of the held-out results. The rule itself is unchanged.

All quantities are recomputed from retained traces by a script, per condition, per block and per arm. Rates are over all offered observations (240 per arm): overflow, `NO_FEASIBLE_ROUTE`, refusals, expiry, late and invalid outcomes stay in the denominator. The foreground miss rate is over all scheduled jobs (MAIN 303, HEAVY 600).

Per policy arm (treatment) and block:

- **Requester:** timely useful rate (frozen scoring), timely valid rate, fallback rate, refusal rate by reason (helper refusals over offered), terminal reasons over offered, success latency p50 and p95 and terminal-failure latency, retry rate, losing work (count and service ms on the Pi and on the Jetson), borrowed service per second, estimator diagnostics.
- **Foreground (paired with the arm's own control):** miss delta in pp (`100 x (miss_treatment - miss_control)`), p95 and p99 response deltas in ms, minimum slack of treatment and control, the clock bound.

Aggregation (OD3): for each (condition, arm) the per-block values, their mean and their min-max over the accepted blocks, with n. No significance claims, no intervals, no selection, no miss budget. B0 against its control is the noise floor of the paired delta. B4-onnx is always shown beside B4.

Pre-declared figures and tables:

1. **Key plot (per condition):** timely useful rate (y) against incremental foreground misses, the miss delta in pp (x); one point per arm at the mean with min-max bars on both axes; B3-A100, B3-A200 and B3-A400 joined in allowance order; B4 and B4-onnx labelled; B0 the reference.
2. The same with the p99 delta (ms) on x, and a minimum-slack chart per arm (treatment and control). In calibration the miss delta was 0.0 pp in every pair and the tail and slack carried the signal, so both figures are pre-declared.
3. The B3 sweep table per condition (all three allowances, every block), with no point selected.
4. **When simpler admission is not separated from foreground-informed protection:** for B3-A100, B3-A200, B3-A400, B2 and B5 against B4, per condition, the within-block differences (arm minus B4) of each metric (timely useful rate, miss delta, p99 delta, treatment minimum slack), with their mean and min-max over the blocks. Absolute ranges are not compared: each block offers different images, which at 240 offers alone moves a rate by about plus or minus 2 pp, the size of the arm differences seen in calibration (0.975 to 0.996), so overlapping absolute ranges would almost always read as a match. A metric is called separated only when all three within-block differences have the same sign; otherwise the text is "not separated at n=3". The word "matches" is never used. A full 3-versus-3 separation happens by chance with p = 0.1, so about 4 of 40 comparisons will separate by chance; a separation is a lead, not a finding. No threshold is used.
5. **When offloading costs more than it saves:** per condition, each borrowing arm against B0 as within-block differences (arm minus B0) on timely useful rate and on foreground cost (miss delta, p99 delta), with mean and min-max. It is stated that offloading did not pay only where the within-block useful-rate differences are all at or below zero (no gain) while the miss-delta or p99-delta differences are all above zero (a cost); otherwise "not separated at n=3". B0 carries the control-order effect (section 6), and the chance caveat of item 4 applies.
6. Exclusions, repeats, clock bounds, per-arm digests and the HEAVY and MAIN predicted-versus-measured B4 admission.

## 11. E4 design (issue #4)

E4 is fault evidence, separate from E3, and pre-declared here before any E4 or held-out data. Machine-readable form: `e4-design.json`.

### 11.1 Setup

MAIN foreground and `policy-MAIN.json`; the block 1 offered trace (held-out images, so the Nano and Tiny winners can be scored); one arm per cell, no helper-only controls; a disrupted arm repeats once (section 9). Per-attempt traces on both nodes, plus the proxy trace where the proxy is used. Fault hooks and the proxy are enabled only in E4 arms.

### 11.2 Fault cases and the existing mechanisms that produce them

| Case | What | Mechanism (existing tool) | Parameters and source | Pre-declared "fault produced" expectation |
| --- | --- | --- | --- | --- |
| NOM | No fault, baseline for the variants | none | none | none beyond the defaults |
| OVL | Overload: capacity-limited helper, admission rejection | Helper runtime override `max_pending` | 0, the Week 2/3 catalog value (F7c, P1, VS, VP3): the second request of each burst pair finds the single worker busy and is refused `WORKER_CAPACITY` (OQ8) | helper `admission` refuse `WORKER_CAPACITY` at least once; Pi `rpc_end` `RESOURCE_EXHAUSTED` at least once |
| UNA | Helper unavailable for the whole arm | Pi fault proxy (`src/fault_proxy.py`) | Mode `refuse` (the proxy default, no window) on every connection with requester `connect_timeout_ms` 100: `ALWAYS_REFUSE` and `FAST_CONNECT` of the Week 2 catalog (board scenarios F10b, F10c). Rev 2: a 100000 ms `refuse_window` starts at the requester's startup connect about 60 s before the first offer, so it would end only about 10 s after the last cutoff; `refuse` has no window to expire | Pi `rpc_end` `UNAVAILABLE` at least once; zero helper admissions |
| DIS | Disconnect after the request reached the helper, every connection | Pi fault proxy | `reset_after` 0 ms: reset 5 ms (the proxy quiet period) after the request is forwarded, below the measured minimum board helper worker time of 23.8 ms, so the reset always precedes the reply (F11 used 30 ms with a 400 ms padded helper) (OQ6) | Pi `rpc_end` `UNAVAILABLE` at least once; at least one helper admission. Rev 3: the arm also carries the disconnect rule (section 11.4a) |
| TMO | Timeout: blackholed connection | Pi fault proxy | `blackhole` on every connection | Pi `rpc_end` `DEADLINE_EXCEEDED` at least once on the arms whose remote attempt is not withdrawn (seq-nano, B1, B5); rev 3: the par-nano arm carries the withdrawal outcome rule instead (section 11.4b); zero helper admissions. The statuses will mix `DEADLINE_EXCEEDED` and `UNAVAILABLE`, reported as observed |
| EXP | Expiry: helper work stretched past every cutoff, queued work expires at the queue head | Helper fault hook `after_inference_delay` (`src/faults.py`) | 250 ms on every offer, selected by `request_id` = `deterministic_request_id(wire run ID, schedule index)`; the delay equals the frozen 250 ms deadline, so no delayed request can finish before its cutoff (OQ7) | helper `fault` event `after_inference_delay` at least once; Pi `rpc_end` `DEADLINE_EXCEEDED` at least once on the seq-nano, B1 and B5 arms; rev 3: the par-nano arm carries the withdrawal outcome rule instead (section 11.4b) |

**Reset race in DIS.** A reset delay of 0 ms narrows the reply-versus-reset race (the reset comes 5 ms after the request is forwarded, below the measured minimum helper worker time of 23.8 ms) but does not remove it. Rev 3 expects the race and bounds it with a rule (section 11.4a) instead of assuming it away.

**Expected runtime digest per case (rev 2).** The OVL override (helper `max_pending` 0) and the UNA override (requester `connect_timeout_ms` 100) change `config.json`, so the E3 frozen-runtime-digest check would reject those arms. `e4-design.json` records `expected_runtime_config_sha256` per case: NOM, DIS, TMO and EXP `cd10adb8...` (the frozen profile), OVL `d5b99c58...`, UNA `6978310b...` (full values in section 14). An E4 arm is checked against its case value, never against the frozen profile digest alone. The EXP fault plan and the proxy cases make the E3 rule "`fault_plan_sha256` null" an E3-only rule.

Cancellation is exercised in every par-nano arm (the requester cancels the remote attempt after a local win; the helper completes the cancelled work, which is the designed losing work), in DIS (the helper sees the call cancelled by the reset and keeps the charged work) and in the E4-W contract cases. Expiry is exercised in EXP and E4-W.

All of these mechanisms exist and passed on the boards in Week 2 (proxy modes, helper hooks, runtime overrides). The policy board driver cannot yet use them in a policy arm: routing the requester through the Pi proxy, helper runtime and requester runtime overrides, and helper fault plans are implementer task T8 (size L). No new fault type is introduced.

### 11.3 Arms (22, in this order)

1. seq-nano and par-nano under each case, as pairs: NOM (seq first), OVL (par first), UNA (seq first), DIS (par first), TMO (seq first), EXP (par first). Names `e4-<case>-seq-nano` and `e4-<case>-par-nano-wr`.
2. B1 (remote only, no fallback) and B5 (remote first, with the local Tiny fallback) under OVL, UNA, DIS, TMO and EXP (OQ8). Names `e4-<case>-B1`, `e4-<case>-B5`.

Every E4 arm also carries the Week 2 checker and the Week 3 policy and foreground invariants unchanged, `offers` 240 and the foreground job count. Every arm except the four DIS arms and the par-nano arms (section 11.4) keeps the default `unobserved_send` expectation of 0; the four DIS arms use section 11.4a.

Limitations, stated in the report and not fixed by adding arms: B1 and B5 have no no-fault (NOM) E4 arm, so their fault results have no E4 baseline of their own; and E4 Nano winners are scored with the 0.35 threshold calibrated for Tiny.

### 11.4 The prospective par-nano expectation (owner-approved, defined here)

**Rule name** `withdrawn_after_local_win`, expectation key `unobserved_send_rule`, implemented in `src/policy_check.py` (the Week 2 `trace_check.py` stays unchanged).

**Evidence fields.**

- Helper trace: `waiter_end` with `request_id`, `attempt_number`, `outcome`.
- Pi trace: `run_start` with `role` and `policy`; `rpc_start` with `request_id`, `attempt_number`; `rpc_end` with `request_id`, `attempt_number`, `status`, `requester_cancelled`, `event_seq`; `result_validation` with `request_id`, `route`, `committed`, `event_seq`; `app_terminal` with `request_id`, `reason`, `winner_route`.

**Definition.**

- U, the unobserved sends: keys (request ID, attempt number) with a helper `waiter_end` `outcome=sent_ok`, a Pi `rpc_start`, and no Pi `rpc_end` with status `OK` (exactly the set `trace_check.check_join` counts). A `sent_ok` with no Pi attempt stays a join violation.
- W, the attempts withdrawn after the local result won: keys whose Pi `rpc_end` has `status=CANCELLED` and `requester_cancelled=true`, whose request has a `result_validation` with `committed=true` and `route=local` whose `event_seq` is below that `rpc_end`'s, and whose `app_terminal` has `reason=SUCCESS` and `winner_route=local`.
- **Pass if and only if U is a subset of W.** The allowance is therefore at most the number of withdrawn attempts, and every unobserved send not explained by a withdrawal is a violation. When the rule passes, only the `unobserved_send` expectation failure of `trace_check` is cleared; every other violation stands.
- `check.json` gains `par_withdrawal`: `unobserved_send` (size of U), `explained` (U and W), `unexplained` (U minus W, with the keys), `withdrawn_after_local_win` (size of W).

**Scope, so sequential arms stay at 0.** The rule applies only when the Pi `run_start.policy` is `par-nano`. The key on any other policy is a violation (`unobserved_send_rule_not_applicable`), and it cannot be combined with `unobserved_send` or `unobserved_send_max`. The driver writes the key only for the E4 `-par-nano-wr` arms. seq-nano, B0 to B5 and the Week 2 modes keep the default expectation of 0, unchanged.

**Unit tests** (in `tests/test_policy_check.py`, synthetic traces):

1. par-nano, three unobserved sends, all withdrawn after a local win: pass, explained 3, unexplained 0.
2. par-nano, one unobserved send whose `rpc_end` is `DEADLINE_EXCEEDED`: fail, unexplained 1.
3. par-nano, `CANCELLED` but `requester_cancelled` false or absent: fail.
4. par-nano, `CANCELLED` with `requester_cancelled` but the committed winner is remote: fail.
5. par-nano, `CANCELLED` with `requester_cancelled` but no commit (`ALL_ROUTES_FAILED`): fail.
6. par-nano, the local commit's `event_seq` is after the cancelled `rpc_end`: fail.
7. par-nano, withdrawals present and no unobserved send: pass, all counts 0 except W.
8. par-nano with explained and unexplained sends mixed: fail, the unexplained keys listed.
9. par-nano, a helper `sent_ok` with no Pi `rpc_start`: the join violation is still reported.
10. seq-nano with one unobserved send, with the key: fail as not applicable; without the key: fail on the default 0, as before.
11. B1 with the key: fail as not applicable.
12. Combining the key with `unobserved_send` or `unobserved_send_max`: rejected.
13. The CLI writes the `par_withdrawal` block to `check.json`.
14. par-nano without the key and with an unobserved send: still fails on the default 0 (this protects the four excluded attempts).
15. par-nano with a withdrawn attempt-2 key (attempt number 2 explained by a local win): passes; the same key failing a condition of W fails.
16. The rule passes but an unrelated violation remains: the arm still fails; only the `unobserved_send` expectation failure is cleared.

Optional diagnostic (not a pass criterion): per explained key, the time from the helper's send to the Pi's cancel.

A read-only check (QA, not a unit test) runs the new checker over the four retained calibration attempts and must report explained 33, 30, 20 and 41 with unexplained 0, matching the published diagnosis. Those four attempts (`b1-par-nano`, `-a1`, `-a2`, `-a3`) **stay excluded as recorded**: they are never relabelled, re-checked into evidence or paired.

**Order of work.** The rule, its tests and the driver change are committed and pushed to `origin/feat/3-heldout-and-fault-runs` before the deployment revision is cut (gate G1), so the whole session, including the first par-nano arm `e4-nom-par-nano-wr`, runs on a revision that has it. Every new par-nano arm carries the label "par-nano under the prospective withdrawal rule (new arm, separately labelled)".

### 11.4a Rev 3: unobserved sends in the disconnect (DIS) arms

**Found in.** The loopback stand-in dry run `week3-standin-sssssss-20261129T110158Z` (22 arms, fake service, no board): the four DIS arms (`e4-dis-par-nano-wr`, `e4-dis-seq-nano`, `e4-dis-B1`, `e4-dis-B5`, each with its repeat) all failed the default `unobserved_send` expectation of 0 with 3 to 9 unobserved sends per attempt, for every policy including seq-nano and B1. Each unobserved send was a helper reply sent (`waiter_end` `sent_ok`) to an attempt whose connection the proxy reset, so the Pi never saw it: the Pi `rpc_end` of that attempt was `UNAVAILABLE` and a proxy `reset_after` event (a connection opened under the reset script, not a logged reset) lay within 50 ms before or during the attempt. A disconnect fault inherently allows this race, and it is not a withdrawal, so the par-nano rule does not explain it.

**Rule name** `tied_to_proxy_reset`, expectation key `unobserved_send_reset_rule`, in `src/policy_check.py`, written into the four DIS arms of `e4-design.json` only (every policy). It needs the proxy trace (`policy_check --proxy`, already passed by the driver).

- R, the connections opened under the reset script: `fault` events of the proxy trace with `hook=proxy` and `action` `reset_after#n`. `src/fault_proxy.py` `_serve` writes each one through `_record` when the proxy accepts a connection (around line 128); the reset itself (`reset_later`) is never logged. So an R event shows that a connection was opened, not that it was reset. The proxy runs on the Pi, so their `monotonic_ns` share the Pi trace clock.
- U as in 11.4. V is U (seq-nano, B1, B5) or U minus W (the par-nano DIS arm, which also carries the unchanged par rule, so a withdrawn attempt is explained by W and any other by a reset).
- **Pass if and only if every key of V** has a Pi `rpc_start` and a Pi `rpc_end` with status `UNAVAILABLE` and is matched one to one with a distinct event of R whose `monotonic_ns` lies in `[rpc_start - 50 ms, rpc_end]` of that attempt (greedy by attempt end time, earliest free reset first, optimal for this matching). This implies `|V| <= |R|`, and the checker also reports `unobserved_send_exceeds_resets` explicitly when `|V| > |R|`. Only the `unobserved_send` expectation failure is cleared; every other violation stands. A missing proxy trace ties nothing, so it fails.
- `check.json` gains `disconnect_reset`: `unobserved_send`, `explained_by_withdrawal`, `proxy_reset_events`, `tied_to_reset`, `unexplained` (with keys).

**Strength, stated plainly.** The proxy trace carries no request ID and its connection number is not in the Pi trace, so a connection cannot be tied to an attempt by identifier. The R events are connection openings, so a tie only shows that a connection opened within 50 ms before or during the attempt, and that the attempt ended `UNAVAILABLE`. Measured on the stand-in DIS traces: about 255 R events per arm against about 420 `UNAVAILABLE` attempts the helper admitted; only 1 or 2 attempts per arm have no R event in their window; about 100 per arm tie only because of the 50 ms slack. The count bound therefore never binds, and the rule in effect means "every unobserved send ended `UNAVAILABLE`". It is weaker than an identifier tie and can pair a reply with a neighbouring attempt's connection when attempts overlap (burst pairs are 10 ms apart), which does not change the count. Any send whose attempt did not end `UNAVAILABLE`, any send with no distinct R event in its window, and any unobserved send in an arm without the key stay violations.

**Known limitation of the E4 DIS check (accepted, no change to the rule).** In the DIS arms a helper bug that logs `sent_ok` for a reply written after the reset looks the same as the race. Scenario F11 would catch it, but F11 is not in E4-W.

**Superseded text.** The `disconnect_rule.strength` text inside `e4-design.json` ("by when it happened") is superseded by the corrected wording of this section. The file stays unchanged so its digest and the rev 3 folder stay byte-identical.

**The stand-in artifact was considered.** The Reviewer's caveat (the fake helper is faster than the proxy's 5 ms quiet period while real worker time is at least 23.8 ms) is partly right but not the whole cause: the stand-in helper took about 27 ms. On this Windows host `asyncio.sleep(0.001)` takes about 12 ms, and the proxy polls its quiet period with 1 ms sleeps, so the reset landed after the fake helper had replied. On the boards (Linux, about 1 ms timer granularity, worker time at least 23.8 ms) the reset normally comes first and few or no unobserved sends are expected, but a race (a stalled proxy loop, a split request, a slow quiet-period poll) is possible and a stricter 0 would then void a legitimate arm. The rule is written for the boards: it allows no more than the resets and only on UNAVAILABLE-ended attempts, and does not depend on the stand-in artifact being absent.

### 11.4b Rev 3: par-nano timeout and expiry arms (withdrawn remote attempt)

**Found in.** The same stand-in run: `e4-tmo-par-nano-wr` and `e4-exp-par-nano-wr` (and repeats) failed the case requirement `rpc_end` `DEADLINE_EXCEEDED`. In par-nano the local result wins first (about 50 ms, far below the 250 ms cutoff) and the requester cancels the remote attempt, which ends `CANCELLED`, so a remote `DEADLINE_EXCEEDED` is not expected there. The requirement was written for sequential arms.

**Policy-aware requirement.** In `e4-design.json` the `DEADLINE_EXCEEDED` item of the TMO and EXP cases carries `except_policies: ["par-nano"]`. It applies to seq-nano and B1 and B5, where the remote attempt is not withdrawn (B2, B3, B4 are not E4 arms; the same holds for them). The other required items (zero helper admissions in TMO, the helper `fault` event in EXP) apply to every policy. `policy_boards.arm_requires` resolves the items per arm and `heldout_plan check` compares them with the design.

**Withdrawal outcome rule** `local_win_withdrawn`, expectation key `par_remote_outcome`, written into the par-nano TMO and EXP arms only and refused on any other policy (`par_remote_outcome_not_applicable`). With W as in 11.4, it passes if and only if:

- every Pi `rpc_end` with status `CANCELLED` is in W (requester cancelled, a committed local result below it in event order, `app_terminal` `SUCCESS` from local), so a `CANCELLED` without the recorded withdrawal fails (`par_cancelled_without_withdrawal`);
- no `app_terminal` has `winner_route` remote and no remote `result_validation` is committed (`par_remote_won`);
- every local result of W committed at or before the request cutoff and before the remote attempt's deadline (its `rpc_start` time plus `timeout_ns`) (`par_local_after_cutoff`);
- W is not empty, so the withdrawal is recorded at least once (`par_no_withdrawal`).

Other remote endings beside the withdrawals (for example `UNAVAILABLE` from a fail-fast attempt on a failed channel, which the stand-in showed in TMO) are allowed. The par-nano unobserved-send rule of 11.4 is unchanged and stays on these arms.

**Tests added (rev 3).** `tests/test_disconnect_rule.py` (16): tied sends pass for every policy; more sends than resets fails; one reset cannot explain two replies; an attempt ending `DEADLINE_EXCEEDED`, `CANCELLED` or `RESOURCE_EXHAUSTED` is not tied; a reset outside the window does not tie; a reset of another mode is not a reset; no proxy trace fails; the same sends in an arm without the key fail for every policy; the par-nano union passes and fails correctly; unknown names and clashing keys are refused; overlapping windows match. `tests/test_par_outcome.py` (14): the pass case; `CANCELLED` without `requester_cancelled`, without a local commit, with a late commit in event order, or with a remote winner fails; a local commit after the cutoff or after the remote deadline fails; no withdrawal at all fails; other endings beside a withdrawal pass; other policies refuse the key. `tests/test_heldout_plan.py` (3 added): the reset rule sits on exactly the four DIS arms, `DEADLINE_EXCEEDED` applies only to the arms whose remote attempt is not withdrawn, and `check_plan` catches a changed require or a dropped rule.

**Loopback stand-in re-run with rev 3.** Run `week3-standin-sssssss-20261129T115439Z` (stage E4 only, plan and deployment from `runs/week3-heldout-standin-20261129T115424Z/`, built from the rev 3 design folder; loopback, fake service, orchestration only, not board evidence): **22 of 22 arms accepted, exit 0, no repeat needed**. The six arm names that failed in `week3-standin-sssssss-20261129T110158Z` (16 accepted, 6 failed) all pass: `e4-dis-seq-nano` (4 unobserved sends, 4 tied to resets), `e4-dis-par-nano-wr` (1, 1), `e4-dis-B1` (5, 5), `e4-dis-B5` (7, 7), `e4-tmo-par-nano-wr` and `e4-exp-par-nano-wr` (withdrawal outcome rule satisfied, no `DEADLINE_EXCEEDED` required). The other 16 arms still pass with their rev 2 expectations unchanged, including every seq-nano, B1 and B5 arm outside DIS at 0 unobserved sends. The race still shows in the stand-in (1 to 7 unobserved sends per DIS arm), which is why the rule is needed, and none was left unexplained. Offline negative checks on this run's real traces (`runs/week3-heldout-standin-20261129T115424Z/analysis-rev3.txt`), all of which fail as required: the DIS traces without the key; with only one reset event kept (sends beyond the reset count); with no proxy trace; with one unobserved attempt changed to `DEADLINE_EXCEEDED`; under a default-0 (non-DIS) expectation; par-nano TMO with `requester_cancelled` false, with the remote winning, with no recorded withdrawal and with a local commit after the cutoff; the key `par_remote_outcome` on seq-nano; and the par-nano TMO traces under the seq-nano expectation (which still requires `DEADLINE_EXCEEDED`).

**Revision record of the rerun.** The rerun's `revision.txt` names 41170a1, a hash from before the branch rewrite. Its `src/` and `tests/` trees are identical to 9bebcc2.

**Residual risks, not tested on boards.**

- DIS reset-versus-reply timing under MAIN foreground load is unknown. A spurious failure is possible when an unobserved send falls on the startup connection opened about 60 s before the first offer, or when two racing replies share one connection.
- The par-nano timeout and expiry arms need the local result to commit before the cutoff under load, and E4 no longer exercises par-nano's `DEADLINE_EXCEEDED` path.
- The status mix of a blackhole on Linux is unknown, and `except_policies` has only run on loopback.
- The late-commit check passes silently if `commit_check_ns` or `cutoff_ns` is missing (both are present today).
- The 50 ms connection slack has never been tested on a board.
- The E4-W planning time (20 min) may be low, because each scenario runs its own acceptance preflight.

### 11.5 E4-W: helper-level contract cases

The checkpoint's E4 cases 1 to 3 (cancel then attach before expiry, the completion and publication expiry boundary, replay within retention and no replay after expiry) are the Week 2 board scenarios F2, F3, F4, F13, F14 and F22, which passed on the boards at `ef30efa`. They are rerun once at the held-out revision through `acceptance boards --only F2,F3,F4,F13,F14,F22` as regression evidence, after the policy-level arms (OQ10).

**The E4-W stage (an Implementer note, checked).** The Implementer reported "I added an E4-W stage after E4". It is not a design change. The design already declares the rerun: `e4-design.json` carries `week2_contract_cases` with the six scenarios, section 11.5 and OQ10 state it, and the time table in section 8 counts "up to 14 runs". What `heldout-design.json` does not have is a stage entry for it: its stage list stops at `E4` (B-0, H-M1, H-H1, H-M2, H-H2, E4, H-M3, H-H3). `heldout_plan.build_plan` therefore turns `week2_contract_cases` into a plan stage `E4-W` (kind `regression`, scenarios F2, F3, F4, F13, F14, F22, estimate 3.4 min per arm) directly after `E4`, so the driver can run, pause and resume it as its own stage with the existing regression mechanism (the one B-0 uses for B01), instead of folding six scenarios into the E4 stage or running them by hand. `check_plan` leaves `E4-W` out of the stage-order comparison with the design because the design lists no such stage. It adds no policy arm (the 130-arm count is unchanged), changes no value, order or expectation, and is regression evidence only. The stage list line in section 8 now names it so the written order matches the plan.

### 11.6 E4 reporting

Per arm: every terminal reason over offered, the per-attempt status table (statuses, status sources, retries, dispositions including `ATTACHED`), fallback rate and winner route and model, timely valid and timely useful (frozen scoring), success and terminal-failure latency, helper refusals by reason, queue bounds against the limits, queue expiries, cancellations and withdrawals, losing work on the Pi and the Jetson (count and service ms), unobserved sends (explained and unexplained for par arms) and the foreground outcomes (descriptive; there is no control). Per case: seq-nano against par-nano (useful rate, winner shares, losing work, terminal-failure latency) and B1 against B5. One repeat, no significance claims.

## 12. Open questions (recommendation applied, confirm at gate G0)

| ID | Question | Applied recommendation | Alternative |
| --- | --- | --- | --- |
| OQ1 | Seed for the arm order | 20261130, the owner-approved held-out seed | Any other integer, pre-declared |
| OQ2 | Seed of the held-out MAIN foreground draw ("7101-style") | 20261130: a held-out draw distinct from the calibration schedule; any seed gives the 60 ms minimum gap | 7101, the calibration schedule itself |
| OQ3 | Which held-out images each block offers (240 offers, 300 images) | Rotation by block, so all 300 are used; identical within a block for all arms and both conditions | The same first 240 in every block (pure repeats, 60 images never offered) |
| OQ4 | Foreground input images | The calibration three-image set (IDs 1 to 3), unchanged from calibration | Held-out images in the foreground too |
| OQ5 | MAIN uses the frozen pooled FG_E 54 while HEAVY uses a per-regime value | Keep 54 (OD4 freezes the calibration package; board-calibrated) | Per-regime 56 for MAIN (B4-onnx stays 30) |
| OQ6 | DIS reset delay | 0 ms (narrows the reply-versus-reset race, does not remove it; rev 3 bounds the race with section 11.4a) | 30 ms (F11's board-verified value; a reply can race the reset, which could fail an arm on an unexplained unobserved send) |
| OQ7 | EXP delay and selection | 250 ms on every offer | 250 ms on the second request of each burst pair only |
| OQ8 | E4 overload mechanism and the B policies under faults | `max_pending` 0; B1 and B5 | Offered 16/s (the Week 1 approved stress rate); B2 and B4 as well (+10 arms) |
| OQ9 | E4 condition and images | MAIN and the block 1 held-out trace | The calibration images |
| OQ10 | Include E4-W (Week 2 contract cases) | Include, after the policy-level arms | Leave out |
| OQ11 | The runtime profile keeps its internal `test-provisional` label | Keep the bytes identical to calibration | Relabel `approved` (new digest) |

## 13. Not approved and not run

- The Ethernet-versus-Wi-Fi comparison and a TensorRT execution-provider test (checkpoint optional extensions) are **not approved** and are not part of this design. So are MAXN power mode, the constrained link, a tighter foreground deadline, 16 borrowed requests per second in E3, Jetson queue polling and stricter all-class scoring.
- The four calibration par-nano attempts stay excluded. No calibration result is reclassified by this design.
- No significance claim, interval, ranking, B3 operating point or miss budget is produced.

## 14. Evidence, reproduction and digests

Design folder `runs/week3-heldout-design-20261129T115318Z/` (private; rev 3, superseding the unchanged rev 2 folder `runs/week3-heldout-design-20261129T093033Z/` and the unchanged rev 1 folder `runs/week3-heldout-design-20261129T090515Z/`). Reproduce from `runs/` with `fleetmesh` importable at this branch: `python week3-heldout-design-20261129T115318Z/derive.py <out.json>` and `python week3-heldout-design-20261129T115318Z/make-design.py`. Key digests (SHA-256, full values in its `digests.txt`):

| File | SHA-256 |
| --- | --- |
| `heldout-design.json` | `14f05325b0e7f4f30dc2fb9e511d68904d7d0c80c0797e5200512b8f4b16c52f` |
| `e4-design.json` (rev 3; rev 2 was `dee1007f...`) | `524f10e39bcbf165e13607484c20ca1687d63a479ff03071a4468b65f5c52d32` |
| `run-order.json` | `796820ead6885ae2451b4c8ed0f53fde5d7d98087199a18450b641d26807ec19` |
| `arm-policies.json` | `290f4e0377c9cf9b01ec9bebd44b887fdfea0c6c6d202b630749d1ead2446389` |
| `policy-MAIN.json` | `528defde6bd422ae185142666082aa6421e6a6c497846b23c377e5194cd25b09` |
| `policy-HEAVY.json` | `71704fd845da647e17a3439901a6d6a9565526bfa9ee782be805de9683e423ad` |
| `runtime-profile.json` | `cd10adb82ebab6e04f48b064736e78ba3f6c362a5403f7d42b5e990ce8f7c3f2` |
| `scoring.json` | `18ee5ecc347009380d3e9b83051aec9f7872b6cc9b2597452e225d24c2860f44` |
| `heldout-ids.json` | `7634b1991e092f6349f0b6c90b3780fd863aa96b6655f7af2c6624978b68995d` |
| `offers-block-1.json` | `1d7d9d8f66a9845720b1dcd4a557c3f5eb8fd0a09753f37ef1f3cd4b35b02656` |
| `offers-block-2.json` | `4c5af9da429805a3d71cb2d99bc90f65098953162700da9971b29c784ca0fe77` |
| `offers-block-3.json` | `1532a2465e25f4387c0d6d04cde15f845976828de6599ec1ef1cb270b74702e2` |
| `derive-out.json` | `1afc87b1e6429a56a8d590f8661323b82e1d4f467c99265aac77610e6d4736ca` |

Expected `config.json` digests per E4 case (also in `e4-design.json`): NOM, DIS, TMO, EXP `cd10adb82ebab6e04f48b064736e78ba3f6c362a5403f7d42b5e990ce8f7c3f2`; OVL `d5b99c58a284902b8f4e6584f65afd99e715a72086a166b3fbbcb9785b35527d`; UNA `6978310b84ccb3509354a26246f2788e888d84f5709a91bf368bcb31502ee196`. Rev 3 files that differ from rev 2: `e4-design.json` above, `make-design.py` `38739685f5b7b86b0320db4d379d343584eda4ed6b86b9cc1f4b5974cdc86820` (rev 2 `56f8d794...`) and `README.md` `a61393bd8abdc895fc5eb9d0e08e00a0f381e387ca312035291975ae2a491a54` (rev 2 `b3251166...`); every other digest above, and every other file in the folder, is byte-identical to rev 2 (`cmp` on all 19 other files, and rerunning `make-design.py` in the copy reproduces them). The E3 files (`heldout-design.json`, `arm-policies.json`, `run-order.json`, `policy-*.json`, `runtime-profile.json`, `scoring.json`, `heldout-ids.json`, `offers-block-*.json`, `manifest-*.json`, `derive*`) keep the digests in the table.

### Revision history

- rev 1 (`runs/week3-heldout-design-20261129T090515Z/`): the frozen design of 2026-11-29.
- rev 2 (`runs/week3-heldout-design-20261129T093033Z/`): applied the independent Reviewer's must-fix and should-fix items before any held-out data exists on disk, so it is not post hoc. Value changes: UNA proxy mode `refuse` instead of a 100000 ms `refuse_window`; per-case expected runtime config digests. Text changes: held-out provenance checks (task list), block-paired analysis (section 10), exclusion wording (section 9), the withdrawn stop rule (section 2), three added tests (section 11.4), and the notes in sections 4, 6 and 11. Any later change is labelled post hoc if made after the first held-out arm.
- rev 3 (`runs/week3-heldout-design-20261129T115318Z/`): rev 3, E4 expectation fixes before any held-out data. Found in the loopback stand-in dry run `week3-standin-sssssss-20261129T110158Z`, made before any held-out image is on disk and before any E4 board run, so a prospective design revision and not post hoc. Only the E4 files changed: the four DIS arms carry the disconnect reset rule (section 11.4a); the `DEADLINE_EXCEEDED` requirement of TMO and EXP excludes par-nano and the two par-nano arms there carry the withdrawal outcome rule (section 11.4b). The primary E3 comparison, its checker rules, the frozen values and every E3 design file are byte-identical, and so is the par-nano unobserved-send rule; seq-nano, B1, B5 and non-fault arms keep 0 unobserved sends except in the DIS arms. Any later change is labelled post hoc if made after the first held-out arm.
