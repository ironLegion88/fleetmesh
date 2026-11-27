# FleetMesh: final deck and report structure

**Approved by the owner (27 Nov 2026):** the structure and Q1 to Q4 as recommended (demo after slide 8; the three breaches ruled acceptable scenario-design breaches; structure frozen assuming the board policy comparison does not run before the talk).

This is for the owner to approve before the final fold. Nothing in the deck, dashboard, simulation viewer or report has changed yet. Section 0 is the part to approve, and it takes about 10 minutes to read. Sections 1 to 5 are the detail the fold works from.

Sources: `fleetmesh/docs/decisions-and-talking-points.md`, `performance-profiling.md`, `runtime-acceptance.md`, `policy-evaluation.md`, `reproducibility.md`, `checkpoint-1/specification.md`, `checkpoint-1/architecture-and-contracts.md`, the current `presentation/deck/slides.json` and `report/build.py`.

## 0. Approve

**The story in one line.** A Pi can borrow a nearby Jetson's GPU under a per-request deadline and fall back to running locally. We measured when borrowing pays and what it costs the helper, built a runtime whose failure behaviour holds on real boards under fault injection, and made every number recomputable from raw traces.

**Rules for both deck and report.** No week labels anywhere: it is told as one project. Every claim carries one tag: MEASURED (boards, with a run label), SIMULATED, PROTOTYPE, or IMPLEMENTED (built and tested, not yet a board result). Every claim slide has a one-line limit at the bottom. Unfinished work appears once, on the Future Work slide and in the Future Work section.

### Slides at a glance (15:00 talk, then 5:00 Q&A)

| # | Slide | Single point | Tag | Time | Clock |
| --- | --- | --- | --- | --- | --- |
| 1 | FleetMesh | Borrow a neighbour's GPU under a deadline, or fail safely | framing | 0:25 | 0:00 |
| 2 | The problem | Offloading is a three-way trade, and low utilisation is not lendable capacity | framing | 0:40 | 0:25 |
| 3 | Architecture and time budget | The Pi chooses where to run and the Jetson decides what to accept; one outcome per request before C | IMPLEMENTED | 0:55 | 1:05 |
| 4 | Testbed and clock bound | Matched inputs, and a 2 ms bound whose method was fixed before the data | MEASURED | 0:50 | 2:00 |
| 5 | CPU vs CUDA | Only the accelerator makes borrowing pay (4.1x), and then host stages are half the time | MEASURED | 0:45 | 2:50 |
| 6 | Load and the knee | About 16/s served in full, knee at 16 to 20/s, and overload fails fast | MEASURED | 0:50 | 3:35 |
| 7 | Constrained link | At 10 Mbit/s the bottleneck moves to the network (3.9/s) | MEASURED | 0:35 | 4:25 |
| 8 | Does borrowing hurt the helper? | At the tested loads it cost tail latency, not deadline misses (0.0 pp) | MEASURED | 0:55 | 5:00 |
| 9 | Live demo | When the helper dies, the fallback still meets every deadline | PROTOTYPE | 3:30 | 5:55 |
| 10 | The runtime: failure semantics | Expiry, one retry on UNAVAILABLE only, attach or replay without re-dispatch | IMPLEMENTED + MEASURED | 0:55 | 9:25 |
| 11 | Testing the tests | 31/31 scenarios on the boards, mutation testing, review, 299 recomputed checks | MEASURED | 0:50 | 10:20 |
| 12 | Six policies, one harness | B0 to B5 are built on the runtime; the board comparison has not run | IMPLEMENTED | 0:35 | 11:10 |
| 13 | Fleet simulation | The mechanism at fleet scale; the foreground damage shown is an upper bound | SIMULATED | 1:45 | 11:45 |
| 14 | Future work | Six items, once | planned | 0:40 | 13:30 |
| 15 | Takeaways, then Questions | Three numbers: 4.1x, 0.0 pp, 31/31 and 299 | recap | 0:25 | 14:10 |
| | Reserve for transitions | | | 0:25 | 14:35 to 15:00 |

The total is 875 s plus a 25 s reserve. The demo and the simulation keep the budgets the owner set (3:30 and 1:45). If the talk runs late, slides 7 and 12 can be dropped (Section 4).

### Owner questions (each with a recommendation)

1. **Run-ID prefixes.** The evidence directories are named `week1-...`, `week2-...` and `week3-...`. *Recommend:* show short labels (R-LOAD, R-RT and so on) everywhere visible. Keep the full IDs verbatim only in the report's evidence key, in Appendix A and in deck tooltips, with the note "the prefixes are run-series directory names". Renaming them would break the reproduction tool and the audit trail. *Alternative:* a neutral alias table. That gives the same result for more fold work.
2. **Demo position.** *Recommend:* after slide 8, so the measured numbers come before the demo, and the demo's closing line ("no dedup, no bounded queue, no retry") leads into the runtime slide. *Alternative:* right after the architecture slide, as a hook. That loses the handoff and puts the prototype before the evidence.
3. **The three nominal per-value breaches** (F12a commits 40 ms before C against a 100 ms check, F10a attempt 2 takes 294 ms against 100 ms, and the F8 scenarios pad local service to 400 ms). *Recommend:* rule before the fold and accept them as breaches that the scenario design causes, with no check changed (5 minutes). Slide 11 then says "accepted as scenario-design breaches". Without a ruling it says "disclosed, under owner review". The structure works either way.
4. **The board policy comparison before the talk.** *Recommend:* freeze this structure on the assumption that it does not run. If OD1 to OD5 are approved and at least 90 minutes of board time remain, its result replaces the content of slide 12 in the same 0:35 and leaves Future Work. Nothing else moves.

Optional owner action: take a phone photo of the two boards and the cable for the polaroid on slide 4 (5 minutes). Without one, the existing drawing stays.

### The path

Approve this file → the Planner writes the timed speaker script → the Reviewer checks the claims → the owner does a voice pass → the Implementer folds the deck and report → QA gates and Reviewer content gate → the owner rehearses twice → the owner approves release. Owner time is about **2 h 15 min in four sittings** (Section 4).

## 1. Deck, slide by slide

**Evidence labels shown on slides.** Full IDs appear only in tooltips and in the report key.

| Label | Run | Label | Run |
| --- | --- | --- | --- |
| R-CPU | `week1-cpu-warm-c0c22b3-20261126T205636Z` | R-PAIR | `week1-paired-c0c22b3-20261126T235708Z` (8/s), `...20261127T003015Z` (16/s) |
| R-CUDA | `week1-jetson-accel-3fea0df-20261126T212015Z` | R-PAIRH | `week1-paired-c0c22b3-20261127T014355Z` (50 ms foreground) |
| R-XP | `week1-smoke-xprov-c0c22b3-20261126T214407Z` | R-RT | `week2-direct-ef30efa-20261127T025722Z`, `...030448Z`, `...031212Z`, `...032107Z` |
| R-CLK / R-CLK0 | `week1-clock-20261126T205355Z` / `...201632Z` | R-POL | `week3-workstation-e0be2ca-20261127T042129Z` (harness exercised, not a result) |
| R-LOAD | `week1-load-pilot-20261126T214615Z` | R-REPRO | `reproduce-20261127T044414Z` (299 PASS) |
| R-CONS | `week1-constrained-c0c22b3-20261127T010554Z` | DEMO | `demo-live-20261126T2344Z-steady-remote`, `...2346Z-helper-kill`, `...2352Z-contrast` |

Each block below gives the point, the evidence, the visual (in the Canva zine style of `STYLE.md`: kraft paper, maroon cut letters, die-cut stickers, polaroids, tape, stamps, marker doodles), the ML-systems depth, the likely professor questions with one-line answers, and the slide's limit line.

**S1 FleetMesh (0:25).** *Point:* A Pi borrows a nearby Jetson's GPU under a per-request deadline, or falls back to running locally; we measured when that pays and proved the failure behaviour on boards. *Evidence:* framing, plus a legend of the stamps used all talk (MEASURED, SIMULATED, PROTOTYPE, IMPLEMENTED). *Visual:* the existing cover; halftone cutouts of the Pi and the Jetson joined by a drawn cable; the four stamps thump in one by one. *Depth:* provenance tags as a reproducibility discipline. *Q:* Why these boards? *A:* The Pi 5 is a CPU-only requester and the Orin Nano is the smallest board with a real GPU, so the CPU-versus-accelerator question sits inside the testbed.

**S2 The problem (0:40).** *Point:* Remote can be faster, but transfer and queueing can make it late or lost, and the helper's own deadline-bound work pays for what it lends. *Evidence:* framing; the two outcome metrics from the specification: timely useful inference over all offered requests, and the change in the foreground miss rate in percentage points. *Visual:* split layout; three torn cards, FASTER / LATE OR LOST / HELPER HURT, with `!!` and `?` doodles. *Depth:* offload tradeoffs (the MAUI and Neurosurgeon lineage); tail latency at scale. *Q:* Why not always offload to the faster device? *A:* A late answer is worth nothing and the helper's own job pays, so we measure both sides. *Q:* Why divide by all offered requests? *A:* Refusals, expiries and overflows stay in the denominator, so a policy cannot look good by dropping work.

**S3 Architecture and the time budget (0:55).** *Point:* The Pi chooses where to run (placement) and the Jetson may still refuse (admission). Each observation gets exactly one terminal outcome, committed strictly before C = min(deadline, freshness) on the Pi's monotonic clock. The helper expires work on its own clock from the remaining budget it was sent. *Evidence:* IMPLEMENTED and verified on the boards (R-RT); the contracts document. *Visual:* the existing architecture art with a request token animated Pi → gRPC → bounded FIFO (slot icons) → result. Under it, the budget bar from R to C, with a taped "local reserve + handoff" segment at the end. *Depth:* deadline-aware scheduling; admission at the resource owner; separate clock domains, with no cross-host timestamp subtraction; bounded queues. *Q:* Why doesn't the helper use the Pi's timestamps? *A:* They are different clocks. The Pi sends a remaining budget and the helper reads its own monotonic clock at entry. *Q:* Why unary gRPC? *A:* One attempt carries one identity and one deadline, so retry and dedup can be checked per attempt. *Limit:* two devices, one model family, stationary.

**S4 Testbed and the clock bound (0:50).** *Point:* Matched JPEG bytes and pinned models on both boards, and a 2 ms relative clock bound whose error model was fixed before the data. An earlier error model was picked after seeing a result; that choice was disclosed and reversed. *Evidence:* MEASURED R-CLK (2 ms, 145 samples per board, 12 min). Every later trial bounded at 1 to 3 ms (33 in R-LOAD, plus R-PAIR and R-CONS). The smallest cross-host margin is 2.18 s, so the 10 percent limit is 218 ms. *Visual:* polaroids of the boards and the CAT6A cable; three clock-model cards: half-span 4 ms and full-span 7 to 16 ms stamped REJECTED, drift-based 2 ms stamped ADOPTED, and a 5 ms line in marker. *Depth:* clock-synchronisation bounds (chrony offset, root delay and dispersion, drift times source age); fixing the method before the data. Deadlines use monotonic clocks; wall time is only for shared starts and coverage checks. *Q:* Why not PTP? *A:* Only relative alignment within 10 percent of a 2.18 s margin is needed, and no deadline uses wall time. *Q:* Why not internet NTP? *A:* Cloudflare's best root delay was about 164 ms against a 5 ms budget. *Q:* What is in the 2 ms? *A:* The maximum Pi offset error (0.2 ms), plus 37.6 ppm drift times the worst source age of 47.7 s. Collector latency is reported, not charged. *Limit:* relative alignment only, not UTC.

**S5 CPU vs CUDA (0:45).** *Point:* The Jetson CPU ties the Pi (Tiny p50 100.7 against 103.7 ms). CUDA gives 24.8 ms, **4.1x** faster than six CPU threads, and decode, preprocess and postprocess then make up about half the service time. *Evidence:* MEASURED R-CPU (640 samples per configuration), R-CUDA (2178 of 2178 node events on CUDA, no CPU fallback), R-XP (maximum differences 3.4e-4 in confidence and 1.2e-4 in coordinates, against a 1e-3 tolerance). *Visual:* the existing bars; a big "4.1x" sticker; a CPU TIES stamp across the two CPU bars; a torn note "ORT 1.31.1: no kernel image for this GPU, 1.32.0 works". *Depth:* accelerator vs CPU; Amdahl's law (once the model is fast, the host path dominates); checking which execution provider actually ran, since silent CPU fallback is a known trap; TF32 numerics, hence equivalence within a tolerance. *Q:* Why not TensorRT? *A:* It adds 2.4 GB, and with the model stage only about half the time, Amdahl caps its gain; it is future work. *Q:* Is part of the 4.1x an ONNX Runtime version effect (1.22 vs 1.32)? *A:* Possibly in part. A CPU profile on 1.32 would settle it, but the ONNX stage alone is about 7x faster. *Q:* How do you know it ran on the GPU? *A:* The ORT profiler put every node event on CUDA. *Limit:* 25 W mode, one model, different ORT versions for CPU and CUDA.

**S6 Load and the knee (0:50).** *Point:* The CUDA helper answered every request up to about 16/s. The knee is between 16 and 20/s, and overload shows as fast `RESOURCE_EXHAUSTED` refusals, not as queueing or timeouts. *Evidence:* MEASURED R-LOAD: a 12-step ramp and a 21-trial sweep in 3 balanced blocks. Success was 99.9 percent at 16.1/s, 97.3 percent at 20/s and 50.3 percent at 32.3/s, with no timeouts, expiries or client overflow. *Visual:* the existing knee layout with the knee circled in marker; REFUSED stamps falling past 20/s; a stopwatch sticker reading 52 → 39 ms. *Depth:* admission control and load shedding (a fast refusal is backpressure that leaves the Pi time to run locally, while a queue turns overload into missed deadlines); capacity measured with balanced blocks; DVFS (latency falls as load rises, and the helper's worker p50 drops from 47 to 31 ms). *Q:* Why not queue at the helper? *A:* A queue turns overload into lateness. The runtime does have a bounded FIFO, but work that expires in it leaves without running the model. *Q:* Why does latency fall with load? *A:* The GPU clock was seen moving between 306 MHz idle and 918 MHz under load. The cause was not isolated, so estimators must not use the busy-state 25 ms for sparse requests. *Q:* Why not more client workers? *A:* Client in-flight peaked at 2 of 4, and the refusals come from the helper. *Limit:* helper alone (no foreground), one worker, one session.

**S7 Constrained link (0:35, can be dropped).** *Point:* At 10 Mbit/s with +20 ms on the Pi's uplink, the bottleneck moves from the helper to the network. Completions saturate near 3.9/s and p50 grows from 52 to about 510 ms, while the helper sees only OK attempts and its worker time stays about 47 ms. *Evidence:* MEASURED R-CONS: 4, 8, 12.8 and 16/s, 3 blocks; success falls from 88 to 24 percent; NTP unshaped, clock bound 1 to 2 ms; shaper removal verified 3 of 3. *Visual:* the knee layout with a second line (normal against constrained); a drinking-straw doodle squeezing the request stream; a NOT HELPER ADMISSION stamp on the failures. *Depth:* the network decides the offload trade (a 154 KB mean request gives an arithmetic ceiling of about 8/s); bottleneck analysis; why placement needs a route-cost estimate, not just compute speed. *Q:* Why 3.9/s and not 8? *A:* Unexplained. Candidates are netem rate accounting with delay, TCP behaviour with +20 ms and a 1000-packet queue, and partial transfers. It is quoted as this configuration's ceiling only. *Q:* Where do these refusals come from? *A:* They have no matching helper attempt, so they are client or transport side; the source was not isolated. *Limit:* one shaping configuration, one direction.

**S8 Does borrowing hurt the helper? (0:55).** *Point:* At the tested loads, borrowing cost the Jetson's foreground tail latency, not deadline misses. *Evidence:* MEASURED R-PAIR (8/s and 16/s borrowed into a 100 ms-period foreground, 24 arms): 0 of 300 misses in every arm, so 0.0 pp. Foreground p95 rose from 51 to 57-60 ms at 8/s, and 36-44 percent of borrowed GPU executions overlapped foreground ones. MEASURED R-PAIRH (50 ms period, about half the GPU): steady +0.00 pp; variable +0.11 pp (23 against 24 of 900). All of those misses are in-flight-cap overflows, about 2.6 percent in *both* arms. Steady p95 went from 44 to 47-48 ms and p99 from 46 to 52 ms, with 61-68 percent overlap. *Visual:* paired bars, helper-only against shared, all at zero; a giant "0.0 pp" sticker; a tail ribbon on the p95 bar; an animated GPU timeline strip with maroon foreground blocks overlapping ochre borrowed blocks. *Depth:* a controlled paired design (same schedule, alternating order, balanced repeats, helper-only control); interference as a pp change over all scheduled jobs; tail latency against miss rate; concurrent GPU use across processes leaves headroom; a null result reported as a result. *Q:* Isn't 0 pp just a loose deadline? *A:* Partly. The deadline is 4x the 25 ms service time, which is why we report the tails and say we have not yet found where borrowing hurts. *Q:* Did they really overlap? *A:* Helper traces on one clock show the overlap percentages above. *Q:* Is it significant? *A:* There were three balanced repeats, and +0.11 pp is inside the repeat spread of one request in 300. We claim no effect detected at these loads, not no effect. *Limit:* one foreground model and deadline, 25 W, two foreground rates.

**S9 Live demo (3:30).** *Point:* When the helper dies, the fallback path keeps every request inside its deadline; the Pi alone collapses under overload. *Evidence:* PROTOTYPE of the fallback idea on the real boards. DEMO recordings are demo recordings, not controlled evidence. *Beats* (RUNBOOK timing unchanged):
- 0:00 LIVE band and PROTOTYPE stamp; FALLBACK at 6 req/s, about 52 ms.
- 0:30 LOCAL, about 103 ms, then REMOTE.
- 1:00 Kill the helper: about 104 ms, every deadline met, worst request 172 ms.
- 2:00 Restart the helper: remote returns about 5 s after it reports ready.
- 2:30 Replay the contrast recording: LOCAL at 12 req/s has a 1.44 s median with 1 of 60 on time, while REMOTE stays about 48 ms.
- 3:15 What it is not (no dedup, no bounded FIFO, no retry), then hand over to S10.

*Visual:* the dashboard, with the stamp text "DEMO PROTOTYPE, not the reviewed runtime". *Depth:* graceful degradation inside a deadline budget; queueing collapse when utilisation exceeds 1 (12/s x 0.103 s ≈ 1.24); failure detection and recovery time. *Q:* Why 5 s to recover? *A:* The recording shows 5.3 s after the helper reported ready. The prototype relies on gRPC reconnection, which was not tuned or isolated. *Q:* Is this the tested runtime? *A:* No; the next slide is. *Fallback:* the Replay switch or the MP4 backup, with no time change.

**S10 The runtime: failure semantics (0:55).** *Point:* The real runtime makes every failure path explicit: bounded admission; expiry on the helper's own clock; one budget-gated retry, only on `UNAVAILABLE`; dedup that attaches to running work or replays a result without re-dispatching; and a fallback reserve that includes a handoff estimate. *Evidence:* IMPLEMENTED, MEASURED R-RT:
- F11 (reset after admission): attempt 2 `ATTACHED` in 369-377 ms across runs.
- F14: `REPLAYED` in 4.8-5.2 ms.
- F21 (late result): `REMOTE_FAILED` at 602-603 ms against a 600 ms deadline.
- Preflight: handoff overshoot p99 3.19 ms (estimate 25 ms), reconnect p99 2.23 ms (allowance 10 ms).
- The retry design was settled by experiment (spike S0): a same-channel retry reached the helper 2 of 20 times without waiting for the connection to be ready and 20 of 20 with it. That was on Windows loopback, and the behaviour was re-checked on the Linux boards.

*Visual:* one observation's budget bar with stamps dropping in sequence. Row 1: UNAVAILABLE → RETRY (same identity, attempt 2) → ATTACHED. Row 2: REPLAYED. Row 3: EXPIRED → LOCAL. *Depth:* idempotency keys (run ID, request ID); exactly-once-style commit with at most one borrowed dispatch per key; timeouts never retry, because a timeout does not prove inference stopped; tombstones after expiry; non-preemptible GPU work charged until it physically completes; explicit refusal reasons as backpressure. *Q:* Why not retry on `DEADLINE_EXCEEDED`? *A:* The helper may still be running the request, so a retry would double the work and eat the local reserve. *Q:* Is this exactly-once? *A:* Each observation gets exactly one committed outcome and each key at most one borrowed dispatch. Wasted work is possible, and it is charged and recorded, so this is exactly-once-style, not distributed exactly-once. *Q:* What if the helper restarts and loses its table? *A:* A restarted helper refuses the closed run (F18, `FAILED_PRECONDITION`). *Limit:* test-provisional profile, not frozen; the handoff estimate was measured on an idle Pi.

**S11 Testing the tests (0:50).** *Point:* The contract holds on hardware under fault injection, and both the tests and the quoted numbers were themselves checked. *Evidence:* MEASURED R-RT and R-REPRO:
- All 31 catalog scenarios passed on the boards, the 43-run repeat schedule is complete, and the trace checker is clean on every trace.
- Fault injection used a proxy (refuse, reset, blackhole, delay) plus hooks behind a flag.
- Mutation testing: the first helper tests killed 5 of 16 mutants and the requester core 17 of 20; after the fixes, 53 of 56 were killed.
- Independent review found real defects before they reached the boards:
  - The helper recorded the wrong entry time and admitted work that had already expired.
  - A call with no gRPC deadline was admitted.
  - The board driver would have bypassed the fault proxy.
  - The preflight service time was based on one sample instead of five.
- 299 checks were recomputed from raw traces. Five documentation errors were found and fixed, and the evidence was not modified.

*Visual:* the cards layout: a "31/31" stamp; a mutant cutout reading "53/56 KILLED"; a receipt reading "299 RECOMPUTED"; a band reading "REVIEWER IS NEVER THE AUTHOR". *Depth:* fault injection; mutation testing as a measure of test adequacy; trace-based invariant checking, with the contract as an executable spec; reproducibility from raw evidence with a read-only guarantee (evidence hashed before and after); a semantic merge conflict, which means the merged tree itself must be tested. *Q:* What does the checker check? *A:* One terminal outcome per observation, commit strictly before C, no dispatch after expiry, retry only on UNAVAILABLE and within budget, and the queue and dedup bounds. *Q:* Does once per scenario bound the tails? *A:* No. The triple repeats vary by a few ms, and F12a's tail is unmeasured. *Q:* Did anything fail? *A:* Three per-value checks are nominally breached by scenario design (Q3 in Section 0). *Limit:* one pass per scenario except the repeats; F17 and F20 have workstation evidence only.

**S12 Six policies, one harness (0:35, can be dropped).** *Point:* B0 to B5 run on the verified runtime, with a route-cost estimator, helper guards and a resumable board harness. The board comparison has not run. *Evidence:* IMPLEMENTED and verified on the workstation (R-POL, with a fake-service model, labelled "harness exercised, not a result"); 396 tests. The board stage is written and gated on OD1 to OD5. *Visual:* six sticker tickets, B0 to B5, each with a route icon; a CONSERVATIVE stamp on B4; NOT RUN ON BOARDS tape across an empty results polaroid. *Depth:* static, estimate-driven and admission-guarded scheduling; a recheck at dispatch, because the guard's earlier check can go stale before work starts; stale signals; exploration (a policy that never probes never learns the helper's reply time); evaluation design (calibration and held-out split, freeze before comparing, paired controls). *Q:* Which policy is best? *A:* That has not been measured on the boards, and I won't pick a winner from the simulator. *Q:* Why is B4 conservative? *A:* It assumes the foreground runs serially, while the measured GPU ran both workloads concurrently without misses. *Limit:* workstation curves are not results.

**S13 Fleet simulation (1:45).** *Point:* At fleet scale the simulation shows the mechanism: remote-only saturates the helpers, and informed admission keeps timeliness high at a small simulated foreground cost. **The simulated foreground damage of the always-borrow policies is an upper bound driven by an assumption. The measured pairs contradict it at light load.** *Evidence:* SIMULATED, seeds 1 to 3, calibrated from R-CPU, R-CUDA and R-CLK0. City rush hour: B0 84.3 %, B1 37.6 %, B2 96.8 % (+53.2 pp), B3 97.4 % (+4.4), B4 97.2 % (+2.1), B5 98.7 % (+94.4). The lab-pair scenario mirrors the testbed: every remote policy reaches 100 % (B4 99.9 %) at 0 pp, which matches the measurements. *Beats:*
- 0:00 SIMULATED stamp, then open the measured-versus-assumed panel for 10 s.
- 0:20 Replay city rush hour, B5 then B4.
- 1:00 Helper failure at t=60.
- 1:25 Caveat card and the lab-pair agreement.

*Visual:* the simulation viewer, plus a taped card next to the foreground counter: "UPPER BOUND: assumes one shared queue. Measured: 0.0 pp at 8 and 16/s." *Depth:* discrete-event simulation; calibrated against assumed inputs; validating the model against measurement (it agrees on the lab pair and is contradicted on contention); using simulation to choose experiments. *Q:* Why trust it? *A:* Not for magnitudes. It matches the boards where that can be checked, and where it does not, the talk says so. *Q:* Why keep it? *A:* It shows saturation and the value of admission at a scale two boards cannot reach. *Limit:* 3 seeds and no confidence intervals; B3 and B4 untuned; the Nano fallback is counted as fully useful.

**S14 Future work (0:40, cap 0:45).** The held-out board comparison of B0 to B5 (needs OD1 to OD5); tighter foreground regimes to find where borrowing hurts; TensorRT; policy experiments on the constrained link; the parallel-race and smaller-model (Nano) fallback experiments; a Wi-Fi comparison. *Visual:* a torn to-do list on a clipboard sticker with empty tick boxes. *Q:* What first? *A:* A tighter foreground regime: it turns the null result into a measured tradeoff and gives B3 and B4 something to separate.

**S15 Takeaways (0:25), then Questions.** Three stamps:
- "4.1x: only the accelerator makes borrowing pay."
- "0.0 pp: at the tested loads borrowing costs tail latency, not misses, and overload fails fast."
- "31/31 and 299: the failure semantics hold on hardware, and every number recomputes."

**Backup slides (untimed, after Questions):**
- BK1: clock options table
- BK2: scenario coverage by specification row, with the three breaches
- BK3: constrained-link table
- BK4: paired table
- BK5: review and mutation findings
- BK6: simulation inputs, measured against assumed
- BK7: OD1 to OD5 and the delegated-approval rule
- BK8: the multi-agent workflow under usage limits

**Where each ML-systems concept appears:**

| Concept | Slides |
| --- | --- |
| Deadline-aware scheduling | S3, S10, S12 |
| Admission control and load shedding | S3, S6 |
| Backpressure | S6, S10 |
| Tail latency | S6, S8 |
| Offload tradeoffs with a measured knee | S2, S6, S7 |
| Accelerator vs CPU | S5 |
| Clock-synchronisation bounds | S4 |
| Idempotency and exactly-once-style retry | S10 |
| Fault injection | S11 (shown live in S9) |
| Mutation testing | S11 |
| Reproducibility | S1, S11 |

## 2. Report outline (about 20 pages, the same length as the current draft)

| Section | Pages | What it states | Figures and tables |
| --- | --- | --- | --- |
| Title, abstract | 0.75 | The question; the testbed; the findings as on S15; the policies are built but the board comparison has not run; the simulation is labelled, with its caveat; 299 checks | |
| 1 Introduction | 1.0 | The problem, the research question, four contributions (measured characterisation, runtime proven under fault injection, policy engine and harness, reproducibility), how to read the tags | T1 evidence key (all labels in Section 1 above) |
| 2 Where FleetMesh fits | 0.5 | The current references [1] to [4] and [10]. Add serving-with-SLO work (for example Clockwork, Clipper) only if the owner reads it first | |
| 3 System design | 2.0 | Roles; wire contract; time budget and commit point; admission, queues, expiry; retry and dedup semantics with the S0 spike; clocks; the policies. Tagged IMPLEMENTED | F1 architecture, F2 time budget (add the handoff reserve), T2 policies |
| 4 Testbed and method | 1.5 | The testbed; input pinning; the profiling method; clock qualification with the three options and the decision; controls (balanced blocks, paired controls, failed attempts kept) | T3 clock models, F3 clock bound, T4 condensed commissioning log |
| 5 Measured characterisation | 3.5 | 5.1 CPU vs CUDA; 5.2 provider agreement; 5.3 load and knee; 5.4 constrained link; 5.5 foreground interference; 5.6 summary | T5 profiles, F4 profiles, T6 sweep, F5 load, T7 constrained, **F6 new** normal vs constrained, T8 paired, **F7 new** paired misses, tails and overlap, T9 summary |
| 6 Runtime correctness on the boards | 2.0 | Scenario catalog and fault injection; 31/31 and 43 runs; timing stability; preflight probes; the three breaches; what may not be claimed | T10 coverage by specification row, T11 per-value checks, **F8 new** timelines for F11 attach, F14 replay, F12a fallback (from traces) |
| 7 Policies and the evaluation harness | 1.0 | B0 to B5 on the runtime; the estimator; the B4 guard; the harness and board driver (budget gate, resume, clock rules); what the workstation layer is and is not; not run, pending OD1 to OD5 | |
| 8 Fleet simulation (SIMULATED) | 1.25 | Inputs, measured against assumed; results; the upper-bound caveat; the lab-pair agreement | T12 inputs, T13 city results, F9 tradeoff with a measured 0 pp marker |
| 9 Demo prototype | 0.5 | As now, without week labels | |
| 10 Verification, review and reproducibility | 1.25 | Review findings; mutation testing; the reproduction tool (299 checks, 5 corrections, read-only guarantee); the agent workflow under usage limits; git | T14 review findings, T15 condensed decision record |
| 11 Limitations | 1.0 | The list in Section 5, plus a coverage matrix for specification rows S1 to S10 (measured, workstation only, or not run; the Reviewer verifies each status at the fold) | T16 coverage |
| 12 Future work | 0.4 | The six items on S14, once | |
| 13 Conclusion | 0.4 | The three takeaways, plus the next concrete experiment | |
| References, Appendix A (reproducibility index with full run IDs and commands), Appendix B (all simulation scenarios) | 2.5 | | T17, T18, the timely and foreground simulation figures (moved here) |

## 3. Corrections the final fold must apply

Line numbers are those in the current worktree.

1. **CUDA speedup 4.0 → 4.1x.** In `presentation/deck/data/results.json:9`, set the value to 4.1 and the text to "100.65 / 24.78 = 4.06". In the notes at `slides.json:43`, change "4.0 times" to "4.1 times". The report's computed values already print 4.1. Then rerun `python -m fleetmesh.reproduce --deck-data ... --report-data ...` and expect 0 MISMATCH.
2. **p50-spread wording.** In `report/build.py:120` (Table 3), `:136` (Section 5.1) and `:245` (decision table), change "0.3 ms or less" to "0.18 to 0.90 ms, up to 1.46 ms for Jetson Tiny at one thread". The same applies to any new script text.
3. **Recovery: 5 s, never 3 s.** Every mention reads "about 5 s after the restarted helper reports ready (5.3 s in the recording)". The current files already say 5 s (`results.json:17`, `RUNBOOK.md:34,55`, `build.py:237`). The gate covers new text.
4. **Simulation caveat.** Add it to the S13 notes (`slides.json:71`), the viewer next to the foreground number (`sim-view/app.js` near line 510) and its panel (`:583`), and report Section 8 (`build.py:214, 227, 230`) plus the simulation figure captions. The wording: the always-borrow foreground damage rests on an assumed shared FIFO; it is an assumption-driven upper bound that the measured paired runs (0.0 pp at 8 and 16/s) contradict at light load.
5. **Week labels, visible text only.**
   - `slides.json` lines 8, 9, 19, 20, 24, 34, 42, 64, 71, 76, 78, 87, 88, 89, 93, 94 and 100.
   - `demo/static/index.html:171`: the stamp becomes "not the reviewed runtime".
   - `sim-view/index.html:25` and `app.js:583`: "Week 1 numbers" becomes "measured numbers".
   - `RUNBOOK.md:3,31,36`.
   - `build.py` lines 43, 52, 76, 83, 179, 201, 216, 230, 234, 254, 263, 269, 273, 279, 294 and 343 (lines 65, 68, 325 and 330 are run IDs, governed by Q1).
   - Run IDs stay as decided in Q1. Code comments may stay.
6. **Replace PENDING.**
   - `build.py:130` (the "have not run" sentence) and the callout at `:182-186` become new Sections 5.4 and 5.5.
   - The deck knee slide (`slides.json:45-51`) and foreground slide (`:53-59`): fill `load_capacity`, `load_knee`, `fg_miss_alone`, `fg_miss_borrowed` and `fg_delta` in `results.json`, and change the tags to MEASURED.
   - Delete the limits slide line "Load capacity, knee and foreground effect are pending".
7. **Statements that the runtime or policies are not built.** Rewrite `build.py:43` (scope), `:52` (abstract), `:82-83` and `:90` (PLANNED captions), `:105`, `:292-295` (the roadmap section becomes Section 12, Future work), `:300` (conclusion; its "next evaluation" question is now answered) and `:343` (footer). In the deck: change the architecture tag "Runtime: design"; the roadmap slide becomes S12 with no week chips; its contract box moves to S10.
8. **Report Section 5.6.** Align the latency-trend wording with the profiling doc: the GPU clock was observed at 306 to 918 MHz and the cause was not isolated. Drop "Week 2 will need" (`build.py:179`).
9. **Review table (`build.py:257-264`).** Add P1, P2 and P3, the demo review, the one-sample preflight, the semantic merge conflict, the 64-key dedup cap, the script-mode heartbeat, and the reproduction tool writing into evidence. Remove "Week 2" from the existing row.
10. **Evidence key (`build.py:61-71`).** Add R-PAIR, R-PAIRH, R-CONS, R-RT, R-POL, R-REPRO and DEMO. Extend `refresh_data.py` to read the new tables from `reproduction.json`, not from hand-typed values, so the reproduction gate covers them.
11. **Mutation figure.** Quote only "53 of 56 killed after fixes (from 5 of 16 and 17 of 20)". The record says "the remaining one is equivalent" while 3 mutants survived. Reconcile this with the Reviewer before saying anything about survivors.
12. **Decisions card (`slides.json:87`).** "Week 2 retry and channel behavior" becomes "retry and channel behaviour".

## 4. Order, roles, owner time, gates, fallback

| Step | Who | Output | Owner time |
| --- | --- | --- | --- |
| 1 | Owner | Approves this file and answers Q1 to Q4 | 10 min |
| 2 | Planner | Exact script for each slide, in the `slides.json` notes. Header line: `[budget, start-end, max words]` at 140 words per minute (25 s → 58 words, 35 s → 82, 40 s → 93, 45 s → 105, 50 s → 117, 55 s → 128). The demo and simulation scripts are timed beats. Backup notes hold the Q&A one-liners | none |
| 3 | Reviewer (fresh, given the docs, not this file's conclusions) | Checks every scripted claim against its run label | none |
| 4 | Owner | Voice pass, then one read-aloud with the pace bar | 30 min |
| 5 | Implementer | Deck fold (corrections 1 to 12, S7, S8, S10, S11, S12 and S14 content, a second line on the knee layout, the S10 timeline art), the viewer and demo strings, the report rewritten from Planner-drafted text, F6 to F8, `refresh_data.py` | none |
| 6 | QA | Gate G2 below | none |
| 7 | Reviewer | Gate G3: no claim beyond its evidence, all tags present, limits stated | none |
| 8 | Owner | Skims the folded deck and the report PDF | 30 min |
| 9 | Owner | Rehearsal 1 in replay mode; fix list; rehearsal 2 with live boards (RUNBOOK checklist) | 40 min + 15 min board bring-up on the day |
| 10 | Owner | Approves the course release | 10 min |

**Gates.**
- **G1:** the script passes the Reviewer.
- **G2 (mechanical):**
  - The reproduction tool gives 0 MISMATCH with both `--deck-data` and `--report-data`.
  - A grep of visible deck, viewer, dashboard and report text finds no "Week", "PENDING", "4.0x", "0.3 ms or less" or a "3 s" recovery.
  - Slide budgets sum to 900 s, and every slide has a tag.
  - The deck renders at 1440x810 without overflow.
  - The report builds to PDF at about 20 pages.
- **G3:** the Reviewer's content check.
- **G4:** both rehearsals finish within 15:00, and each slide is within 10 s of its budget.

**If preparation time is short (owner has under 1 hour).**
- Apply corrections 1 to 12 to the existing deck only:
  - fill the knee and foreground slides;
  - add one combined runtime-and-testing slide (cards layout, 1:45 total);
  - turn the roadmap into Future Work.
- Run the demo in replay mode.
- Script only S8, S9, the runtime slide and S13.
- In the report, make these changes and keep the rest:
  - replace the PENDING callout with the constrained and paired subsections;
  - rewrite the abstract, scope line and conclusion;
  - add Section 6 from `runtime-acceptance.md`, using tables only and skipping F6 to F8;
  - make Section 10 Future Work.

**If the talk runs late on stage.** Drop S7 and say its point in one sentence on S6. Compress S12 to one sentence on S13. Cut the simulation to 1:15. If the boards fail, the demo switches to Replay with no time change.

## 5. Honest limits (each one stated on its slide and in report Section 11)

- Two boards, one direct link, one model family, 25 W, one ambient condition, evidence from about two days. No claim generalises beyond this testbed.
- The clock result supports relative Pi-to-Jetson alignment only, not UTC. It was qualified on the unshaped link, and every shaped trial was qualified again.
- CPU and CUDA profiles used different ONNX Runtime versions (1.22.0 and 1.32.0). Cross-provider agreement rests on two smoke images and three runtime pairs, none with an empty detection.
- The knee was measured with the helper alone and one worker. The fall in latency under load is not explained beyond the observed GPU clock changes.
- The constrained-link ceiling (3.9/s against an 8/s arithmetic ceiling) is unexplained, the refusal source was not isolated, and only one shaping configuration and direction were tested.
- Foreground: "0.0 pp" holds only at a 100 ms deadline with 10/s and 20/s foregrounds. The point where borrowing starts to hurt was not found.
- Runtime:
  - the profile is test-provisional, not frozen;
  - most scenarios ran once (43 runs in total);
  - F12a's tail is unmeasured;
  - F17 and F20 have workstation evidence only;
  - the handoff estimate was measured on an idle Pi;
  - three per-value checks are nominally breached by scenario design.
- Policies: there is no board comparison, and the held-out split and scoring are pending (OD2). Workstation curves come from a fake device that serialises work, which is the opposite of the measured GPU, so they are not results. B4 is conservative by construction, and a policy that never probes never learns.
- Simulation: assumption-driven (shared FIFO); its foreground damage is an upper bound contradicted at light load; 3 seeds and no confidence intervals; B3 and B4 untuned; the Nano fallback counted as fully useful.
- Demo: a prototype with no dedup, bounded FIFO or retry. Its recordings had metadata added by hand and are not under `runs/`. Its local reserve is a running average.
- Process: the work was done by an agent workflow under usage limits. The owner made the decisions, and the delegated approvals were bounded and recorded.

**Never say:**
- "borrowing does not hurt the helper" (say "at these loads");
- "10 Mbit/s supports 3.9/s";
- any policy is best;
- "exactly-once execution";
- "UTC-aligned";
- anything that quotes a workstation curve or a simulated foreground number as measured;
- "settings frozen".
