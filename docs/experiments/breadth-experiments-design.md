# Breadth and stress experiments (D3 to D5): design outline

**Status: PLANNED, design outline approved 2026-11-30 (decisions in section 20). Nothing here has run.** Each phase below becomes its own pre-registered freeze document and design folder (in the style of the [held-out freeze](../week3-heldout-freeze.md)) before its first arm; a change after that first arm is labelled post hoc. Values marked PREDICTION are written down now so that the data can test them; values marked DERIVED are computed from MEASURED runs named beside them.

The reference for every comparison is the D2 operating point (frozen held-out design rev 3): offered 8/s as bursts of two 10 ms apart every 250 ms, requester deadline and freshness 250 ms, direct wired link, Jetson 25 W with CUDA, foreground MAIN (100 ms period, 40 ms jitter, 100 ms deadline, in-flight cap 2), 30 s arms. D3 re-measures it with warm processes.

## 1. Questions

1. **Where does offloading start to pay for the requester**, for each policy, and by how much? In D2 it never did: B0 completed every offer.
2. **Where does lending start to hurt the lender**: at which load, requester deadline, network condition and foreground intensity do the 0.00 pp foreground misses on the Jetson become real misses, how many, and with which policy first?
3. **How does each policy fail** (lost requests, wasted helper work, losing work, refusals, fallbacks, late results) and **can the failure be avoided** with a changed setting or a variant?
4. **What happens to a borrower without a fallback** (B1) compared with a borrower that has one (B5), under faults, at tight deadlines and when the lender protects itself?
5. **How much of D2 was the cold start?** (D3.)

## 2. Measured capacities used to place levels

| Quantity | Value | Source |
| --- | --- | --- |
| Pi local Tiny service (4 threads) p50 / p95 / p99 | 103.7 / 107.0 / 120.6 ms; runtime local estimate 121 ms | `week1-cpu-warm-c0c22b3-20261126T205636Z` |
| Pi local Tiny service in the held-out B0 arms, p50 | 102.9 to 104.2 ms | D2, [diagnosis](../week3-findings-diagnosis.md) section 2 |
| Pi local Nano service (4 threads) p50 / p99 | 50.9 / 54.7 ms; Nano estimate 55 ms | `week1-cpu-warm-...205636Z` |
| Jetson CUDA Tiny service p50 / p99 (busy, host-local) | 24.8 / 30.4 ms | `week1-jetson-accel-3fea0df-20261126T212015Z` |
| Helper worker time p50 against offered load | 47 ms at 4/s, 31 ms at 24/s, 26.6 ms at 62.5/s (GPU clocks idle between sparse requests) | `week1-load-pilot-20261126T214615Z` |
| Helper worker time p99 at 8/s | 56.03 ms (the B3 and B4 borrowed estimate, 57 ms) | same, freeze section 3 |
| Helper service p50 in held-out arms (warm phase) | 41.3 to 51.0 ms per arm | D2, diagnosis section 4.1 |
| Second request of a burst pair, helper entry to completion, B2 and B5 | MAIN p50 81 ms, p99 103 to 105 ms; HEAVY p99 90 to 92 ms | D2, diagnosis section 2 |
| Pi-observed borrowed latency at 8/s (no pairs) p50 / p95 / p99 | 47 to 48 / 64 to 66 / 67 to 72 ms | `week1-paired-c0c22b3-20261126T235708Z` |
| Fastest measured borrowed latency p50 | 35.3 ms at 23.81/s offered (Week 1 helper, sweep table; 38.9 ms at 20/s) | `week1-load-pilot-20261126T214615Z`, [performance profiling](../performance-profiling.md) |
| Load knee | between 16 and 20 offered/s, with the Week 1 helper, which had no waiting room and refused whatever arrived while busy | same |
| Current runtime helper | 1 worker, max pending 25, ingress 52: it queues instead of refusing, and expires queued work at the queue head | freeze section 3 |
| Request size | mean 154 KB, p50 about 142 KB | `week1-constrained-c0c22b3-20261127T010554Z` |
| Constrained link (10 Mbit/s, +20 ms, Pi egress) | completed throughput ceiling about 3.9/s; success 88 percent at 4/s, 24 percent at 16/s; the gap to the payload arithmetic is unexplained | same |
| Foreground whole-job service p99 | 46.22 ms (50 ms steady), 55.42 ms (100 ms variable, Week 1 pooled); 49.17 and 45.42 ms on the current foreground process (MAIN, HEAVY) | freeze section 4 |
| Foreground ONNX-only p99 | 28.73 to 29.10 ms | freeze section 4 |
| Foreground control response, held-out p50 / p99 | MAIN 43.1 to 44.7 / 49.0 to 49.4 ms; HEAVY 32.6 to 33.2 / 44.2 to 45.9 ms | D2, diagnosis section 2 |
| Foreground minimum slack (100 ms deadline), held-out | B0 47.4 (MAIN), 46.2 (HEAVY); always-borrow arms 32.2 to 33.9 (MAIN) | [held-out results](../week3-heldout-results.md) section 3.5 |
| p99 delta against own control, held-out MAIN | B1, B2, B5 +13.5 to +13.9 ms; B3-A200, A400, B4-onnx +11.1 to +11.9; B3-A100 +6.3; B4 +0.35; B0 about 0 | same |
| Requester reserve rule (code) | the reserve is `local_reserve + handoff` = 121 + 1 + 25 = 147 ms with an idle lane, and **0 when the local fallback cannot fit** (`requester_core.reserve_dispatch`); the fallback fits iff `t + local_reserve < C`, which is 122 ms with an idle lane and 243 ms with one request in it | `src/requester_core.py`, architecture section on the local lane |
| Arm cost | 1.98 min per 30 s arm (calibration median), about 2.1 min including preflights (held-out session) | freeze section 8, D2 |

## 3. Feasibility map and pre-registered predictions

Everything in this section is PREDICTION or DERIVED from the table above. It places the ladder levels and is recorded in each phase's freeze before the data exists. A prediction that fails is a result, not a reason to change the design.

### 3.1 Requester deadline D (8/s in pairs, MAIN foreground, wired, warm)

| D band | Mechanism | Predicted behaviour |
| --- | --- | --- |
| D at least about 235 ms | Both routes fit for both requests of a pair (B0's second request waits for the first: response p50 about 198 ms, p99 about 232 ms, DERIVED as two local services minus the 10 ms gap) | As D3: B0 near complete; borrowing cannot gain |
| about 200 to 235 ms | B0 loses the tail of second-of-pair requests | First band where borrowing can gain over B0 |
| about 147 to 200 ms (**reserve band**) | Fallback policies keep 147 ms for the fallback, so the remote timeout is about D minus 147 ms (53 ms at 200, 28 at 175, 3 at 150) against a first-of-pair remote latency p50 of about 47 to 52 ms and a second-of-pair helper time p50 of 81 ms | B5 attempts mostly time out and waste helper work, then fall back; B3 and B4 screen the remote route out; B2 (no cutoff screen) picks by estimate; **B1, which reserves nothing, outperforms every fallback policy in this band** |
| about 122 to 147 ms | With an idle lane the caller wait is at most zero, so the first request of a pair cannot go remote; the second finds the lane busy (243 ms), so its fallback cannot fit, its reserve is 0 and it goes remote with the whole budget | Fallback policies route the first request local and the second remote |
| at most 122 ms | The local fallback never fits, the reserve is 0, and B2 to B5 behave like B1 subject to their screens; B0 loses everything below about 110 to 125 ms | B0 collapses; remote-capable policies carry the requester |
| about 60 to 80 ms | First-of-pair remote requests mostly fit; the second of a pair waits for the first at the single helper worker (helper time p50 81 ms) | Second-of-pair requests fit about half the time at 80 ms and rarely at 60 ms, so the useful rate approaches one half from above as D falls, for every policy |
| at most about 101 ms, including the 100, 80, 60, 50 and 40 ms levels | **The 100 ms remote-attempt floor.** The remote attempt estimate is the configured 100 ms until the reply tracker holds fresh remote replies (`src/policy.py`, `RouteCostEstimator.remote_estimate`; `RouteView.remote_screen` passes only when `t + estimate < cutoff - reserve`; the retry gate uses the same estimate). B3 and B4 screen the remote route out whenever the deadline is about 101 ms or less, so they send nothing remote, the tracker stays empty and the estimate never falls below 100 ms; B5 never retries at these levels. B2 has no cutoff screen, sends remotely and so learns | PREDICTION: B3 and B4 timely useful rate 0 with every offer ending `NO_FEASIBLE_ROUTE` at the 100, 80, 60, 50 and 40 ms levels, whatever the helper could deliver. Policy differences at these levels measure this setting, not the policies. See the decision pending below |
| 40 to 50 ms | Below the measured remote latency at 8/s (p50 47 to 52 ms); the fastest p50 measured anywhere was 35.3 ms at 23.81/s offered | Timely useful near zero for every policy at 40 ms. The questions there are graceful failure (fast `NO_FEASIBLE_ROUTE`, wasted helper work, losing work) and whether heavier load, which keeps GPU clocks high, is faster (grid G1). F.2 (TensorRT) and F.3 (MAXN) test whether the floor moves. |

**Decision (2026-11-30): the 100 ms floor at the tight levels.** Options: (a) keep the floor, which measures the shipped behaviour; (b) derive the remote attempt estimate per level without the floor (nearest-rank p99 of the B1 round trips at that deadline, with no 100 ms minimum), a labelled variant that shows what the policies could do at 100 ms and below. Decision: run both as separately labelled arms at the 100, 80, 60, 50 and 40 ms levels (policy arms B3, B4 and B5 only for the variant; B0, B1 and B2 are unaffected by the floor), report the shipped-behaviour arms as the primary result and the variant as a labelled secondary one. Phase 0 derives the per-level estimate for (b) from B1 arms, which send remotely regardless of the screen. The rule in section 7 for the remote attempt estimate is then stated per variant.

### 3.2 Offered load (D 250 ms, MAIN, wired, warm)

- B0 saturates at about 1000 / 103.7 = 9.6 offers/s (one local worker). PREDICTION: B0 loses roughly 1 minus 9.6 / r of the offers above that rate (about 20 percent at 12/s, 40 percent at 16/s, 50 percent at 20/s, 60 percent at 24/s, 70 percent at 32/s); expiry and the local queue limit shape the exact numbers.
- Borrowing starts to pay from about 10/s.
- B3 caps borrowed service at allowance over estimate: about 1.75/s (A100), 3.5/s (A200) and 7/s (A400) at 57 ms, so B3's useful rate is bounded by about (9.6 + cap) / r.
- The Week 1 knee (16 to 20/s) is not the current helper's knee: the current runtime queues up to 25 requests and expires them at the queue head instead of refusing fast, and its capacity with the foreground running has never been measured. Phase 0 measures it. PREDICTION: B1 and B5 lose requests to queueing delay (B5 to its 103 ms remote timeout first) before the helper refuses anything.
- Lender: borrowing at 16/s against a 100 ms foreground deadline added no misses in Week 1. PREDICTION: load alone does not produce foreground misses at a 100 ms foreground deadline before the helper saturates; misses appear when load is combined with a tighter foreground deadline (grid G3).

### 3.3 Network

- Payload transfer time for the mean 154 KB request (DERIVED): 1.2 ms at 1 Gb/s, 12.3 ms at 100 Mbit/s, 24.6 at 50, 61.6 at 20, 123 at 10.
- With the 250 ms deadline the fallback policies' remote timeout is about 103 ms. PREDICTION: at 20 Mbit/s and below, first-of-pair remote latency exceeds it, so B5 times out and falls back, B2 learns a slow remote estimate and stays local, B3 and B4 screen the remote route out, and B1 succeeds only up to the link's throughput ceiling (it loses about half the offers at 8/s on the 10 Mbit/s, +20 ms link). On slow links the fallback policies converge on B0 and the lender's cost falls with the borrowed share.
- Added delay adds at least the delay. HYPOTHESIS (not established): the TCP congestion window restarts after idle periods between requests, which would make added delay cost several round trips for a 154 KB request and could contribute to the unexplained 3.9/s ceiling. Phase 0 samples TCP state on the Pi to test it.
- Wi-Fi: no prediction before F.1 characterises the link. The AP-less link (section 6, future level) likewise has no prediction before F.6 characterises it.

### 3.4 Foreground intensity and lender harm

The foreground uses its deadline only to classify an outcome and to publish deadlines in its snapshots; it never drops or reorders a job because of it (`src/foreground.py`). The helper guards of B0, B1, B2, B3 and B5 never read the foreground deadline. **So for every arm except B4 and B4-onnx, the foreground miss rate at a tighter foreground deadline is an exact re-scoring of the retained foreground trace** (DERIVED from MEASURED traces). Only B4 and B4-onnx change behaviour with the foreground deadline and need board runs per level. A validity check (B0 and B5 run at two tighter foreground deadlines on the boards) confirms the re-scoring.

Predicted first-miss foreground deadline at the reference load (DERIVED from D2 MAIN: control p99 about 49.2 ms; maximum response = 100 minus minimum slack):

| Arm | Treatment p99 (control p99 + p99 delta) | Maximum response | Predicted first misses (control at 0) | Predicted at least 1 pp |
| --- | --- | --- | --- | --- |
| Controls, B0 | about 49.2 ms | about 52.6 ms; the first job of an arm up to 55.2 ms | at 55 ms and below, in the control too, so no delta | at about 50 ms, in both |
| B4 | about 49.6 ms | about 52.0 ms | as the control | as the control |
| B3-A100 | about 55.5 ms | about 62.3 ms | between 65 and 60 ms | at about 55 ms |
| B3-A200, B3-A400, B4-onnx | about 60.3 to 61.1 ms | about 64 to 66.5 ms | between 70 and 65 ms | at about 60 ms |
| B1, B2, B5 | about 62.7 to 63.1 ms | about 66 to 68 ms | between 70 and 65 ms | at about 60 to 65 ms |

HEAVY (50 ms steady) is lower (control p99 about 45 ms, always-borrow treatment p99 about 52 to 53 ms, B3-A400 and B4-onnx about 56.5 ms). B4 under tighter foreground deadlines: its serial timeline (57 + 5 + 54 = 116 ms against 100) already refuses whenever a foreground job is running or imminent, so PREDICTION: B4's admitted share falls towards zero as the foreground deadline drops, and B4-onnx (57 + 5 + 30 = 92 ms) collapses once the foreground deadline is at or below about 92 ms. The protective arms then protect by not borrowing; whether that costs the requester depends on requester pressure, which is why grid G3 (load against foreground deadline) is where protection and gain trade off.

Foreground period, jitter and bursts change the foreground itself (its own overflow misses grow; the heavier 50 ms variable pair already showed 2.6 percent overflow misses in both arms of `week1-paired-c0c22b3-20261127T014355Z`), so those ladders run on the boards. Periods that divide the 250 ms burst period (50, 25, 125 ms) phase-lock with the requester schedule, as HEAVY did in D2 (diagnosis section 4.3); the period ladder therefore uses the variable regime, and phase is a D5 factor.

### 3.5 Warm against cold (D3)

PREDICTION: with warm-up, B1 against B0 is within one image per block (D2: exactly offers 0 to 5 lost, -2.50 pp); B2 and B5 lose at most one or two requests per arm; B4 still loses offer 1 in at least two of three blocks per condition (its cause is the cold refusal round trip on the Pi, 21.9 to 34.3 ms, which a detector warm-up does not touch); the foreground p99 deltas and minimum slack stay within the D2 ranges; B0 is unchanged (93.75 percent in both conditions).

## 4. Structure

| Part | Images | Blocks | Purpose |
| --- | --- | --- | --- |
| D3 | Held-out (D2 offers per block) | 3 (option 5) | Warm reference; cold against warm |
| D4 Phase 0 | Calibration | 2 to 3 repeats per condition | Characterise each condition and derive its settings; no policy comparison |
| D4 Phase 1 | Calibration | 1 | Screen every ladder; select levels by a mechanical rule |
| D4 Phase 2 | Held-out | 3 | Confirm the last-safe and first-harm (or first-gain) levels |
| D4 Phase 3 | Held-out | 3 | Two-factor grids around the knees |
| D5 | Held-out (faults: block 1 trace, as D2) | 3 | Failure points, the borrower without a fallback, mitigations |

**No-peeking protocol.** Settings per condition come only from Phase 0 runs, which contain no policy comparison. Phase 1 decides only where Phase 2 looks, by a rule fixed beforehand, and uses different images (calibration) from Phases 2 and 3 (held-out). No setting is ever changed in response to a policy arm's outcome. The held-out images are reused across D2, D3, D4 and D5: nothing has been tuned on them, and keeping them fixed removes the image set as a factor between the reference and the ladders (decision point 1).

**Offer traces.** The D2 trace `offers-block-k` holds 240 offers: offer i of block k is `held_out[((k - 1) x 240 + i) mod 300]`. Cells with other offer counts need a rule. An arm offers n = rate x window offers (for example 300 at 10/s for 30 s, 362 at 12.05/s, 960 at 32/s for 30 s, 480 at 8/s and 1,920 at 32/s for 60 s; 300 to 1,920 across the ladders). The rule is the same formula carried on deterministically: offer i of block k, for i = 0 to n - 1, is `held_out[((k - 1) x 240 + i) mod 300]` in the split's ranked order. The first 240 offers of every cell therefore equal the D2 block trace, a longer arm continues the rotation (an image comes round again after 300 offers, so at n above 300 some images are offered more than once in an arm, each time as a new observation), and every arm at one level and block offers the identical sequence. Offer counts and traces are written into each phase's design folder and digested before the first arm; the design generator (D0.9) checks that repeated images cannot be answered from the helper's result cache. Phase 1 applies the same rule to the calibration split. Blocks are not independent samples of images: blocks 1, 2 and 3 share 180 of their 240 images pairwise (block 1 with 2, 2 with 3, and 1 with 3), so a between-block comparison is a repeat on largely the same images with a different arm order, not a fresh draw.

## 5. D3 warm-started baseline

- Design: the frozen rev 3 experiment-E3 design (two conditions, nine policy arms each with its own control, three blocks, the same order, offers and analysis), unchanged except D0.1 warm-up and the D0.2 to D0.4 records. The fault arms are not repeated in D3 (they move to D5 with baselines).
- Warm-up: helper 10 calls (the load pilot's value), requester 10 calls (the warm profile's value), foreground 10 calls (raised from 3; decision point 3), all on a calibration image, before readiness. Recorded in `run_start`.
- Throttle handling: a thermal throttle flag or a Pi under-voltage flag during a D3 arm is a disruption (the arm repeats once), because the reference must be unthrottled.
- Analysis: the frozen D2 analysis on D3, plus D3 minus D2 per arm and block (warm against cold; different sessions, so labelled as a session difference, not only a warm-up effect), plus the labelled secondary metrics (section 10).
- Exit: 108 arms accepted or excluded by rule; the predictions of section 3.5 checked and reported either way.
- Board time: 108 arms plus about 5 percent repeats, about 4.8 h expected (6.5 h planning); five blocks would take about 7.5 h (10.3 h).

## 6. D4 factor space and ladders

Each ladder varies one factor from the reference; everything else stays at the reference. A star marks the reference level.

| Ladder | Levels | Why these levels | Stop criterion (Phase 1) | Settings that change |
| --- | --- | --- | --- | --- |
| Offered load (pairs 10 ms apart) | 4, 8\*, 10, 12, 16, 20, 24, 32 per s | 9.6/s local capacity; the Week 1 knee 16 to 20; above the combined local plus helper capacity at 32. Integer rates only (the driver uses 2000 // rate ms per pair: 12 and 24 give 12.05 and 24.1/s) | none below 32 unless every policy is under 5 percent useful at two consecutive levels | borrowed estimate E4 and B3 estimate per rate (Phase 0) |
| Requester deadline and freshness | 250\*, 200, 175, 150, 125, 100, 80, 60, 50, 40 ms | Crosses every band of section 3.1, including the reserve band, the 122 ms fallback edge and the 100 ms remote-attempt floor; 40 ms is the tight real-time level | stop when every policy is under 5 percent useful at two consecutive levels | none in the shipped-behaviour arms (the reserve rule is code, and the 100 ms floor stays); at 100 ms and below, a separately labelled variant arm of B3, B4 and B5 derives the remote attempt estimate per level without the floor (section 3.1, decision pending) |
| Link rate (Pi egress, netem, NTP unshaped) | wired\*, 100, 50, 20, 10 Mbit/s | Transfer 12 to 123 ms against the 103 ms remote timeout | none | remote attempt estimate per level (Phase 0) |
| Added one-way delay (Pi egress) | 0\*, 5, 10, 20, 40 ms | Moves the second-of-pair helper time (p99 about 105 ms) across the 103 ms remote timeout; tests the TCP hypothesis | none | remote attempt estimate per level |
| Optional: loss | 0.1, 0.5, 1 percent | Retransmission timeouts against 250 ms | none | as above |
| Wi-Fi | one level (F.1's commissioned link) | The realistic wireless case | n/a | remote attempt estimate (Phase 0) |
| **Future level, not part of the first phases:** AP-less link (peer-to-peer, no router or access point in the path: ad hoc Wi-Fi or Wi-Fi Direct) | one level, after the Wi-Fi level (F.6's characterised link) | Peer-link effects an access point hides: rate adaptation, contention, hidden terminals, link loss, asymmetric delay | n/a | remote attempt estimate (Phase 0 for that level) |
| Foreground period (variable, jitter 40 percent of period) | 100\*, 75, 60, 50, 40, 33 ms | From half the GPU (50 ms) to near saturation of the cap-2 foreground (33 ms); jitter avoids phase lock | stop when the control misses 20 percent or more, or when every borrowing arm misses 10 pp or more at two consecutive levels | FG_E (whole-job and ONNX), STALE4 = min(50, minimum gap) per level |
| Foreground deadline | 100\*, 80, 70, 65, 60, 55, 50, 45 ms | Brackets every predicted onset in section 3.4 | stop when the control misses 20 percent or more | none for re-scored arms; B4 and B4-onnx run per level |
| Foreground jitter (100 ms period) | 0, 20, 40\*, 60, 80 ms | Minimum gap 100 down to 20 ms; 0 is the steady case (partial phase alignment with the 250 ms pairs) | as the period ladder | STALE4 per level |
| Foreground bursts (mean 10 jobs/s) | k = 1\*, 2, 3, 4 jobs 20 ms apart every k x 100 ms, cap max(2, k) | Same mean load, concentrated demand; a 20 ms intra-burst gap keeps STALE4 20 ms above the 10 ms publish interval | as the period ladder | FG_E per level, STALE4 20 ms, foreground cap |

**AP-less link level (future, outside the first phases).** A further level of the link-condition factor, run only after the access-point Wi-Fi level; master plan F.6 characterises the link first, and this level then repeats the policy comparison on it. It reuses the Wi-Fi level's drivers and analysis and adds no new experiment family. Time: placeholder (to be estimated after F.6 characterisation; not in the totals of section 18).

- Instrumentation: D0.14 radio statistics recorded per arm (RSSI, link rate, retries, channel utilisation), D0.7 TCP state sampling, D0.13 latency decomposition, and one-way delay in each direction so asymmetry is visible.
- Prerequisites: a Wi-Fi interface on both boards that supports ad hoc or Wi-Fi Direct mode (read from the boards, not assumed); a dedicated clean channel with a scan before and after each session; no sudo in sub-processes, with the privileged mode switch and address setup as one approved runbook step (install, verify, restore, logged); chrony on the wired link; F.1 and the Wi-Fi level done.
- Multi-node and multi-hop topologies are not part of this level (private archive document 11, section 5; master plan Block I).

**Policy sets.** CORE (Phase 1 and most of Phase 2): B0, B1, B2, B3-A200, B4, B4-onnx, B5. The load ladder in Phase 2 adds B3-A100 and B3-A400 (the allowance interacts with load). FG-deadline ladder: B4 and B4-onnx, plus B0 and B5 as re-scoring checks. GRID (Phase 3): B0, B1, B3-A200, B4, B5.

**Controls.** Shared helper-only controls, three per level and block (first, middle and last in the arm order), each treatment compared with the mean of the three. Adopted for a foreground regime only if that regime's helper-only repeats from Phase 0 show a range of foreground p95 and p99 of at most 1.0 ms and identical miss counts; otherwise every arm in that regime keeps its own control (D2 scheme), which raises D4 board time by about a third (decision point 2). The D2 and D3 controls cannot serve as the test at the reference: every miss count there is 0, so the miss-count part is empty and only the p95 and p99 ranges are informative. Each foreground regime (12 in Phase 0) is therefore validated on its own Phase 0 repeats. A control's guard is inert without borrowed requests, which is what makes controls exchangeable within a level. Shared controls depart from the frozen D2 pairing rule (each arm against its own control); the decision is own adjacent controls for lender-harm confirmation and for the grids G2 and G3, and shared controls elsewhere (decision point 2).

## 7. Settings derived per condition

| Setting | Rule | Derived from | Depends on |
| --- | --- | --- | --- |
| Requester deadline and freshness | the level (deadline ladder), else 250 ms | design | deadline ladder |
| Offered rate and shape | the level, pairs 10 ms apart, start anchored as in D2 | design | load ladder |
| Local estimate | 121 ms (Pi Tiny p99), unchanged | Block A | none |
| Remote attempt estimate (retry gate, default before feedback) | nearest-rank p99 of B1 remote round trips at that condition, rounded up to 1 ms; 100 ms where that p99 is below 100 (the floor, kept in the shipped-behaviour arms). The labelled no-floor variant at the tight requester deadlines uses the nearest-rank p99 itself | Phase 0 B1 arms | network, rate, requester deadline (variant only) |
| Handoff, validation, Nano | 25, 1 and 55 ms, unchanged | Blocks B and C | none |
| Estimator | window 16, minimum 4, quantile 900 permille, stale 2000 ms, unchanged | C | none |
| B3 service estimate and B4 borrowed estimate E4 | nearest-rank p99 of helper worker time in Phase 0 B1 arms at that rate and foreground regime, rounded up | Phase 0 | rate, foreground regime |
| B3 allowances | 100, 200, 400 ms per 1000 ms window, unchanged | C | none |
| B4 FG_E (primary) and B4-onnx FG_E | nearest-rank p99 of whole-job and of ONNX-only foreground service in Phase 0 helper-only arms of that regime, rounded up | Phase 0 | foreground regime |
| B4 margin M4 | 5 ms, unchanged | OD1 | none |
| STALE4 and publish interval | STALE4 = min(50 ms, the schedule's minimum release gap), publish 10 ms, STALE4 above publish | schedule | foreground regime |
| Foreground deadline and cap | the level, else 100 ms; cap 2 (bursts: max(2, k)) | design | foreground ladders |
| B4 admission prediction | phase-aware replay of the real guard over the planned arrival instants (D0.11), recorded before Phase 1 | Phase 0 traces | foreground regime, rate |

The requester deadline enters no B4 estimate: B4's guard works on the helper's foreground timeline (E4, M4, FG_E, STALE4 and the foreground deadline published in snapshots). The requester deadline enters the requester's reserve, screens and timeouts. The B4 estimates therefore change with the offered rate (E4: GPU clocks change with load) and with the foreground regime (FG_E, STALE4), and B4's behaviour changes with the foreground deadline through the snapshots, all of which are fixed from Phase 0 before any B4 arm of that condition runs.

## 8. Metrics

Borrower (over all offered observations): timely useful rate (frozen scoring), timely valid rate, terminal reasons, fallback rate and winner route and model, helper refusals by reason, `NO_FEASIBLE_ROUTE`, `REMOTE_FAILED`, `LATE_DEADLINE`, retries, success and terminal-failure latency, losing work and wasted helper work (count and service ms on each node), borrowed service per second, unobserved sends.

Lender (each treatment against its controls): foreground miss rate delta in pp and in jobs (all scheduled jobs in the denominator), p95 and p99 response deltas, minimum slack (all jobs, the continuity metric) and minimum slack excluding job 0 and slack p1 (secondary, because the first job sets the minimum in B0 arms), overflow misses, B4 admitted share against prediction.

Hardware (every arm, D0.2): temperatures, clocks, power mode, throttle flags, boot IDs; phase of every borrowed admission against the latest foreground release.

## 9. Harm onset and failure definitions

All are per policy, per ladder, from the Phase 2 data (three blocks); Phase 1 only selects levels.

| Name | Definition |
| --- | --- |
| Lender first-miss onset | The lowest-stress level at which the foreground miss delta is above zero in every block, **confirmed** by the next level also being above zero in every block. Reported as the bracket [last level without it, first level with it] and the delta in jobs and pp. |
| Lender material harm | Mean miss delta at least 1.0 pp with every block above zero |
| Lender severe harm | Mean miss delta at least 5 pp |
| Lender tail harm | p99 delta at least 10 percent of the foreground deadline in every block, or minimum slack excluding job 0 under 5 ms in every block |
| Requester gain onset | The lowest-stress level at which timely useful minus B0 is above zero in every block, confirmed at the next level |
| Requester failure point | The level at which timely useful is below 50 percent, or 20 pp or more below the policy's own reference value, in every block |
| Offloading costs more than it saves | The frozen D2 rule (freeze section 10 item 5) applied per level |
| Wasted helper work | Helper service ms spent on requests that did not commit a remote result, per second and per offer |

**Chance rates of the onset tests.** The onset test is one-sided: it asks only for a delta above zero in every block. With no effect each block is above zero with probability 1/2 (ties excluded), so one level passes by chance with probability (1/2)^3 = 1/8 at n = 3, and two consecutive levels, if independent, with about 1/64. (The two-sided same-sign rule used for comparisons, section 12, has chance rate 1/4 at n = 3; the onset test is stricter because it fixes the sign.)

**Controls with zero misses.** Where a regime's helper-only controls have zero misses in every block (the reference regime in D2), a miss delta is a count against zero and the sign rule does not apply: a block with no treatment misses gives a tie, not a sign. The onset is then defined by the noise ceiling instead: the treatment's miss count in a block must exceed the maximum miss count seen in any helper-only arm of that regime (Phase 0 repeats and the level's controls), in every block, and the next level must do the same. No chance rate is quoted from the sign rule for these onsets; the report states the ceiling (the maximum control miss count) and the number of control arms behind it.

## 10. Stopping and failure criteria

- **Ladder stop rules (Phase 1)** are in section 6; levels above a stop are not run and are reported as not run. They are mechanical and never depend on a single arm.
- **Infrastructure halts** (unchanged from the freeze, section 9): preflight failure, unreachable board, boot ID or power-mode change, a repeated clock-rule failure, wall offset of 1 s or more.
- **Hardware halts:** a Pi under-voltage flag, or a board reaching a thermal trip point read from the board itself in D0 (not assumed), pauses the session. A thermal throttle flag below that is a disruption in D3 and a recorded covariate in D4 and D5.
- **Disrupted arms:** OD3 rules unchanged (repeat once as `-a1`, never by outcome). A checker failure is a disruption and a correctness finding.
- **Deadline-boundary race:** tighter deadlines and added delay will raise the rate of unobserved replies (about 1.4 per 1000 offers in D2 MAIN B2 and B5). With the zero expectation, many arms would fail twice. Decision point 6 (adopted prospectively, only after D5.3 has measured the rate): a prospective checker rule that allows an unobserved send only when the new send-path record (D0.4) shows the helper's send within its last 2 ms before its waiter deadline and the Pi's attempt ended `DEADLINE_EXCEEDED` at its own timeout; every other unobserved send stays a violation.

## 11. Blocks, repeats, order and randomisation

- A block is one held-out offer trace and one seeded arm order. Block k at the reference uses the D2 `offers-block-k` trace (240 offers); for every other offer count the trace is the deterministic extension of the same rotation defined in section 4. Phase 1 uses the calibration images with the same rotation rule. The three blocks share 180 of 240 images pairwise (section 4).
- Phase 1 climbs each ladder in increasing stress (needed for the stop rule); this confounds level with session time and thermal state, which Phases 2 and 3 remove by running levels in a seeded random order within each block and interleaving ladders across sessions.
- Within a level, arm order is shuffled by a pre-declared seed; the three controls sit first, middle and last.
- Every session starts and ends with three sentinel arms at the reference (B0, B5, a control) to track drift between sessions.
- Lender-relevant Phase 2 and 3 arms (load, foreground ladders and grids) use 60 s windows, which double the foreground jobs per arm (606 at 100 ms) and halve the smallest detectable miss delta (section 13); the reference is rerun at 60 s for those comparisons (decision point 4).

## 12. Analysis rules

- Every quantity is recomputed from retained traces by the ladder analysis tool (D0.10), read-only, with the frozen scoring. Rates use all offered observations; foreground misses use all scheduled jobs.
- Per level and block: treatment minus the mean of the level's controls for foreground metrics; arm minus B0 and arm minus B4 within block for requester and lender comparisons, as in D2.
- Per level: mean and minimum to maximum over blocks, with n. A comparison is "separated" only when every within-block difference has the same non-zero sign, otherwise "not separated at n=k"; never "matches". The chance rate of a two-sided same-sign separation with no effect is 2^(1-n) (one in four at n = 3, one in sixteen at n = 5) and is stated with every table, with the number of comparisons in it. The one-sided onset tests of section 9 have rate 2^(-n) per level (1/8 at n = 3, 1/32 at n = 5), and the zero-miss-control case uses the noise ceiling described there.
- No significance claims, intervals, smoothing, curve fits or interpolated onsets. An onset is a bracket between two run levels.
- Primary metrics count every offer and every job. Labelled secondary metrics: requester rates excluding offers released in the first 1 s; minimum slack excluding job 0; slack p1.
- Foreground-deadline results for re-scored arms are DERIVED and carry the validity check of section 3.4.
- Phase 1 numbers are screening (n = 1, calibration images) and never reported as findings.
- Exclusions follow OD3 and section 10; never a performance metric.
- Thermal analysis (F.5): per arm, temperatures and clock distributions against service p50 and p99, descriptive only.

## 13. What n is needed

Approximations (Poisson and normal) for planning, not tests.

| Effect | n = 3, 30 s arm | n = 3, 60 s arm | n = 5, 30 s arm |
| --- | --- | --- | --- |
| Foreground miss delta with the control at 0 misses, detected in every block with probability 0.8 (needs m x delta of at least 2.6 jobs at n = 3, 3.1 at n = 5) | about 0.9 pp (MAIN, 303 jobs) | about 0.45 pp | about 1.0 pp |
| The same with the control at 2 percent misses | about 2 pp | about 1.4 pp | about 2.5 pp |
| p99 delta (B0 noise floor within block: MAIN -0.11 to +0.05 ms, HEAVY +0.13 to +0.55 ms) | 1 to 2 ms | same | same |
| Timely useful difference (1 image = 0.42 pp at 240 offers; images identical within block) | 2 to 3 requests per block | 4 to 6 requests | 2 to 3 requests |
| Chance rate of a two-sided same-sign separation (one-sided onset test: 1/8 per level at n = 3, about 1/64 for two levels, 1/32 at n = 5) | 1 in 4 | 1 in 4 | 1 in 16 |

Blocks are not independent draws of images (180 of 240 shared pairwise, section 4), so the planning figures above describe repeats with partly common images; they are not independent-sample power calculations.

The tail and slack effects seen in D2 (6 to 14 ms) and the useful-rate effects expected at stressed levels (tens of pp) are well inside n = 3. A first-miss onset of 1 pp or less is the claim that needs longer arms or more blocks. Under the same-sign rule, more blocks lower the chance rate but need a slightly larger effect for the same detection probability, while longer arms improve detection without raising the chance rate; 60 s windows at n = 3 are therefore the cheaper way to resolve small miss deltas, and n = 5 is the way to make a separation less likely to be chance.

## 14. Two-factor grids (Phase 3)

Each grid crosses two ladders at {reference, last-safe level, onset level} from Phase 2; the four on-axis cells and the reference already exist (the Phase 2 load ladder already runs at 60 s, so G3's load axis needs no rerun), so four cells are new.

**Re-scoring.** For every policy except B4 and B4-onnx the foreground deadline enters only `is_miss` (`src/foreground.py`; the in-flight cap depends on backlog, not on the deadline) and the helper guards never read it, so the foreground-deadline cells of G2 and G3 for the grid policies B0, B1, B3-A200 and B5 are re-scored offline from existing traces: G2 from the period ladder at that period, G3 from the load ladder at that load (and the controls likewise). Only B4 (the guard reads the published foreground deadline) needs board arms there. G1 and G4 vary requester-side factors only and need board arms for every policy.

**A ladder with no onset.** If a ladder shows no lender first-miss onset up to the highest level run (load alone is predicted to show none, section 3.2), its axis uses {reference, highest level run}: two points, labelled "no onset up to level X". The grid layout is then 2 by 3 and the stated counts of new cells are those of that layout. If both axes have no onset the grid is not run and the absence is reported. A requester-side axis with no gain onset or failure point is treated the same way.

| Grid | Factors | Why |
| --- | --- | --- |
| G1 | offered load x requester deadline | Where offloading pays for the requester; whether load-dependent GPU clocks make tight deadlines easier at high load |
| G2 | foreground period x foreground deadline | Lender harm surface (B0, B1, B2, B3 and B5 re-scored from the period ladder; B4 arms on the boards) |
| G3 | offered load x foreground deadline | Where requester pressure meets lender tightness: protection against gain (non-B4 arms re-scored from the load ladder; B4 arms on the boards) |
| G4 | link rate or delay (whichever shows the earlier onset) x requester deadline | Where the network makes remote infeasible |
| G5 (optional) | offered load x link | Load under a constrained link |

## 15. D5: failure points and mitigations

| Part | Design | Arms (about) |
| --- | --- | --- |
| D5.1a Borrower without a fallback under faults | B1 and B5 under NOM, OVL, UNA, DIS, TMO, EXP (existing fault mechanisms), 3 repeats each, one helper-only control per case and repeat; new, separately labelled arms with the D0.3 record (the D2 B5 cells stay excluded) | 54 |
| D5.1b Borrower without a feasible fallback | Analysis of the D4 deadline ladder at D at most 122 ms, where B5 cannot fall back and behaves like B1 | 0 |
| D5.1c Borrower without a fallback facing a protective lender | Requester B1 or B5 against helper guard common, fixed-allowance A200 or foreground (D0.6), at the reference and at the confirmed foreground-deadline onset, 3 blocks | 54 |
| D5.3 Deadline-boundary race | 10 B5 and 10 B2 arms at the MAIN reference with the send-path record, for a tighter rate and for "sent late" against "never written" | 22 |
| D5.5 Phase lock | HEAVY with the requester offset by 25 ms and with a seeded random offset per arm, against the locked D3 HEAVY; B0, B3-A200, B4, B4-onnx, B5 with shared controls, 3 blocks | 48 |
| D5.6 Mitigations | Each approved variant at the onset level and one level beyond, with the unmitigated arm, B0 and shared controls, 3 blocks. Candidates: B3 allowance derived from foreground slack; B4 timeline that models concurrent GPU execution (a contract change); requester phase jitter; reserve rule that does not reserve when the remote timeout would fall below the remote p50 (the reserve band); Jetson queue-depth polling; occasional remote probing so the estimator learns reply times | 36 per variant, about 216 for six |
| D5.7 Fallback variants under stress | seq-nano and par-nano at D 100 and 80 ms (where Nano fits and local Tiny does not) and at 16 and 24/s, scored with Nano's own threshold from E.1 step 1 | 36 |
| D5.8 Contract tails | F12a and the other single-run contract scenarios repeated (for example 10 times) at the current revision | about 15 min |

## 16. Instrumentation (D0) and why each item is needed

| Item | Needed by |
| --- | --- |
| D0.1 warm-up | D3 (the purpose), all later arms |
| D0.2 hardware sampler | D3 throttle rule, D4 and D5 covariates, F.5 |
| D0.3 retry-gate record | D5.1a (B5 under UNA and TMO), every B5 arm |
| D0.4 send-path record | the race rule (decision point 6), D5.3 |
| D0.5 phase offset, burst regime, phase record | foreground burst ladder, D5.5, phase covariate everywhere |
| D0.6 policy and guard pairing | D5.1c |
| D0.7 link stage and TCP sampling | network ladder, G4, the TCP hypothesis |
| D0.8 Wi-Fi deployment variant | Wi-Fi level |
| D0.14 radio-statistics recorder | Wi-Fi level and the future AP-less level (RSSI, rate, retries, channel utilisation per arm) |
| D0.9 ladder design generator and checker | every phase freeze |
| D0.10 ladder analysis tool and re-scoring | every phase |
| D0.11 phase-aware B4 replay | B4 predictions per condition |
| D0.12 run-name prefix | block-named runs |
| D0.13 latency decomposition | Phase 0 attribution of the constrained-link ceiling and of added delay (transfer, helper queue wait, service and reply per request); the TCP hypothesis |

## 17. Work on the workstation before the boards

| Item | What it decides |
| --- | --- |
| W1 | The feasibility map of section 3 refined with D2 trace distributions (latency by position in the pair, queue waits); predictions frozen before Phase 1 |
| W2 | Control-to-control spread in D2 (and D3 when available): p95 and p99 ranges at the reference only (miss counts are all 0 there, so they cannot test equality); the shared-control decision for each other regime waits for the Phase 0 helper-only repeats |
| W3 | Foreground-deadline re-scoring of D2 (then D3) traces for every non-B4 arm at 100 down to 45 ms: the predicted onsets of section 3.4 become DERIVED curves before any foreground-deadline board arm |
| W4 | Harness runs (fake service set to the measured times) of the reserve band, the 122 ms fallback edge, `NO_FEASIBLE_ROUTE` at 40 ms, phase offsets, the burst regime, guard pairing and the link stage on the loopback stand-in; labelled harness exercised |
| W5 | Phase-aware B4 replay predictions (D0.11) |
| W6 | Nano quality table on the calibration split (E.1 step 1), for D5.7 scoring |
| W7 | A queueing sketch of the current helper (one worker, max pending 25) with the foreground running, to place the load levels; replaced by Phase 0 data |
| W8 | Optional: the fleet simulation (SIMULATED; its shared-queue assumption makes foreground damage an upper bound) only if W1 to W7 leave an onset unbracketed; never cited as a result |

## 18. Board-time estimates

Assumptions: 2.2 min per 30 s arm (the measured 2.0 to 2.1 plus warm-up) and 2.7 min per 60 s arm expected; 3.0 and 3.5 min at the planning rate; 5 percent repeats; per session 35 min (50 planning) for deployment, preflight and cleanup plus three sentinel arms at start and end; 5 min (8) per shaper level change; 15 min (30) per Wi-Fi switch.

| Part | Arms | Expected | Planning |
| --- | --- | --- | --- |
| D0 shake-down | 8 | 0.9 h | 1.2 h |
| D3 (3 blocks) | 114 | 4.8 h | 6.5 h |
| D4 Phase 0 (12 foreground regimes, 7 rates, 9 network levels) | 110 | 7.6 h | 11.0 h |
| D4 Phase 1 (45 levels: 9 to 10 arms each; FG deadline 7) | 450 | 22.2 h | 30.9 h |
| D4 Phase 2 (2.5 levels per ladder, 3 blocks) | 685 | 37.0 h | 50.3 h |
| D4 Phase 3 (G1 to G4; recounted, see below) | 166 | 8.8 h | 11.9 h |
| D5 | 452 | 22.8 h | 30.9 h |
| **Total** | **about 1,985** | **about 104 h** | **about 143 h** |

Per ladder (Phases 1 and 2, arms and shaper changes only, expected): load about 7 h, requester deadline about 6.5 h, link rate about 5.5 h, delay about 5.5 h, Wi-Fi about 2.5 h plus F.1, foreground period about 5.5 h, foreground deadline about 4.5 h (re-scoring removes most of it), jitter about 5 h, bursts about 4.5 h, the 60 s reference about 2 h; sessions and sentinels make up the remaining 11 h. Optional G5 adds about 5.5 h (7.8 h); five D3 blocks add about 2.7 h. The foreground-deadline ladder and G2 and G3 use the re-scoring of section 14, which is why they cost so few arms.

**Phase 3 recount.** The earlier figure of 328 arms was 18 new cells (G1 4, G2 4, G3 6, G4 4) at 18 arms each (five grid policies by three blocks plus three controls) plus 4 session arms. Re-scoring and the Phase 2 load arms at 60 s remove most of G2 and G3: G1 4 cells x 18 = 72 arms; G4 4 x 18 = 72; G2 4 cells x B4 x 3 blocks = 12 (the other policies and the controls are re-scored from the period ladder); G3, with the predicted no-onset load axis (2 new cells in the 2 by 3 layout, B4 only) 2 x 3 = 6 (12 if load has an onset); plus 4 session arms: **166 arms**, about 8.8 h expected (11.9 h planning), against 328, 17.3 h and 23.6 h before. The totals above carry the recount; before it they were about 2,147 arms, about 113 h expected and about 155 h at the planning rate (D5 is 452 arms in both).

**Tight-deadline floor variant.** The labelled no-floor arms of section 3.1 (B3, B4 and B5 at the 100, 80, 60, 50 and 40 ms levels, one block in Phase 1 and three in Phase 2) add up to about 60 arms, about 3 h; they are not in the totals above and are scheduled only if the variant is approved.

**Core programme** (D0, D3, Phase 0 for foreground period and load, Phases 1 and 2 for load, requester deadline, foreground period and foreground deadline, grids G1 and G3, D5.1a and D5.1c): about 50 h expected (68 h planning; 55 h and 75 h before the Phase 3 recount).

**Levers:** a 30 s start lead instead of 60 s saves about 0.5 min per arm (about 15 percent, about 17 h on the full programme) if the shake-down shows readiness within 15 s (decision point 5); own controls instead of shared ones add about a third to D4; Phase 2 and 3 are re-estimated from the Phase 1 brackets.

## 19. Threats to validity

- One hardware pair, one ambient condition, one wired link; Wi-Fi conditions vary with the environment (channel and signal recorded where readable without privileges); an AP-less link adds interference from neighbouring networks and unequal hearing between the two radios, so its level (future) needs the clean-channel scans and per-direction records.
- Drift across many sessions (sentinels, hardware records, randomised level order in Phases 2 and 3).
- Stop-rule ordering in Phase 1 (screening only).
- Image reuse (no tuning on held-out; fixed within block). Blocks share 180 of 240 images pairwise, so blocks are not independent: the same-sign rule counts three repeats, and a chance rate computed from it assumes independent blocks, which holds for the arm order, thermal state and arrival timing but only partly for the images. Longer cells reuse images within an arm (section 4).
- Multiplicity (chance rates stated: 1/4 for a two-sided separation, 1/8 per level and about 1/64 for two levels for an onset at n = 3; noise ceiling where controls have zero misses).
- Shared controls (validated per foreground regime on Phase 0 helper-only repeats before use; the D2 controls cannot validate them because every miss count is 0).
- Phase alignment between the requester and a periodic foreground (recorded; D5.5).
- B4 is conservative by construction (serial timeline against concurrent GPU execution); D5.6 tests a variant.
- Netem shapes Pi egress only; responses are small and unshaped.
- Cross-host timing is an ESTIMATE within the clock bound (at most 5 ms); deadlines use each host's monotonic clock.

## 20. Decision points in this design

Decisions 1 to 7 and 11 were approved on 2026-11-30 as recommended below and are recorded with their rationale in the [master plan](../master-plan.md) section 2; 3 to 5 are the settings of the D3 shape and start lead stated there. Items 8 to 10 and 12 are decided when each phase or mitigation is reached.

1. Image sets: held-out 300 for Phases 2 and 3 and D5, calibration for Phases 0 and 1 (recommended), or a fresh split.
2. Shared controls, validated per regime on Phase 0 helper-only repeats under the 1.0 ms rule, or own controls. Recommended: own adjacent controls for lender-harm confirmation and for G2 and G3, shared controls elsewhere (a departure from the frozen pairing rule).
3. D3: warm-up counts (10, 10, 10), three blocks (recommended) or five, throttle as a disruption.
4. 60 s windows for lender-relevant confirmation arms (recommended).
5. A 30 s start lead for D4 and D5 after the shake-down (recommended); D3 keeps 60 s.
6. The prospective deadline-boundary race rule (recommended: prospective only, adopted for D4 and D5 after D5.3 has measured the rate).
7. Sudo handling for link shaping on the Pi (recommended: one scripted install, verify and restore approved as a runbook step and logged).
8. Each D4 phase freeze and the Phase 1 level selection.
9. New labelled B5 fault arms (D5.1a) and policy and guard combinations (D5.1c).
10. Each mitigation variant, especially those that change the contract (B4 concurrent timeline, queue-depth polling, probing).
11. The 100 ms remote-attempt floor at the tight requester deadlines (section 3.1): keep it, or add a labelled no-floor variant (recommended: run both as separately labelled arms).
12. The AP-less link level (future; asked only after F.1 and the Wi-Fi level are done): whether the boards' Wi-Fi interfaces support ad hoc or Wi-Fi Direct mode, the dedicated clean channel, and the privileged mode-switch step as an approved runbook step.
