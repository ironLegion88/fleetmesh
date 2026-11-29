# Week 3 board runs: diagnosis of repeats, exclusions and checker failures

**Scope.** Every repeat, exclusion and checker failure of the Week 3 calibration run (`week3-board-885595b-20261129T041620Z`, its aborted and invalid predecessors) and of the held-out E3 and E4 run (`week3-board-458fa0f-20261129T125002Z`), diagnosed from the retained raw traces (private, under `runs/`), plus the accepted arms whose behaviour needs a diagnosis before it is reported. Read-only on the evidence: no board was touched, and no code, rule, frozen value, exclusion or recorded verdict changed. Where an earlier document's statement is sharpened or corrected, that document carries a one-line cross-reference to this one.

**Labels.** MEASURED: read directly from a retained trace or record. DERIVED: computed from MEASURED values (counts, rates, bounds, intervals). ESTIMATE: a cross-node comparison through the chrony-disciplined wall clocks, with its stated error bound. HYPOTHESIS: a plausible cause that no retained record tests. Post hoc: an analysis chosen after seeing the data; it never replaces the frozen analysis.

**Classes.** A: infrastructure or setup. B: test harness or driver. C: checker expectation, prediction or recording precision. D: protocol race at a deadline boundary. E: a hardware limit where the system starts to fail. A and B items are documented and excluded from the findings; D, E and informative C items go to the report.

## Summary

| Item | Arms | Cause | Class | Reproducible | In the report as a system or hardware finding |
| --- | --- | --- | --- | --- | --- |
| 1. `retry_gate` pair (excluded) | `e4-una-B5`, `-a1`; `e4-tmo-B5`, `-a1` | The requester gates a retry on the fixed 100 ms attempt estimate; the retry placement logs the initial view's 101 ms (100 ms plus 1 ms validation). B5's 147 ms fallback reserve leaves retry waits of 100.04 to 102.35 ms, so 5 of 958 retries fell in (100, 101] ms: four on offer 0 (start-up latency on the Pi), one after an unlogged 2.1 ms pause | C (recording precision) | Yes: offer 0 landed in the band in 4 of 4 attempts | No as hardware; yes as a one-line verification note (no safety property was violated) |
| 2. First-attempt unobserved sends | `main-b1-B2`, `main-b2-B5`, `main-b3-B2` | The helper's send check passed 0.08 to 1.18 ms before its waiter deadline on the second request of a burst pair; the Pi's 102.8 ms client timeout fired first and the local fallback won | D | Statistically: 3 of 9 MAIN B2 and B5 attempts, about 1.4 per 1000 offers; none in HEAVY | Yes: a deadline-boundary race at an operating point whose remote timeout sits on the service-time tail; no hardware degradation |
| 3a. `b2-b0` (calibration) | `b2-b0` | Management ssh to the Pi over the hotspot Wi-Fi timed out; the arm's traces are complete and pass | A | No | No |
| 3b. `b2-b4-rep2-control` (calibration) | `b2-b4-rep2-control` | The resumed arm appended to the clock-collector file of the attempt stopped with the driver (1,701 s gap); the clock rule rejected it as designed | B | No | No |
| 3c. par-nano, four attempts (calibration) | `b1-par-nano`, `-a1`, `-a2`, `-a3` | The default expectation of 0 unobserved sends never covered replies to attempts withdrawn after a local win (33, 30, 20, 41, every one a withdrawal) | C (expectation gap, informative) | Yes, 4 of 4 | Yes, as the cost of parallel execution, through the prospective-rule `-wr` arms; the four attempts stay excluded |
| 3d. Invalid clock-gap run | 20 arms, 39 attempts | The Jetson's wall clock started at the Unix epoch (no battery-backed clock): 56.9 years from the Pi | A | No (preflight offset check added) | No |
| 3e. Driver bugs and failed starts | attempts 1 to 3, resume | Proxy port, B-0 runs directory, chrony reference read, resume state overwrite and probe ID reuse; workstation ssh client | B (A for the ssh client) | No (fixed and tested) | No |
| 3f. Wi-Fi dropouts | ssh-flake attempt, `b2-b0` | Management Wi-Fi to the laptop hotspot; the data path is the wired link | A | No | No |
| 4.1 Start-of-arm request losses | every helper-using E3 arm (also calibration and E4) | Each policy arm starts a new helper process without a warm-up inference; its first inference took 748 to 808 ms. 127 of the 129 requests lost in the 54 accepted E3 treatment arms were at the arm start | B | Yes, every helper-using arm | Yes, as a measurement caveat: the E3 useful-rate deficits against B0 are a start-up transient, not a steady-state cost |
| 4.2 First foreground job sets the B0 and B4 minimum slack | all B0 arms, 2 of 3 HEAVY B4 arms | The arm's first foreground job is an outlier (47.8 to 55.2 ms against an arm p99 of 45 to 50 ms) despite the foreground's warm-up | B | Yes | Yes, as a caveat on the B4 against B0 minimum-slack comparison |
| 4.3 HEAVY B4 admitted nothing (11.2 percent predicted) | `heavy-b1/b2/b3-B4` | Every borrowed request reached the helper 1.9 to 16.4 ms after a foreground release (phase-locked schedule); the prediction used a uniform grid of admission instants | C (prediction method, informative) | Yes, 363 of 363 refusals | Yes: a schedule-alignment property, not a load or hardware effect |

**Headline verdicts.**

- `retry_gate` pair: a software recording-precision gap at a fixed threshold, not infrastructure and not a hardware limit. Attempt 1 never reached the Jetson; the band depends only on fixed settings and 1 to 2 ms of Pi software latency. No retry ran past its budget or the deadline.
- Three unobserved-send repeats: a rare, expected deadline-boundary race (class D). The three requests had ordinary service times, the hardware state recorded around every arm was unchanged, and service times stayed flat over the 4.6 h session.
- Hardware-limit question: no class E item was found in either run. What looked like a limit (MAIN B2 and B5 near their remote deadline) is the arithmetic of two serial helper services per burst pair against a 101 ms helper budget, made worse in MAIN by a longer helper service tail under the jittered foreground; the local fallback completed 34 of the 36 late or unobserved remote requests before their cutoff (2 finished 1.9 and 5.9 ms after it and were recorded `LATE_DEADLINE`, not committed).

## 1. The `retry_gate` failures of B5 under UNA and TMO

**Evidence.** `arms/e4-una-B5`, `e4-una-B5-a1`, `e4-tmo-B5`, `e4-tmo-B5-a1` in the held-out run (`pi.jsonl`, `check.json`); `src/requester_core.py` (`retry_fits`, `_remote_route`, `_placement`), `src/policy.py` (`RouteCostEstimator.remote_estimate`), `src/trace_check.py` (`_retry_fits`); runtime profile values in each arm's `config.json`. Re-running `python -m fleetmesh.policy_check` on the four attempts reproduces exactly the recorded violations (1, 2, 1 and 1 `retry_gate`, nothing else; `policy_violations` empty).

**The two numbers.** The requester's gate is `t + remote_attempt_estimate_ns < cutoff - reserve_dispatch(t)`, with the runtime profile's fixed 100 ms attempt estimate. The retry `placement` record logs `remote_estimate_ns` from the observation's initial route view (`obs.view`), not a value recomputed for the retry; with no OK reply in UNA or TMO the estimator source is `missing`, so the view holds 100 ms plus the 1 ms validation estimate, 101 ms, and the retry record carries `estimate_source` null. The checker requires the retry placement's `caller_wait_ns` to exceed its logged estimate, so it tests 101 ms where the gate used 100 ms. With an empty lane B5's reserve is 121 + 1 + 25 = 147 ms (logged `reserve_ns` 147 on all 958 retries), so the retry's wait is `C - 147 - t`.

**What the gate computed (MEASURED and DERIVED).** The gate's own instant is not logged. It lies after the attempt-1 `rpc_end` record and at or before the retry's time read `t_s`, which is recovered exactly as `t_s = cutoff - reserve_ns - caller_wait_ns` from the retry placement; the lane state is unchanged in between, so the wait the gate saw is bounded by the two:

| Request | Attempt | Offer | Initial wait (ms) | Attempt 1 (ms) | Pi time, initial placement to retry `t_s` (ms) | Logged retry wait (ms) | Wait the gate saw (ms) | Outcome |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `dd3b4b52` | `e4-una-B5` | 0 | 102.37 | 0.59 | 2.05 | 100.32 | 100.32 to 100.43 | local fallback committed 1.01 ms before the cutoff |
| `f4209757` | `e4-una-B5-a1` | 0 | 102.36 | 0.58 | 2.01 | 100.35 | 100.35 to 100.41 | local fallback, 1.03 ms before the cutoff |
| `69747b8a` | `e4-una-B5-a1` | 119 | 102.83 | 0.22 | 2.79 | 100.04 | 100.04 to 102.14 | `FALLBACK_INFEASIBLE` (lane busy with offer 118) |
| `49acee90` | `e4-tmo-B5` | 0 | 102.43 | 0.59 | 2.02 | 100.41 | 100.41 to 100.47 | local fallback, 0.26 ms before the cutoff |
| `309b60b3` | `e4-tmo-B5-a1` | 0 | 102.42 | 0.63 | 2.07 | 100.35 | 100.35 to 100.41 | local fallback, 14.56 ms before the cutoff |

Every flagged retry passed the gate legitimately (it saw more than 100 ms) and every logged wait is itself above 100 ms, so a placement that logged the gated 100 ms would have passed the checker in all five. The 1 ms difference between the gated and the logged estimate is therefore the cause in all five, `69747b8a` included. `69747b8a` adds a second, independent exactness gap: 2.10 ms passed between its attempt-1 `rpc_end` record and its retry's time read with no other trace event in between (an unlogged scheduler or interpreter pause on the Pi; the clock collector sampled 4.0 s before and 1.0 s after, so it was not that). The gate ran somewhere in that pause, so the trace cannot say whether it saw more or less than 101 ms. This corrects the earlier reading that the gate "ran 2.1 ms before the logged placement and saw about 102.2 ms" and that the 1 ms difference "does not explain that one": 102.14 ms is an upper bound at the start of the pause, not the gate's value. Aligning only the two estimates would not remove this second gap; logging the gate's own time, wait and estimate would.

Excerpt, `e4-una-B5-a1`, times from offer 119's release (Pi clock):

```text
+0.205  placement initial remote   reserve 147.0  caller_wait 102.828  remote_estimate 101.0
+0.419  rpc_start attempt 1        timeout 102.828
+0.860  rpc_end   attempt 1        UNAVAILABLE  rpc 0.220
        (no event on any thread for 2.10 ms)
+2.976  placement retry remote     reserve 147.0  caller_wait 100.042  remote_estimate 101.0
+3.168  rpc_start attempt 2        timeout 100.042
```

**How many retries land in the band, and why so few (MEASURED).** The four attempts made 958 retries (240, 240, 238, 240): 5 in (100, 101] ms, 570 in (101, 102], 383 in (102, 103], none at or below 100. The flagged five are exactly the band. A retry's wait is the initial wait (102.34 to 102.84 ms: 250 ms minus the 147 ms reserve minus 0.16 to 0.66 ms of offer handling) minus the Pi time from the initial placement to the retry's time read, which is about 0.8 ms in the median (attempt 1 failed fast: `UNAVAILABLE` after 0.17 to 0.66 ms of `rpc_ns`). Only a retry that lost 1.8 ms or more on the Pi drops into the band.

**The offer-0 start-up effect (MEASURED).** On offer 0 every step on the Pi was slower (in `e4-una-B5`: offer to placement 0.50 ms against about 0.12 ms later; placement to `rpc_start` 0.70 against about 0.21; `rpc_start` to `rpc_end` 1.18 against about 0.44), 2.01 to 2.07 ms in all, which put the offer-0 retry at 100.32 to 100.41 ms in all four attempts. This is first-use latency on the Pi requester (first route thread, first request built, first call on a channel that has never connected). It explains four of the five, and an unchanged third attempt would very likely be flagged on its offer 0 again (4 of 4 so far). The fifth is the single 2.1 ms pause among 958 retries.

**Does the same retry path pass elsewhere (MEASURED).** The held-out session made 3,130 retry placements; only these five were flagged.

- B1 reserves nothing: retry waits 247.4 to 249.1 ms (UNA, TMO) and 231.2 to 247.5 ms (DIS).
- seq-nano reserves the Nano estimate: 55 + 1 + 25 = 81 ms, retry waits 164.8 to 168.3 ms in UNA and TMO. In DIS, where attempt 1 ends after a reset (0.6 to 16.4 ms) and the reserve rises to 136 ms when the lane is busy, waits reach down to 101.18 ms, two of 240 inside (101, 102]: the exposure is not specific to B5; any policy with a fallback reserve can produce a retry wait in (100, 101].
- par-nano reserves nothing: 219.5 to 248.6 ms.
- E3 has no retry at all (no `UNAVAILABLE`), and the calibration run has no retry placement in any arm.
- Week 2 board scenarios: 7 retries with waits of 1,313 to 1,351 ms against the 1,500 ms deadline. Week 2 modes log the fixed estimate the gate uses (`estimate_source` `fixed`, 100 ms), so the checker's rule is exact there.
- The gate refuses when it should: `e4-dis-B5` has 120 `RETRY_NOT_FIT` placements (attempt 1 reset after 6.0 to 16.3 ms, leaving at most 86.4 to 96.5 ms), and `e4-tmo-B5` has one (offer 2 handled 3.9 ms late while offer 0's cold local fallback finished, initial wait 97.1 ms).

**Safety (MEASURED).** All 958 retries ended `DEADLINE_EXCEEDED` (library) 1.6 to 14.0 ms after their own deadline (`t_s` plus timeout), inside the 25 ms handoff allowance (preflight overshoot p99 3.1 ms, n 50), and 132.7 to 145.2 ms before the cutoff. No remote result was committed in any of the four attempts: all 481 commits came from the local lane, none at or after the cutoff (the retried requests that succeeded committed 0.26 to 43.2 ms before it), and every other checker rule passed. The thinnest margins (0.26, 1.01 and 1.03 ms) are offer 0's local fallback, whose first local inference was slow (see 4.1). Under UNA and TMO a remote retry cannot succeed, so the flagged retries changed no terminal outcome.

**Hardware dependence.** None on the Jetson: under UNA the Pi-local fault proxy refuses the connection and under TMO it blackholes it, so attempt 1 never reached the helper. The Pi enters only through 1 to 2 ms of requester software latency. The band is set by fixed values (250 ms deadline, 121 + 1 + 25 ms reserve, 100 ms attempt estimate, 1 ms validation): every B5 retry sits within 2.4 ms above the 100 ms gate by construction. A slower Pi would move more retries below 100 ms, where the gate refuses them (consistent and passed by the checker), or into the band. There is no hardware-limit mechanism.

**Verdict.** Class C: a recording-precision gap in policy arms (the placement logs the initial view's 101 ms estimate, not the gate's 100 ms, and not the gate's own instant). Not infrastructure, not a hardware limit, not a safety defect. What settles it: record the gate's own time, wait and estimate on the retry placement; with that record the checker compares like with like, and a rerun shows whether any retry is admitted against its own gate.

## 2. First-attempt unobserved sends in MAIN B2 and B5

**Evidence.** `arms/main-b1-B2`, `main-b2-B5`, `main-b3-B2` and their accepted `-a1` repeats, and every other E3 treatment attempt (`pi.jsonl`, `jetson.jsonl`, `foreground.jsonl`, `clock-*.jsonl`, `verification.json`); `src/rpc.py` (`Infer`, `_wait`), `src/helper_admission.py` (`check_send`), `src/trace_check.py` (`check_join`). Re-running `policy_check` reproduces the three recorded failures (one `unobserved_send` each, nothing else).

**Independent verification of the three (MEASURED).** All three are the second request of a burst pair (admitted with `pending` 1 and `active` 1), all three attempt 1:

| | `main-b1-B2` `082d640f` | `main-b2-B5` `6b277baf` | `main-b3-B2` `a850308b` |
| --- | --- | --- | --- |
| Offer, arm start (UTC) | 125, 13:26 | 203, 14:05 | 77, 16:22 |
| Pi remote timeout (ms) | 102.83 | 102.84 | 102.79 |
| Helper budget `w - entry` (ms) | 102.02 | 100.59 | 101.01 |
| Helper queue wait / service (ms) | 55.24 / 45.02 | 50.72 / 46.86 | 46.35 / 53.03 |
| Work completed before `w` (ms) | 0.38 | 1.38 | 0.31 |
| Send check before `w` (ms) | 0.19 | 1.18 | 0.08 |
| `waiter_end` (`sent_ok`) against `w` (ms) | 0.34 after | 0.13 before | 0.72 after |
| Pi `rpc_end` | `DEADLINE_EXCEEDED` (library), `rpc_ns` 104.50 | same, 104.87 | same, 105.45 |
| Local Tiny fallback commit before the cutoff (ms) | 40.34 | 38.65 | 39.05 |

The recorded explanation holds for all three: send check 0.08 to 1.18 ms before the waiter deadline, `waiter_end` 0.13 ms before to 0.72 ms after it, the Pi's library timeout reported 1.7 to 2.7 ms after the nominal timeout, local fallback won. No `CANCELLED`, no requester cancel, joins complete. The service times are ordinary (MAIN B2 and B5 helper service p50 about 42 ms, p90 about 56 ms); the queue wait is the first request's ordinary service.

**Where the two deadlines sit (ESTIMATE).** The helper's waiter deadline is its handler entry plus the gRPC time remaining, so it lies after the Pi's own client deadline by the request's transit to the handler. Mapping each node's monotonic clock to its chrony-disciplined wall clock through the arm's 5 s clock samples (per-arm error about 1 ms, bounded by the clock rule) places the three unobserved send checks 0.0 to 1.9 ms after the Pi's client deadline, and the observed near-boundary sends between 1.4 ms before and 1.2 ms after it. The Pi's library also delivered some OK replies with `rpc_ns` up to 2.4 ms above the timeout, so its effective edge is not sharp. The estimate is consistent with the race and cannot decide individual requests.

**How common near-boundary replies are (MEASURED; all 57 E3 treatment attempts, accepted and failed first attempts).** "Sends" are helper `sent_ok` whose send check fell within 2 ms (and 1.2 ms) before the waiter deadline `w`. "Late" are helper waiters that ended `deadline` or `expired` after the helper's first inference (excluding the start-of-arm window of 4.1). "Min slack" is the smallest `w` minus physical completion in that warm phase.

| Condition | Policy | Attempts | Offers | Helper accepts | Sends within 2 ms (1.2 ms) | Unobserved | Late | Min slack (ms) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| MAIN | B1 | 3 | 720 | 720 | 0 (0) | 0 | 0 | 140.1 |
| MAIN | B2 | 5 | 1,200 | 1,196 | 12 (5) | 2 | 17 | -16.2 |
| MAIN | B3-A100 | 3 | 720 | 88 | 0 (0) | 0 | 0 | 29.9 |
| MAIN | B3-A200 | 3 | 720 | 237 | 0 (0) | 0 | 0 | 4.3 |
| MAIN | B3-A400 | 3 | 720 | 534 | 4 (2) | 0 | 7 | -3.9 |
| MAIN | B4 | 3 | 720 | 189 | 0 (0) | 0 | 0 | 9.5 |
| MAIN | B4-onnx | 3 | 720 | 344 | 0 (0) | 0 | 6 | -6.5 |
| MAIN | B5 | 4 | 960 | 957 | 5 (3) | 1 | 16 | -12.3 |
| HEAVY | B1 | 3 | 720 | 720 | 0 (0) | 0 | 0 | 153.4 |
| HEAVY | B2 | 3 | 720 | 720 | 0 (0) | 0 | 0 | 6.7 |
| HEAVY | B3-A100 | 3 | 720 | 92 | 0 (0) | 0 | 0 | 37.3 |
| HEAVY | B3-A200 | 3 | 720 | 228 | 0 (0) | 0 | 0 | 13.1 |
| HEAVY | B3-A400 | 3 | 720 | 545 | 0 (0) | 0 | 1 | -3.6 |
| HEAVY | B4 | 3 | 720 | 0 | 0 (0) | 0 | 0 | |
| HEAVY | B4-onnx | 3 | 720 | 353 | 0 (0) | 0 | 0 | 35.9 |
| HEAVY | B5 | 3 | 720 | 720 | 0 (0) | 0 | 0 | 7.8 |

Across E3, 21 helper replies were sent within 2 ms before their waiter deadline, all in MAIN, and 3 of them were not observed by the Pi; all 3 were within 1.2 ms (10 sends were). The remote timeout of 102.7 to 102.8 ms is shared by every policy with a fallback reserve (B2, B3, B4, B5), not only B2 and B5. What distinguishes B2 and B5 is that they send both requests of each burst pair to the single helper worker, so the second waits for the first (queue wait p50 39 ms) and its helper time is two services long. B3 and B4 admit fewer requests and rarely queue a pair (queue wait p50 about 1 ms), except B3-A400, which admits 77 percent and showed four boundary sends (all observed). B1's 249.8 ms timeout leaves 140 ms or more of slack. In the nine MAIN B2 and B5 attempts, 2,083 helper requests arrived after the helper's first inference: 2,050 were sent, 27 ended at their waiter deadline and 6 expired (33 late, 1.6 percent). The Pi's local fallback completed 31 of the 33 late ones 5.7 to 41.7 ms before the cutoff; for the other 2 (`main-b3-B2` offer 43, `main-b2-B5-a1` offer 47) the local Tiny inference took 145.7 and 149.4 ms against its 121 ms estimate and finished 1.9 and 5.9 ms after the cutoff, recorded `LATE_DEADLINE` and not committed. In the six HEAVY B2 and B5 attempts all 1,392 were sent and none came within 6.7 ms of its deadline.

**Why MAIN and never HEAVY (MEASURED, except where marked).**

| B2 and B5, warm phase | MAIN | HEAVY |
| --- | --- | --- |
| Second-of-pair helper time, entry to completion: p50 / p99 / max (ms) | 81.2 to 81.4 / 103.4 to 104.9 / 113.7 to 116.8 | 80.8 to 80.9 / 90.2 to 91.8 / 92.7 to 93.7 |
| Helper service p99 per arm (ms) | 61.9 to 68.6 | 53.4 to 56.5 |
| Helper ONNX p99 per arm (ms) | 41.0 to 46.2 | 35.5 to 37.1 |
| Requests reaching the helper while a foreground job runs | 835 of 2,083 (40 percent), at any phase (0.1 to 133.5 ms after a release) | 1,392 of 1,392, always 1.9 to 18.3 ms after a release |
| Foreground job service without borrowed work, control arms p50 / p99 (ms) | 43.1 to 44.7 / 49.0 to 49.4 | 32.6 to 33.2 / 44.2 to 45.9 |

In HEAVY the 250 ms burst period is a multiple of the 50 ms steady foreground period and both start from the same anchor, so every pair meets the foreground at the same phase and the second request's helper time is bounded (at most 93.7 ms against a budget of about 101 ms). In MAIN (100 ms period, 40 ms jitter) the overlap varies; in the near-boundary cases a foreground job overlapped the first request's service (overlap during the queue wait up to 64 ms), the second request's own service (up to 66 ms, with ONNX time up to 47 ms), or both, and the MAIN helper ONNX tail is longer than HEAVY's (table). The foreground job itself also runs about 11 ms slower in MAIN than in HEAVY with no borrowed work at all, although HEAVY releases twice as many jobs. HYPOTHESIS, untested: GPU or memory clock scaling holds higher clocks under the denser HEAVY load; no clock, load or temperature trace was taken.

**Hardware state.** Recorded (MEASURED): Jetson power mode `25W` and both boot IDs read before and after every arm, unchanged in all 135 arm records (`verification.json`: no disruption, no mismatch); Pi `get_throttled` `0x0` at the session preflight. Not recorded: temperatures, CPU, GPU or memory clocks, GPU load, Jetson throttle state, and the Pi's throttle flags after the preflight. Indirect (MEASURED): no drift over the 4.6 h session. MAIN B2 and B5 helper service p50 was 41.3 to 42.5 ms in every arm from 13:18 to 16:39 UTC; HEAVY B1 43.7, 43.7 and 43.4 ms at 13:32, 15:02 and 17:23; the Pi's local service p50 in the B0 arms 102.9 to 104.2 ms from 13:22 to 17:07; foreground control p50 within about 1 ms per condition throughout. The three events fell early, mid and late in the session (13:26, 14:05, 16:22 UTC). Nothing in the record points to throttling or a degrading device.

**Incidence (DERIVED).** MAIN B2 and B5: 3 unobserved sends in 2,160 offers, 1.4 per 1000 offers (exact Poisson 95 percent interval 0.3 to 4.1), so an expected 0.33 per 240-offer arm and a probability of about 0.28 that a given arm shows at least one (interval about 0.07 to 0.62; observed 3 of 9). HEAVY B2 and B5: 0 in 1,440 offers, which cannot exclude a rate up to about 2.6 per 1000. All E3 attempts: 3 in 13,680 offers, 0.22 per 1000. One session, three events: these are orders of magnitude, not estimates to quote with precision.

**Verdict.** Class D: a rare, expected race inherent to the protocol when the remote timeout sits on the helper's service-time tail. The helper's send check is correct against its own deadline (`t < w`); its deadline lies a transit time after the Pi's, so a reply sent in roughly the last 1 to 2 ms can lose to the Pi's timeout. Not class E: the requests had ordinary service times, no recorded hardware state changed, and the three unobserved requests were completed by the local fallback 38.6 to 40.3 ms before their cutoff. The operating point is thin (1.6 percent of warm MAIN B2 and B5 helper requests ended past the helper deadline, and 2 of those 33 then also missed the cutoff locally because the Pi's own inference ran long), and that margin depends on helper speed under foreground interference, but the system degraded as designed: no result was committed after its cutoff, and the fallback recovered nearly every late request.

**What would settle the remaining doubt.** (1) Log on the helper whether the reply was actually written and the server's own deadline state at that moment (for example the `time_remaining()` reading at the send and the call's final status in the done callback), to separate "sent but arrived late" from "never written because the server call had already expired". (2) A sub-0.1 ms common timeline (PTP or hardware timestamps) to place the Pi's client deadline on the helper's clock. (3) A targeted board test that places the helper's completion at fixed margins of 0 to 3 ms before `w` over many trials, measuring the unobserved fraction against the margin (the race window). (4) More MAIN B2 and B5 arms for a tighter rate. (5) A GPU, memory-clock and temperature trace during the arms to test the clock-scaling hypothesis for the MAIN tail.

## 3. Calibration-run repeats, exclusions and failed starts

### 3.1 `b2-b0`: management ssh timeout (class A)

`driver.log` shows two "Timeout, server ... not responding" lines, naming the Pi's hotspot (Wi-Fi) address, then `[b2-b0] failed`; `state.json` records "requester exited with 255 (Pi ssh timeout)". Exit status 255 is the ssh client's own error status, so the driver's management session ended, not the requester. The first attempt's traces are complete (MEASURED): Pi `run_end` `completed`, 240 offers, 240 `SUCCESS`, 240 local dispatches; Jetson and foreground `run_end` `completed`, foreground 303 of 303 on time; clock samples every 5.0 s on both nodes from 04:25:00 to 04:26:46 UTC with unchanged boot IDs; the checker passes. B0 is local only, so the arm carried no requester traffic on the wired data path at all; the preflight link profile shows the wired link and the hotspot Wi-Fi as separate interfaces, and the requester always targets the helper over the wired link. The journal reading recorded in `docs/week3-board-results.md` lists hotspot reassociations at 04:15:18 and 05:29:16 UTC only, and no journal extract for 04:25 is kept under `runs/`, so the outage left no reassociation record; the cause is the management Wi-Fi path, below the level any retained record resolves. The exclusion and the passing repeat `b2-b0-a1` stand. Not a finding.

### 3.2 `b2-b4-rep2-control`: clock-collector gap (class B)

`driver.log` ends with `[b2-b4-rep2-control] running` and exit 127 (driver stopped); `driver-resume.log` shows the same arm `rejected`, and `state.json` records "clock rule: clock bound 66 ms exceeds 5 ms". The resumed arm's `clock-pi.jsonl` and `clock-jetson.jsonl` hold 29 samples from 05:09:00 to 05:39:36 UTC with a 1,701 s gap (MEASURED): the stopped attempt's samples and the resumed attempt's samples in one file, because the resumed attempt reused the arm directory. The drift-based bound over that gap is 65 ms (`clock-bound.json`, `total_s` 0.0652), so the rule rejected the arm as designed. The stopped attempt is kept as `b2-b4-rep2-control-INTERRUPTED-driver-killed` (configuration files only). The repeat `-a1` has 21 samples, a 5.0 s worst gap and a 0.75 ms bound. Not a finding; no data defect.

### 3.3 par-nano, four attempts (class C, informative)

Accounting (MEASURED, as recorded in `docs/week3-board-results.md` and reproduced here): unobserved sends 33, 30, 20 and 41; withdrawn attempts (`rpc_end` `CANCELLED` with `requester_cancelled`) 87, 92, 75 and 92; every unobserved send is a reply the helper had already sent for an attempt withdrawn after the local Nano won (unexplained 0 in all four); only OK and `CANCELLED` statuses; the helper completed 81, 86, 69 and 86 withdrawn requests whose results were discarded. The checker's default expectation of 0 comes from the sequential Week 2 rule and the board scenario file set none for parallel arms. Re-checking the four retained traces with the prospective rule `withdrawn_after_local_win` as a diagnostic (output not kept under `runs/`) explains 33 of 33, 30 of 30, 20 of 20 and 41 of 41; the four attempts stay excluded and nothing is reclassified. The rule was then applied prospectively to new, separately labelled E4 arms and passed first time on every one: `e4-nom-par-nano-wr` 38 of 38 explained (109 withdrawn), `e4-ovl-par-nano-wr` 17 of 17 (56 withdrawn), 0 unobserved in UNA, TMO, EXP and DIS. Informative for the report as the cost of parallel execution: the helper's reply to a withdrawn attempt is already on the wire, and its work is wasted.

### 3.4 Invalid clock-gap run (class A)

`week3-board-885595b-20261129T034733Z-INVALID-clock-gap`: the Jetson's wall clock read about 5,478 s after the Unix epoch while the Pi's read 29 Nov 2026; the Pi's chrony tracking against the Jetson reported a system-time offset of -1,795,724,928 s (56.9 years) in the arm's clock samples (MEASURED). The Jetson has no battery-backed clock and had no time source at boot. B01 passed; the 20 arms after it failed in 39 attempts (the foreground never reached its start anchor). Fixed by setting the Jetson clock once to UTC, stepping the Pi to it, and the preflight wall-offset check (`70dcccd`). Setup, not a finding.

### 3.5 Driver bugs and failed starts (class B; class A for the ssh client)

| Attempt (log) | What happened | Fix |
| --- | --- | --- |
| `...T033823Z-crash-proxy-keyerror` | Preflight died with `KeyError: 'proxy'`: the board environment had no proxy port | `aa5cc02` |
| `...T033937Z-aborted-b01-driver-bug` | B01 exited 1 within about a second, twice: the acceptance driver refuses a deployment outside its runs directory | `761839a` |
| `...T034637Z-preflight-exit3-ssh-not-run` | Every preflight fact empty (no stamp, versions, power mode, throttle flag or chrony reference): the board commands never ran; later logs show the Windows OpenSSH client in use | workstation ssh client setup (A) |
| (before the first attempt) | Preflight compared the Pi's chrony reference with the Jetson's local reference, so every board run would exit 3 | `7900104` |
| resume | A failed preflight on resume overwrote `state.json` (kept as `state-overwritten-by-failed-resume-preflight.json`), and the probe reused a closed wire run ID | `135515e` |
| extra attempts | Opt-in `--extra-attempt ARM` naming `-a2`, then `-aN` (a feature, not a bug; no checker, policy or expectation change) | `e37071f`, `588f1d9` |

None is a finding.

### 3.6 Wi-Fi dropouts (class A)

The ssh-flake attempt (`...T041223Z-ssh-bind-flake`) logged five "client_loop: send disconnect: Connection reset" lines, and `b2-b4` failed on a bind error on the workstation's hotspot interface and an ssh connect failure; the recorded journal reading has an 11 s reassociation at 04:15:18 UTC inside that attempt. The second reassociation (05:29:16) came after the driver was stopped, and the `b2-b0` timeout is 3.1. All three affect only the management path; no accepted arm overlapped one, and the held-out session had no ssh failure. Not a finding.

## 4. Other accepted arms that need a diagnosis

### 4.1 Start-of-arm request losses: the helper's first inference (class B)

In every helper-using policy arm the helper's first inference took 747.9 to 807.5 ms (45 accepted E3 arms; ONNX part 727.4 to 783.4 ms) against a warm per-arm p50 of 41.3 to 51.0 ms (MEASURED). The policy-arm driver starts a new helper process per arm without a warm-up inference (`src/policy_runs.py` `helper_argv` passes no `--warmup` or `--warmup-dataset`), unlike the Week 2 acceptance helper (`--warmup 3`) and the foreground (`--warmup 3`); in the same session the warmed acceptance helpers (B-0 and E4-W scenarios) served their first request in 42.3 to 50.1 ms. The Pi requester also starts cold: its first local inference took 126 to 158 ms against a B0 median of 103 to 104 ms.

Of the 129 requests the 54 accepted E3 treatment arms did not complete, 124 were released before the helper's first inference ended plus one 250 ms deadline (about the first 1.0 s; 1.3 s for HEAVY B4-onnx, 2.0 s for MAIN B4-onnx and 2.8 s for MAIN B4, whose first admitted request comes later; that window also holds MAIN B4's offer-1 losses, below); 3 more are HEAVY B4's offer 1 (below); 2 came later in the arm (`main-b2-B3-A100` offer 75, `main-b2-B5-a1` offer 47). B1 lost exactly offers 0 to 5 in all six arms (`REMOTE_FAILED`) and nothing after; that is its whole -2.50 pp against B0. B2 and B5 typically lost offers 1, 3 and 5 (`FALLBACK_INFEASIBLE`). Every B4 arm in both conditions lost offer 1: its first two refusal round trips took 21.9 to 34.3 ms against a steady p50 of 4.9 to 5.4 ms, so offer 1's fallback recheck found the lane busy with offer 0 and needed 243 ms that no longer fit. The calibration run shows the same pattern (helper first inference 745 to 781 ms; every lost request of the B-1 smoke arms inside the window), and so does E4 (first inference 755 to 780 ms; the `LATE_DEADLINE` at offer 0 of `e4-una-seq-nano` and `e4-tmo-seq-nano` follows a cold Nano inference of 79 to 80 ms against a median of 52 ms).

Consequence for the report: B0 completed every offer and the borrowing arms lost almost nothing after the first second, so the E3 useful-rate deficits against B0 (0.4 to 2.5 pp) are a start-up transient of this harness, not a steady-state cost of borrowing. The foreground tail and slack results are not affected: the foreground job with the minimum slack falls inside the first-inference window in 2 of 54 treatment arms, and excluding that window changes no arm's p99 by more than 3.1 ms. The frozen analysis counts every offer and stands as recorded.

### 4.2 The first foreground job sets the B0 and B4 minimum slack (class B)

In every B0 arm and B0 control, and in two of the three HEAVY B4 arms, the minimum foreground slack is the arm's first foreground job (index 0, response 47.8 to 55.2 ms against an arm p99 of 45 to 50 ms), despite the foreground's three-call warm-up (MEASURED). In every other policy arm (B1, B2, B3, B5, B4-onnx, and MAIN B4) the minimum-slack job is later in the arm. So the B4 against B0 minimum-slack comparison rests on B0's first job in every block, and on HEAVY B4's first job in blocks 1 and 2: HEAVY B4 +3.7 ms (+2.6 to +5.1, separated above B0) and MAIN B4 +0.5 ms (not separated). Post hoc, excluding job 0 from both arms of each block, B4 is below B0 in every block of both conditions (MAIN -4.0, -0.2, -2.3 ms; HEAVY -0.1, -0.9, -2.2 ms), and the simple arms' slack losses grow (for example HEAVY B1 from a mean of -3.0 to -10.2 ms). This does not change the recorded analysis; it means the B4 against B0 slack difference is within a few milliseconds either way and should not be read as B4 adding slack. The p99 comparisons are unaffected (one job is below the p99 rank).

### 4.3 HEAVY B4 admitted nothing against 11.2 percent predicted (class C, informative)

In all three HEAVY blocks every B4 helper decision arrived 1.9 to 16.4 ms after a foreground release (117 of 121 per block within 5 ms) while that foreground job was still running (363 of 363), and the guard refused all 363 with `FOREGROUND_RISK`, missing the running job's deadline on its serial timeline by 11.7 to 20.6 ms (p50 13.0 ms) (MEASURED). The cause is the schedule: the 250 ms burst period is a multiple of the 50 ms steady foreground period and both start from the same anchor, so borrowed requests always meet a just-released foreground job, and with E4 57 + M4 5 ms ahead of a 47 ms foreground estimate inside a 100 ms deadline there is no room. The prediction replayed the real guard over a uniform 1 ms grid of admission instants (`docs/week3-heldout-freeze.md` section 4), which cannot represent this phase lock. In MAIN (jittered period) decisions spread over 0 to 124 ms after a release and B4 admitted 35 to 36 percent of them: all 189 admissions came 38 to 110 ms after a release, 186 of them with the foreground job already finished. The HEAVY B4 result is a property of the phase-locked schedule, not of the HEAVY load level or the hardware; a HEAVY schedule with a different offset or period would give a different admission share.

## 5. Findings for the report

Each is MEASURED on one hardware pair (Raspberry Pi 5 requester, Jetson Orin Nano helper at 25 W, wired link), one held-out session of 4.6 h, one repeat per arm, three blocks; no significance claims.

1. **Deadline-boundary race (class D).** "In the held-out MAIN condition, the remote-first B2 and B5 arms sent both requests of each burst pair to the single helper worker, so the second request's helper time was two services long (p50 81 ms, p99 103 to 105 ms) against a remote timeout of 102.8 ms. Of the 2,083 helper requests in these arms after the helper's first inference, 33 (1.6 percent) ended past the helper's deadline, and 3 replies sent within 1.2 ms of it were not observed by the Pi; the Pi's local fallback completed 34 of these 36 requests before the cutoff (the three unobserved ones 38.6 to 40.3 ms before it), and 2 finished just after it and were recorded late, never committed. The unobserved replies occurred at about 1.4 per 1000 offers (3 in 2,160; exact Poisson 95 percent interval 0.3 to 4.1) and failed 3 of 9 attempts under a zero-tolerance check. HEAVY showed none (0 in 1,440 offers; closest completion 6.7 ms before the deadline). The pattern is consistent with a race between the helper's last-moment send and the Pi's client timeout; it is supported by the traces, not proven, and the recorded hardware state showed no change."
2. **Start-of-arm transient (class B, measurement caveat).** "Each policy arm started a new helper process without a warm-up inference; its first inference took 748 to 808 ms (warm median 41 to 51 ms). 127 of the 129 requests not completed in the 54 accepted E3 treatment arms were at the start of the arm, so the useful-rate deficits of the borrowing arms against B0 (0.4 to 2.5 pp; B1's -2.5 pp is exactly offers 0 to 5 of every arm) measure this start-up transient, not a steady-state cost. The foreground tail and slack effects are not driven by it."
3. **Minimum-slack caveat (class B).** "The minimum foreground slack of every B0 arm, and of two of three HEAVY B4 arms, is set by the arm's first foreground job, so the B4 against B0 slack differences (+0.5 ms MAIN, +3.7 ms HEAVY) rest on that one job. Post hoc, without that job, B4 is 0.1 to 4.0 ms below B0 in every block, so B4's minimum slack is about equal to or slightly below B0's, not above it."
4. **HEAVY B4 admission (class C, informative).** "HEAVY B4 admitted no borrowed work because the 250 ms burst period is a multiple of the 50 ms steady foreground period: every borrowed request reached the helper 2 to 16 ms after a foreground release, while that job was still running, and the guard's serial timeline missed the job's deadline by 12 to 21 ms. The 11.2 percent prediction assumed uniformly spread arrival instants. The result reflects schedule alignment, not the HEAVY load level."
5. **Parallel variant cost (class C, informative).** "Parallel local Nano plus remote Tiny execution sends helper replies that the requester has already withdrawn after the local result won: 20 to 41 per 240 offers in four calibration attempts and 38 (no fault) and 17 (overload) in the held-out fault arms, every one explained by a withdrawal; the helper's work for those requests is wasted by design."
6. **Verification note (class C).** "The trace checker flagged 5 of 958 retries in the B5 unavailability and timeout fault arms because the retry record logs a 101 ms estimate while the gate uses 100 ms; every flagged retry was admitted correctly by its own gate, no retry ran past its deadline, and no unsafe commit occurred. The two cells stay excluded."
7. **Foreground speed by schedule (observation).** "Without borrowed work, the Jetson foreground job took longer in MAIN (control p50 43 to 45 ms) than in HEAVY (33 ms), although HEAVY releases twice as many jobs; the cause is not established (GPU clock scaling is a plausible, untested explanation)."
8. **No hardware limit observed.** "No run showed a hardware limit where the system starts to fail: helper, Pi and foreground service times were flat over the 4.6 h session, power mode and boot IDs were unchanged around all 135 arms, no result was committed after its cutoff, and the local fallback recovered nearly every late remote request. Temperatures, clocks and throttle state during the arms were not recorded, so a thermal effect below the resolution of the service-time record cannot be excluded."

## Known erratum: chance rate printed by the report tool

The caveat printed by `src/heldout_report.py` ("About 4 of 40 comparisons will separate by chance with 3 blocks") repeats the figure for a 3-against-3 range separation (p = 0.1). The same-sign rule actually used separates by chance with probability 1/4, about 10 of 40 comparisons, as the preamble of the held-out results states. The stored analysis output `week3-heldout-analysis-20261129T172922Z` is evidence and stays as written; the printed text is to be corrected in the tool (issue #8).

## Method

All numbers come from the retained JSONL traces with these fields. Retry wait: the retry `placement` record's `caller_wait_ns`; `t_s = cutoff_ns - reserve_ns - caller_wait_ns`; the gate's window is from the attempt-1 `rpc_end` `monotonic_ns` to `t_s`. Helper boundary: `waiter_end.waiter_deadline_ns - send_check_ns`, and `waiter_deadline_ns - work_end.physical_done_ns`, joined to the Pi `rpc_end` by request ID and attempt number. Helper first inference: the first `work_end` of the helper trace. Start-of-arm window: offers released before the first helper inference's completion plus 250 ms (release offsets from the Pi `offer.release_ns`, durations from the helper). Foreground: `foreground_terminal.response_ns`, slack as `deadline_ns` minus the terminal's `monotonic_ns`. Phase against the foreground: helper `admission.entry_ns` against the latest `foreground_release.monotonic_ns` (same Jetson clock). Checker verdicts were re-run with `python -m fleetmesh.policy_check` against the retained traces; outputs were written outside `runs/` and change no record.
