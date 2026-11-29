# Decisions and talking points

A running record of owner decisions with the options considered and the reasons, written to be lifted into the report and slides. Dates are 2026 and decisions are the owner's. Run IDs name evidence under `runs/`. Update this file as decisions are made.

## Clock alignment

- **Reference source** (27 Nov). Options: Cloudflare NTP, wait for another management source, or the Jetson as the Pi's local reference over the direct link. Chosen: the Jetson, restricted to the Pi, NTP never shaped. Why: Cloudflare's best root delay was about 164 ms against a 5 ms budget, so no external source could qualify. Evidence: `week1-direct-c0c22b3`.
- **Acceptance criteria** (27 Nov). Approved as drafted: bound of 5 ms or less, at most 10% of the smallest cross-host timing margin, 5 s sampling, no step, restart, reboot or source switch inside a measured window. The result supports relative alignment, not an absolute UTC claim.
- **Sampling-error model** (27 Nov). Options: half-span, full-span, drift-based. Half-span (4 ms) was picked by the implementer after seeing a first result and was rejected. Full-span (7 ms to 16 ms depending on accounting) charges the time `chronyc` takes to start, which is collector latency, not clock error. Chosen: drift-based, which charges the gap and source age at the measured drift rate. Why: it is what physically limits alignment, the model was frozen before the final data, and an independent reviewer recomputed it. Result: 2 ms, passing (`week1-clock-20261126T205355Z`). Open: the 10% check needs the load pilot's smallest margin.
- **Talking point:** a pass is only meaningful if the method was fixed before the data, so the post-hoc choice was disclosed and reversed.

## Direct link

- **Cable change** (27 Nov). The owner swapped the direct cable for CAT6A. The link went from 100 Mb/s to 1000 Mb/s with about 0.29 ms ICMP round trip. No cause is claimed. Earlier runs are labeled old-cable.
- **Management path.** A laptop Wi-Fi change dropped the hotspot the boards use. The hotspot was restored and the boards rejoined. A later Pi dropout of about five minutes was recorded without a reboot or clock effect.

## Profiling

- **Warm profiling sizes** (27 Nov). Approved 10 warmups and about 64 images at 10 repetitions (640 samples per configuration) at one thread and all cores. Why: per-repetition p50 spread was 0.18 to 0.90 ms (up to 1.46 ms for Jetson Tiny at one thread), small against 100 ms-scale service times, so the sample is adequate. Corrected: this said 0.3 ms or less before the independent recomputation. Evidence: `week1-cpu-warm-c0c22b3-20261126T205636Z`.
- **Load and shaping drafts** (27 Nov). Approved offered rates of about 0.25 to 2 times capacity, 1 helper worker, 4 then 8 client workers if headroom exists, 60 s intervals, at least 3 balanced blocks, and a constrained arm of +20 ms on Pi egress with NTP unshaped. NTP stays unshaped through a band layout that bypasses UDP 123, an implementation detail.
- **Power mode** (27 Nov). Options: keep 25 W, switch to maximum, or 25 W with a labeled maximum repeat later. Chosen: keep 25 W for comparability and add a repeat under separate approval. Why: Jetson CPU Tiny roughly ties the Pi (100.7 ms against 103.7 ms), and changing a board setting mid-evidence breaks comparability.

## Accelerator

- **Jetson CUDA** (27 Nov). Options: CPU only, CUDA, also TensorRT. Chosen: CUDA with ONNX Runtime 1.32.0 and 19 pinned NVIDIA packages in a separate environment. TensorRT deferred to extensions because its runtime adds 2.4 GB. Result: Tiny 24.8 ms p50 against 100.7 ms for six CPU threads, with all 2178 profiled nodes on CUDA and no CPU fallback (`week1-jetson-accel-3fea0df-20261126T212015Z`). Version 1.31.1 fails with no kernels for this GPU, a finding worth showing.
- **Cross-provider tolerance** (27 Nov). Options: 1e-3, or disable TF32. Chosen: 1e-3 on confidence and normalized coordinates for Pi CPU against Jetson CUDA only, with TF32 on. Exact agreement stays for same-provider checks. Observed maxima were 3.4e-4 and 1.2e-4 (`week1-smoke-xprov-c0c22b3-20261126T214407Z`).
- **Primary Jetson provider** (27 Nov). CUDA, so helper capacity is measured where it matters. The CPU profiles remain the baseline.
- **Talking point:** borrowing only pays off with the accelerator, since CPU-only borrowing gave no advantage.

## Process and engineering

- **Agents and usage** (26 to 27 Nov). Five roles on cheaper models, Planner and Reviewer on Opus or Sol and the rest on Sonnet or Terra, with handoffs passed on unchanged, short contexts and warm reuse. Why: usage limits.
- **Git** (26 to 27 Nov). Small changes go directly to `main`. A branch is used only for a larger work stream, merged with `--no-ff` and a conventional merge commit, then deleted. Why: owner dislikes many branches and wants explicit merge records.
- **Credentials.** Leave the shared board password as is. Why: isolated link, key-based SSH, sudo only. A brief stray write to a config file was checked and cleared.
- **Independent review caught real issues** in the clock model, the Week 2 retry and channel behavior, and the pre-admission pixel check, each fixed before use.

## Week 2 (27 Nov)

- **Plan approved** with a spike on gRPC reset behavior first, eight tasks landing one at a time, and board tests after the Week 1 sweep, run on the CUDA helper.
- **Fault injection:** flagged hooks and a no-root Pi proxy, with fault plans rejected only for E1 to E3. Why: forced expiry and overflow stay deterministic and Week 4 failure runs stay possible.
- **Still to approve at the first task:** test profile, E4 scale, margin, repeats, connect-time allowance, and the late-reply test delay.

## Load pilot and later trials (27 Nov)

- **Result.** The CUDA helper completed every request up to about 16 requests/s. The knee is between 16 and 20/s, where the helper refuses work. All failures were helper-side `RESOURCE_EXHAUSTED` refusals, with no timeouts, expiries or client overflow (`week1-load-pilot-20261126T214615Z`). Latency falls as load rises, apparently from GPU clock idling at low load.
- **Eight workers not run.** Peak client in-flight never exceeded 2 against a cap of 4, and the refusals come from the helper, so more client workers cannot add capacity.
- **Clock check closed.** All 33 accepted trials qualified with a bound of 1 to 3 ms. The 10%-of-margin limit holds under the coverage-margin reading (2.18 s margin) and under any deadline above 30 ms.
- **Paired foreground trials** (27 Nov). Options: 8/s primary then 16/s if time, both rates, or skip. Chosen: 8/s primary (125 ms period, 100% success), 16/s stress only if time allows. Foreground at 100 ms period, 40 ms jitter, 100 ms deadline, cap 2, 300 offers, 3 repeats, CUDA. Why: above the knee the helper only refuses, so 8/s measures the realistic effect of borrowing on the Jetson's own task.
- **Constrained link** (27 Nov). Chosen: 10 Mbit/s with +20 ms and no extra loss on Pi egress, NTP unshaped, offered 4, 8, 12.8 and 16/s, run only if time allows. Why: the mean request is 154 KB, so 10 Mbit/s caps the link near 8/s and shows the case the fallback policies exist for.
- **Talking point:** the helper's capacity limit is a policy problem, not a network one. Past 16/s it fails fast instead of queuing, which is why admission and fallback matter.
- **Paired foreground result** (27 Nov, `week1-paired-c0c22b3-20261126T235708Z` and `week1-paired-c0c22b3-20261127T003015Z`). Borrowing 8/s and 16/s from the Pi added 0.0 percentage points of foreground deadline misses (0 of 300 in all 24 arms, steady and variable), although 36-44 percent of borrowed GPU executions overlapped foreground inference; only foreground p95 rose (51 to 57-60 ms at 8/s, 52-53 ms at 16/s). Say: at a 10/s, 100 ms-deadline foreground the Jetson GPU has enough headroom that borrowing costs latency, not misses. Do not generalize to heavier foregrounds.
- **Heavier foreground pair** (27 Nov). Question: the paired trials showed no foreground misses, so should one more pair use a heavier foreground to find where borrowing starts to hurt? Options: one pair at a 50 ms foreground period with 8/s borrowed, or skip and report the null result. Chosen: run the pair (100 ms deadline, cap 2, 300 offers, 3 repeats, CUDA, 25 W unchanged). Why: at a 50 ms period the foreground alone uses about half the GPU, so the shared arm should show misses if the helper has any limit, which turns the foreground story from a null result into a tradeoff.
- **Heavier foreground pair result** (27 Nov, `week1-paired-c0c22b3-20261127T014355Z`). At a 50 ms foreground period, 100 ms deadline and 8/s borrowed, the shared arm added +0.00 percentage points of misses (steady, 0 of 900 in both arms) and +0.11 (variable, 23 versus 24 of 900, all cap-2 overflows that also occur without borrowing), although 60.8-68 percent of borrowed GPU executions overlapped foreground inference. Steady foreground p95 rose 44 to 47-48 ms, p99 46 to 52 ms; clock bound 1-2 ms. Say: borrowing cost tail latency, not deadline misses, even with half the GPU busy; we have not yet found the point where it hurts, which would need a tighter deadline or a higher foreground rate. Do not claim a miss penalty.
- **Talking points on the foreground finding.**
  - Null results are results: borrowing 8/s and 16/s cost the Jetson's foreground latency (p95 up from about 51 ms to 57-60 ms) but no deadline misses at this foreground load.
  - The cause is GPU headroom. Borrowed and foreground inference overlapped 36-44 percent of the time and still met the deadline, so the helper's capacity limit is admission, not interference.
  - The heavier-foreground pair tests the boundary rather than assuming it.
- **Simulation caveat to state with the policy results.** The simulator's large foreground damage under always-borrow policies (for example B5) rests on an assumption that borrowed and foreground work share one queue. The measured GPU ran them concurrently with no misses at 8 and 16 borrowed requests/s. Say the simulated foreground cost is an assumption-driven upper bound at this load, not a measurement, and that the measured pair is the evidence.

## Runtime test profile (27 Nov)

- **Question.** What settings should the runtime acceptance session use? Options: the recommended package (1500 ms deadline, scale 1, 100 ms margin), a tighter 1200 ms deadline, or a larger margin (scale 2, 200 ms, 2000 ms deadline). Chosen: the recommended package, as test-only values that are not frozen for the later policy comparisons.
- **Values and derivations.** Deadline and freshness 1500 ms, because the hardest retry scenario needs about 1050 ms and 1200 ms would clear it only thinly. Local estimate 121 ms, the Pi Tiny p99 from 640 samples. Helper max pending 25 by the sizing rule. E4 scale 1 (10 ms per contract unit) with a 100 ms boundary margin, about 8 times the measured service spread. Repeats of 3 for the retry, late-result and fault scenarios.
- **Provisional until measured.** The handoff estimate (25 ms) and the connect allowance (10 ms) cannot be derived from board evidence yet. A preflight probe measures them, and the run stops if the p99 exceeds the profile value.
- **Talking point.** Test values come from measured percentiles with a stated rule, and anything that cannot be measured yet is guarded by a probe that fails the run instead of being trusted.

## Independent review and verification (27 Nov)

- **Reviews found real defects before they reached hardware.** Three review passes on the runtime (P1, P2, P3) and one on the demo each returned "revise first", and each was right.
  - P1: the helper recorded the wrong entry time and admitted work that had already expired, so the contract's expiry check would have failed later.
  - P2: a call with no gRPC deadline was admitted, because the library reports a huge finite time rather than infinity. Refusals also skipped the required end-of-wait event.
  - P3: the board driver would have bypassed the fault proxy on the real boards, and preflight could never pass.
  - Demo review: the slides quoted a recovery time of about 3 s where the recording shows 5.3 s, and quoted rates that were never recorded.
  - Talking point: reviewing against the contract and the evidence is what makes the claims on the slides trustworthy, and it is cheaper to find these on a workstation than on a board during a talk.
- **Tests were themselves tested.** The reviewers ran deliberate bugs (mutants) against the code on a copy. The first helper tests killed 5 of 16 mutants, and the requester core 17 of 20. After the first fix pass 53 of 56 were killed, and two survivors died once tests were added, leaving one equivalent mutant. After the board-driver fixes the reviewer's mutants plus the new ones numbered 86 and 84 were killed. The two survivors are one equivalent mutant (nothing can finish an observation before an `UNAVAILABLE` outcome) and one that cannot be tested on Windows (the port-reuse option left on). A reviewer also found that the first mutation harness reused stale bytecode, so its log was unreliable until bytecode writing was disabled. Talking point: a passing test suite says little until you check that it fails when the logic is wrong.
- **The retry design was settled by experiment.** The spike on gRPC failure codes showed every failure surfaces as `UNAVAILABLE`, and that a retry on the same channel only reaches the helper reliably if it waits for the connection to be ready (2 of 20 without waiting, 20 of 20 with it, 16 of 20 on a fresh channel). It was measured on Windows loopback, so it is re-confirmed on the Linux boards.
- **A resolved design gap.** A remote wait that runs to its full timeout left no time for the local fallback. The resolution adds a small handoff estimate to the reserve at dispatch while keeping the final recheck, so no contract rule is skipped. The estimate's value is provisional until a probe measures it on the boards.

## Operating decisions (27 Nov)

- **Scope for the unattended window.** Options: Week 2 only, Week 2 verified on boards plus Week 3 implemented, or everything including the board policy comparison. Chosen: Week 2 verified on boards and Week 3 implemented, with the Week 3 board stage only if at least 90 minutes of board time remain. Why: the boards were already booked for the constrained-link arm, the heavier foreground pair and the runtime acceptance, so a full board comparison risked leaving half-finished evidence.
- **Delegated approvals, with rules.** The Week 3 plan is approved on the owner's behalf only if the independent reviewer approves it and it contains no undocumented decision. The fixed-reserve sweep is reported as a tradeoff curve with no miss budget, and nothing is frozen as a final setting. Any real undocumented decision is skipped and recorded. Why: the project rule requires owner approval of settings, so delegation had to be bounded and auditable.
- **Final fold timing.** The report and deck are folded only when the project state is locked and the owner is back. Until then the work continues on the project itself, and only the structure and outline are prepared.
- **Cache keep-alive.** The owner asked for small pings to keep agent caches warm. Scheduled pings were tried and then stopped: a resumed finished agent replayed its whole final report instead of a one-word reply, which cost output tokens for no benefit. Warm-up is now done only by messaging an agent that is about to be reused anyway. Talking point: usage limits shaped the process, and measuring the cost of an optimisation is part of using it.
- **Constrained-link result** (27 Nov, `week1-constrained-c0c22b3-20261127T010554Z`). Offered 4, 8, 12.8 and 16/s over 10 Mbit/s, +20 ms, NTP unshaped, 3 blocks, same schedules as the normal sweep. Completed throughput saturates near 3.9/s, about half the 8/s that 154 KB requests would allow on 10 Mbit/s. Success falls from 88 percent at 4/s to 24 percent at 16/s and p50 latency rises from about 52 to 200-510 ms, while the helper sees only `OK` attempts and its worker time stays near 47 ms. Say: on a constrained link the bottleneck moves from the helper to the network, and the refusals are no longer helper admission. Do not quote 3.9/s as a general 10 Mbit/s figure: the gap to the arithmetic is unexplained and the refusal source was not isolated. Clock bound 1-2 ms, shaper removed with verified restoration three times.

## Week 3 talking points (policies and calibration)

- **B4 is conservative on purpose.** The guard walks a serial timeline of foreground work, but the Jetson GPU ran the foreground and borrowed work concurrently with no misses at the Week 1 loads. B4 may therefore refuse work the device could have absorbed. Relaxing it would be a contract change for the owner.
- **Tails rather than misses.** At the measured loads the foreground may never miss, so a curve of miss counts stays flat. The paired foreground p95 and p99 response deltas and the minimum slack are the visible signal of what borrowing costs. A workstation curve from the fake-service model only shows that the harness runs.
- **No probing is a stated limit.** A policy that never tries the helper never learns its reply time, so a conservative estimate can keep a policy local indefinitely. The harness found this directly: with a slow helper the estimator never saw an OK reply.

## Policies and calibration plan (27 Nov)

- **Plan adopted under delegation.** The independent reviewer first said revise first and then approved the revised plan, and it contains no undocumented decision, so the owner's delegation rule was met and the plan was adopted on their behalf. Open owner decisions are recorded and nothing depending on them is built: board parameters (OD1), scoring and the data split (OD2), analysis rules (OD3), the freeze of any setting (OD4) and whether the requester keeps trying remote during an outage (OD5, which matches the Week 2 behaviour).
- **Reviewer findings worth telling.**
  - The measured foreground finding changes the evaluation design: with zero foreground misses at the tested loads, a fixed-reserve curve plotted on a miss axis would be flat. The plan therefore also reports foreground tail latency deltas and minimum slack, and offers the owner a tighter foreground deadline or a higher borrowed rate as options.
  - A foreground estimate taken from response times would make the foreground-aware policy refuse nearly everything at a 50 ms period, because the timeline adds service time on top. The estimate is derived from service time instead, with a replay that checks the fit.
  - A curve from the fake-service model could have been quoted as a result. Workstation curves are labelled "harness exercised", and only board data is cited as a result.
- **Honest limits.** Policies are implemented and tested on the workstation first. The board comparison runs only if at least 90 minutes of board time remain after the runtime acceptance session, and anything not run is marked as such.

## Week 2 board acceptance (27 Nov)

- **Result.** The CORE set passed on the physical boards at `ef30efa` (13 scenarios, 15 runs, run `week2-direct-ef30efa-20261127T025722Z`) in about 20 minutes instead of the estimated 92. The 18 scenarios outside CORE are not run, so no claim covers them.
- **Preflight against the test profile.** Reconnect p99 5.4 ms (allowance 10), handoff overshoot p99 3.1 ms (estimate 25), CUDA service p50 49 ms. Both provisional values held with room, but one preflight run is not a calibration.
- **Linux re-check of the Windows spike.** Refused connect and reset both surface as `UNAVAILABLE` and the second attempt reaches the helper, as S0 found.
- **Cross-provider smoke.** Pi CPU against Jetson CUDA agreed within 2.5e-4, inside the approved 1e-3.
- **F12a risk.** The known 1 percent `LATE_DEADLINE` risk did not occur; the fallback finished 40 ms before the cutoff. One run says little about the tail.
- **Surprises.** The board driver had never run, so it needed fixes: the Pi has no git (a revision stamp replaced the git check), a missing local directory crashed the preflight probe, and a hung ssh fetch could kill the driver before it wrote a summary. Dataset observations need digests in the deployment file. None changed the runtime or a pass criterion.
- **Talking point:** separating the workstation-side driver from the deployed runtime let us fix test plumbing without touching the code under test, and each fix is its own commit for the Reviewer.
- **Remaining 18 scenarios** (27 Nov, run `week2-direct-ef30efa-20261127T030448Z`). All passed on the boards, 24 runs, with no driver change after the CORE session. With the CORE run, all 31 catalog scenarios have passed once on hardware. Not yet done: the full 43-run repeat schedule (B11, B07 and B16 repeats beyond what ran) and any approved, non-provisional profile. Talking point: the contract held on real hardware first time, which says the runtime is sound, but only a repeated run measures how close the timing margins sit.
- **Repeats completed** (27 Nov, run `week2-direct-ef30efa-20261127T031212Z`). F11 and F14 ran twice more (the only gap in the approved 43-run schedule), all passing with near-identical timing (F11 attempt 2 about 370 ms, F14 replay about 5 ms). F21 across its three runs: 602 to 603 ms to the deadline error, margins 150 ms either side. Talking point: the late-result and reset paths are stable to a few milliseconds on hardware, but F12a, the one case with a known tail risk, was run once and still needs repeats if we want to bound that risk.

## Week 2 board evidence corrected after review (27 Nov)

- **Finding.** The independent review found that the preflight service time was one sample: four of five probe requests were refused because the probe timeout equalled the helper's request-validity cap. The driver was fixed (probe below the cap, preflight fails on any refusal or fewer than five samples) and the service-dependent scenarios were rerun on the boards with the approved probe size (100 reconnects) and warmup (10): service p50 47.6 ms instead of 49.1, every derived margin and every result unchanged.
- **Honest scope.** All 31 scenarios passed once with the 43-run schedule complete, on a provisional profile. F17 and F20 are workstation only, the handoff estimate was measured on an idle Pi over loopback, and three package checks are nominally breached by scenario design (F12a commits 40 ms before C, F10a attempt 2 takes 294 ms, the F8 scenarios pad the local service to 400 ms) and go to the owner for review without changing any check.
- **Talking point:** an independent reviewer reading the raw traces caught what a green summary hid; the fix is a gate that fails on a short sample, not a better number.

## Reproducibility

- **Independent recomputation** (27 Nov, 2026). `src/reproduce.py` recomputed every headline number in these docs from the raw run traces (295 passes, 5 mismatches). All five were corrected in the docs: per-repetition p50 spread up to 1.46 ms rather than 0.3 ms or less, CUDA 4.1x over six CPU threads (not 4x), 36.3 to 40.9 percent borrowed overlap at 16/s, and 60.8 to 65 and 60.8 to 68 percent for the heavier foreground. **Talking point:** every quoted number can be rebuilt from raw evidence by an independent tool, and the check found real errors, so we fixed the docs, not the data.

## Policies milestone merged (27 Nov)

- **What was merged.** Policies B0 to B5, the route-cost estimator and reply-timing tracker, the helper guards, the separate-process foreground stream, the evaluation harness, a resumable board driver and the evidence reproduction tool, in one `--no-ff` merge. The suite passes at 396 tests. It is described as implemented and workstation-verified with a fake-service model. The board stage was not run, and the held-out split, scoring and any setting freeze wait for the owner's decisions (OD1 to OD5).
- **Review findings worth telling.**
  - A merge of two reviewed branches produced a failing test that neither branch had: the Week 2 test built its arguments by hand and the policies work added three fields. A semantic merge conflict needs the merged tree tested, not just each side.
  - A fixture cap of 64 dedup keys silently limited several sweep points, so the upper end of the tradeoff curves was limited by the ledger, not by the policy. The sweep now reports every refusal reason per point and the cap is sized from the offers.
  - The foreground stream's script mode still published idle heartbeat snapshots, so the stale-signal and dispatch-recheck scenarios could not be produced and the foreground-aware policy would have admitted work it should refuse.
  - The reproducibility tool was itself reviewed: it wrote a file into saved evidence, breaking its own promise never to modify it. It was fixed with a test that hashes every run directory before and after, and the tool was then rerun read-only against the real evidence with the evidence hash unchanged.
- **Reproducibility result.** After corrections, the tool recomputes 299 checks from raw traces; the slide deck's CUDA speedup, earlier 4.0, now says 4.1 (100.65 / 24.78 = 4.06).
- **Talking point.** Every merge was a `--no-ff` merge with a conventional message, every branch was deleted after merging, and every claim in the record points to a run ID that a script can recompute.

## Week 3 board-stage owner approvals (29 Nov)

- **Approved, all provisional.** The owner approved OD1, OD2, OD3 and OD5 as recommended in the Week 3 plan. OD4 (the freeze of held-out settings) stays open, so nothing is frozen and no setting is final.
- **OD1, the board parameter package.**
  - Deadline and freshness 250 ms, offered rate 8 per second.
  - Foreground 100 ms period with 40 ms jitter, 100 ms deadline and in-flight cap 2 for the main arms; the 50 ms period regime for the B3 arms.
  - B3 window 1000 ms, allowance grid 0, 100, 200 and 400 ms plus the no-allowance reference.
  - B4 estimates from measured service times with a 5 ms margin.
  - Estimator window 16, minimum 4 samples, quantile 900 permille, stale after 2000 ms; Nano estimate 54.7 ms; the approved Week 2 test-profile runtime limits.
  - One repeat, 30 s requester arms, 300-job foreground schedules.
- **OD2, quality rule and split.** IoU at least 0.5 against non-crowd person annotations, crowd regions ignored and crowd-only images excluded. Calibration 200 and held-out 300 images with distinct seeds, smoke IDs excluded, Week 1 profiling images only in calibration. The score threshold is not chosen yet: it is proposed from the C4 table on the calibration split for the owner to approve.
- **OD3, analysis rules.** Per-repeat paired deltas in percentage points with their mean and min-max over at least 3 repeats, no significance claims, and disrupted arms excluded and repeated once as `-aN` with the exclusions reported.
- **OD5, outage behaviour.** Keep the tested Week 2 behaviour, so no code change.
- **Talking point.** Approving a calibration package while leaving the freeze open lets the board stage run without turning any provisional number into a result.

## Week 3 board run approvals, values and stages (29 Nov)

- **Approved, all provisional.** Nothing is frozen and OD4 stays open. The owner approved OD1 (the recommended parameter package) with the extra values below, OD2 with the seeds and threshold, OD3, OD5, the B4 arms and the stage list for the board run.
- **Extra OD1 values.** E3 57 ms; base B3 allowance 200 ms; state port 50071; stale-arm pause 10 s to 20 s into the arm; clock timing margin 100 ms plus a 10 s after-phase; B-1 smoke on the main regime; Nano estimate 55 ms.
- **OD2 seeds and threshold.** Split seeds 20261129 (calibration) and 20261130 (held-out). The C4 score threshold 0.35 is recorded as the approved proposal for the calibration split, not as a frozen setting.
- **OD3 and OD5.** Paired deltas with mean and min-max, disrupted arms excluded and repeated once as `-a1`. The tested outage behaviour stays, with no code change.
- **B4 arms.** The primary B4 arm uses the derived values. A labelled ONNX-only sensitivity arm (foreground estimate 30 ms) is always reported next to it, never in place of it.
- **Stages.** B-0, B-2, B-2S, B-3, B-1 and B-4 with `--budget-min 135`; the run is resumable.
- **Talking point.** The board numbers from this run are calibration only and measured at one repeat, so they carry no significance claims and are not held-out results.

## Week 3 board run: owner instructions and outcome (29 Nov)

- **Clock fix before the run.** The first board attempts failed because the Pi and Jetson wall clocks were 56.9 years apart (the Jetson has no battery clock). The owner allowed setting the Jetson clock once to UTC, re-adding the Jetson UDP 123 allow-from-the-Pi rule pair and `chronyc makestep` on the Pi, before any measured window. A preflight check that the Pi to Jetson wall offset is under 1 s now guards this.
- **Pi dropout instruction.** The owner reported the Pi was off the laptop hotspot for a while during the run and told us to treat it as an infrastructure fault: find the overlapping arms, rerun them as `-aN`, exclude the originals and do not change the checker or any rule to make `par-nano` pass. Evidence (journal, uptime, boot ID, arm times) is in `docs/week3-board-results.md`: only `b2-b0` overlapped an ssh timeout (repeated and passed); `par-nano` did not overlap one, so it stays excluded with a read-only analysis.
- **Resume approved, B-4 run.** The owner approved resuming for B-4. Resuming exposed two driver bugs (a failed preflight overwrote the resumable state, and the preflight probe reused a closed wire run ID), fixed in `135515e`.
- **Talking point.** The first real board session found four driver bugs and one testbed state problem that the workstation layer could not show, each with a test added; the results stayed provisional and the evidence of every excluded arm is kept.
- **par-nano third attempt (owner instruction, 29 Nov).** The owner said: "Try the par-nano arm once more, and diagnose why exactly did it fail. I would prefer not to exclude it, but without any post hoc fix." Run as `b1-par-nano-a2` with identical settings, plan, deployment and revision, then cleaned up. It is a third attempt, beyond the plan's one repeat, at the owner's direction. Result: FAIL again, `unobserved_send` 20 (expected 0); earlier attempts 33 and 30. The arm stays excluded under the pre-declared rule.
- **par-nano 4th attempt (owner instruction, 29 Nov).** The owner said: "try running the failed par-nano arm once more to see if the same behavior is observed again." Run unchanged as `b1-par-nano-a3` (same run, plan, deployment, revision `885595b`, checker and expectation 0), after the owner power-cycled the Pi. Result: FAIL again, `unobserved_send` 41 (earlier 33, 30, 20); all 41 are replies to withdrawn attempts, only OK and CANCELLED statuses, no Wi-Fi events in the Pi journal for the window. The same behaviour is observed; the arm stays excluded. Nothing was reclassified or relaxed.
- **Finding.** Every unobserved send (33, 30, 20, 41) is a helper reply sent for an attempt the requester had already withdrawn after the local Nano won; none is a lost reply, a join defect or a network fault (statuses are only OK and CANCELLED, wired direct link). The checker's default expectation of 0 comes from the sequential Week 2 rule and the board scenario file never set one for par arms; only the workstation VP3 scenario allows up to 4. The helper completes cancelled work (81, 86 and 69 discarded results), the designed losing work. Full accounting in `docs/week3-board-results.md`.
- **Not changed.** The checker, the expectation (still 0), the policy code, every approved setting and rule, and the exclusion status. Driver changes only: the opt-in `--extra-attempt ARM` flag (`e37071f`, tested) and its extension to name a later extra attempt `-a3` (`588f1d9`, tested; the first version allowed only `-a2`), which touch no checker, policy or evaluation rule. Open for the owner: whether a par-nano expectation should allow replies to withdrawn attempts (a rule change, to be approved and applied to a new, separately labelled run, not to these four).
- **Talking point.** Calibration only, MEASURED, one arm and four attempts with no accepted result, no significance claims. The diagnosis shows the parallel variant costs helper work by construction (29 to 37 percent of dispatched helper work in these arms was discarded), which is the tradeoff to report, not a policy failure.

## Held-out freeze and fault-run design (29 Nov)

- **OD4 approved.** The calibration package is frozen as the pre-declared held-out settings (250 ms deadline and freshness, 8/s in bursts, 30 s arms, score threshold 0.35 at IoU 0.5, seeds 20261129 and 20261130, the estimator and runtime values, B3 window 1000 ms and estimate 57 ms, B4 margin 5 ms). The full record, with the owner's words verbatim, is `docs/week3-heldout-freeze.md`.
- **Design choices made by the owner.** Two foreground conditions, MAIN (100 ms period, 40 ms jitter) and HEAVY (50 ms steady); B3 at 100, 200 and 400 ms in every block with no operating point selected; B4 primary plus the labelled ONNX-only arm in every block; every policy arm paired with its own control; three blocks per condition; OD3 analysis. HEAVY uses per-regime B4 estimates derived before any held-out data: 47 ms primary and 29 ms ONNX-only, with stale 50 ms and publish 10 ms unchanged.
- **Predicted before the run.** The idle-admission check fails for B4 in both conditions (116 and 109 ms against 100) and holds for the ONNX-only arm (92 and 91 ms). The replay predicts B4 admission of 38 percent (MAIN) and 11 percent (HEAVY), and 87 and 92 percent for the ONNX-only arm; calibration showed the boards admit fewer requests than the replay (27.6 and 53.0 percent in MAIN).
- **par-nano rule (prospective).** An unobserved send in a parallel arm is allowed only for a remote attempt the requester withdrew after the local result won; any other is still a violation. It applies to new, separately labelled E4 arms only, and the four calibration attempts stay excluded.
- **No deadline.** The owner removed the clock-based stop rule: the full design runs to completion in the interleaved order (block 1 MAIN, block 1 HEAVY, block 2 MAIN, block 2 HEAVY, E4, block 3 MAIN, block 3 HEAVY), disrupted arms repeat once, and nothing is skipped for time. Estimated board time about 5.7 h at the measured arm rate, 8.1 h at the planning rate.
- **Talking point.** Every held-out setting, the run order, the offered images per block, the per-arm policy digests and the admission predictions were fixed and published before a single held-out image was fetched, so the comparison cannot be tuned to its own results.

## Held-out board run: outcome (29 Nov)

- **Run.** The frozen rev 3 design ran to completion on the boards at revision `458fa0f` in one session of about 4.6 hours: B-0, all six E3 blocks (108 arms, 54 pairs, all accepted), E4 (20 of 22 arms accepted), E4-W (six contract cases passed). No reboot, clock fault, link drop or power-mode change, and no code, rule or value changed during the run.
- **Repeats and exclusions.** Three E3 arms (`main-b1-B2`, `main-b2-B5`, `main-b3-B2`) failed their first attempt on one unobserved send each and passed their one repeat. `e4-una-B5` and `e4-tmo-B5` failed twice on `retry_gate` and stay excluded (correctness finding, no third attempt).
- **Finding 1 (E3).** The three unobserved sends are a deadline-boundary race: the remote-first policy had a 102.8 ms remote timeout, the helper wrote its reply 0.1 to 1.2 ms before its own waiter deadline while the Pi's client deadline expired, so the Pi never saw the reply and fell back locally with about 40 ms to spare. Not a withdrawal, not a lost reply; the default expectation of 0 does not tolerate that boundary.
- **Finding 2 (E4).** The B5 `retry_gate` failures come from a 1 ms inconsistency: the requester gates a retry on a fixed 100 ms estimate while policy arms log 101 ms (estimate plus validation), and B5's 147 ms local reserve leaves only 100 to 103 ms of wait, so 1 or 2 of 240 retries fall in the band. Not a safety defect; a recording inconsistency that breaks the checker's exactness assumption. Fixing it would be a post hoc change and was not made.
- **Result.** Borrowing the Jetson did not improve the requester at this load: local-only B0 had the highest timely-useful rate in both conditions and every borrowing arm cost foreground tail and slack (the foreground never missed a job). Foreground-informed B4 kept the tail at its control by borrowing little (36 percent of offers in MAIN, none in HEAVY, against 38 and 11 predicted); the B3 allowance admits about 20, 42 and 77 to 83 percent with the useful rate flat and the tail cost saturating by 200 ms. Parallel Nano fallback kept the requester useful under unavailability, blackhole and expiry (about 93 against 47 percent for sequential), and the prospective withdrawal rule explained every unobserved send of the new par-nano arms. All comparisons are block-paired within-block differences labelled separated or "not separated at n=3", and a separation is a lead (about 4 of 40 appear by chance).
- **Talking point.** Everything was fixed before the first held-out image existed, so the null result for offloading and the foreground-protection result for B4 cannot have been tuned; the two checker findings are reported as found, with the evidence kept, rather than patched. Full numbers: `docs/week3-heldout-results.md`.

