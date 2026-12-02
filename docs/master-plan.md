# FleetMesh master plan

**Status: approved 2026-11-30; blocks D to I are PLANNED.** This plan replaces the week-based milestone structure of the [Checkpoint 1 plan](checkpoint-1/implementation-and-evaluation-plan.md) with logical blocks. Only the structure changes: the work already done, its evidence and its run IDs stay exactly as they are. New contributors start at [START-HERE](START-HERE.md); the old labels are mapped in [label mapping](label-mapping.md); superseded planning material is indexed in [the archive](archive/README.md); the experimental design for the next evaluation blocks is in [breadth and stress experiments: design outline](experiments/breadth-experiments-design.md).

Labels used here: **MEASURED** (physical boards, with a run ID), **SIMULATED**, **IMPLEMENTED** (built and tested, not a board result), **PLANNED**, **DERIVED** (computed from MEASURED values), **PREDICTION** (written down before the data that tests it). A board-time figure is an estimate unless it names a run.

## 1. What FleetMesh is

FleetMesh measures when offloading pretrained object detection from a constrained requester (Raspberry Pi 5) to a helper (Jetson Orin Nano) pays off, and what it costs the helper's own periodic foreground inference. The requester replays COCO images and chooses local or remote execution under a deadline; the helper decides independently whether to admit each borrowed request. The runtime contract, six placement policies (B0 to B5), two fallback variants and the evaluation method are built and tested; the held-out comparison has run on the boards. The [specification](checkpoint-1/specification.md) (S1 to S10) defines what Checkpoint 1 must show.

## 2. Decisions that stand

| Decision | Date | Rationale |
| --- | --- | --- |
| The weekly structure (Week 1 to Week 4) is replaced by blocks A to I. Only the structure changes. Run IDs with `week1-`, `week2-` and `week3-` prefixes are immutable evidence identifiers; new runs use block names. | 2026-11-30 | Every "week" ran inside 26 to 29 Nov 2026 and the prefixes name tool families rather than calendar weeks (for example `week2-workstation-*` runs dated 29 Nov). The labels no longer describe the work; the identifiers are cited by traces, digests, tools and docs and cannot change. |
| The two B5 retry-gate cells (`e4-una-B5`, `e4-tmo-B5`) stay excluded. No third attempt runs. This supersedes the post-run decision of 29 Nov that allowed third attempts. | 2026-11-30 | The [diagnosis](week3-findings-diagnosis.md) (section 1) found a recording-precision gap (the retry is gated on 100 ms and logged with 101 ms), not a safety defect; four of the five flagged retries are offer 0, so an unchanged third attempt would almost certainly be flagged again. Any later B5 fault arm is a new, separately labelled arm under its own design (Block D5), never a third attempt of these cells. |
| The report and deck are folded only on explicit request. Block H is parked. | 2026-11-27, reaffirmed 2026-11-30 | The fold should happen once, from a locked state. |
| The report and deck were folded from the board results (calibration, held-out comparison, policy-level fault runs). Experiments run later update them only on request. | 2026-12-01 | The held-out comparison closed the evidence the report and deck needed; the earlier text described the board comparison as not run. |
| The monitoring view of the real runtime (S10) is on hold until all other work is done. | 2026-11-30 | The evaluation blocks change what the view must show. |
| The complete refactor of names (docs, headings, help text, template names) comes last, after every other block. | 2026-11-30 | Renames touch paths that tools, tests and frozen records use; doing them last avoids breaking work in progress. See [label mapping](label-mapping.md) for what may never be renamed. |
| Git history is not rewritten. | 2026-11-30 | Commit subjects with week labels stay; history is evidence of how the work was done. |
| Breadth experiments get full, extensive coverage with no deadline; quality comes first; the aim is experimentation on behaviour (where each policy starts to hurt, how, by how much, and whether it can be avoided), not more baselines. | 2026-11-30 | The held-out comparison measured one operating point (8 offers/s, 250 ms deadline, wired link) where the foreground never missed a job; the plan's experiment E3 axes (load, deadline, network, foreground) were not varied. |
| Frozen means frozen. A change after the first arm of a frozen design is labelled post hoc and kept apart from the measured results. | 2026-11-29 (OD4) | Settings tuned on the data they are tested on cannot support a claim. |
| Peer-to-peer topologies without infrastructure access points (no router or access point in the path) are a planned extension: ad hoc Wi-Fi (IBSS), Wi-Fi Direct, mesh routing (802.11s, batman-adv style) and other direct radio links. The single-pair part is F.6 (AP-less link), a further level of the D4 link-condition factor, run only after the access-point Wi-Fi level (F.1). The many-node part is a Block I research direction (private archive document 11, section 5). Neither is part of the first phases. | 2026-11-30 | A deployed fleet of heterogeneous nodes cannot assume a router or access point; the borrower-helper contract has to hold on links that nobody manages. The access-point result (F.1) alone does not show how peer links behave (rate adaptation, contention, hidden terminals, loss, asymmetric delay), and the many-node questions (discovery, multi-hop paths, partitions, clock alignment, shared-medium broadcast) have no single-pair answer. Access-point first, then AP-less, so the two are never duplicated. |
| Shared controls in D4: own adjacent helper-only controls for lender-harm confirmation and for grids G2 and G3, shared controls elsewhere, each foreground regime validated on Phase 0 helper-only repeats. | 2026-11-30 | Shared controls cut D4 board time by about a third where exchangeable, but the confirmation arms and the grids that cross foreground regimes need the control beside the treatment. This departs from the frozen D2 pairing rule (each arm against its own control), so it applies only to new designs. |
| The 100 ms remote-attempt floor at the tight requester deadlines (100, 80, 60, 50, 40 ms): run both variants as separately labelled arms (about 60 extra arms, about 3 h). The shipped behaviour is the primary result. | 2026-11-30 | The floor is the frozen remote attempt estimate, not a clamp in code. Measuring the shipped behaviour answers what the system does; the no-floor variant shows what the policies could do at 100 ms and below. |
| Deadline-boundary race checker rule: prospective only, adopted for D4 and D5 after D5.3 has measured the rate. Every other unobserved send stays a violation. | 2026-11-30 | A rule written before the rate is known would be tuned on what it is meant to judge. D2 and D3 verdicts are never re-judged. |
| Sudo for link shaping: one scripted install, verify and restore of the shaping handle, approved as a runbook step and logged in the sudo log. The same applies to the Wi-Fi setup and the later AP-less mode switch (F.6). | 2026-11-30 | Per-level approvals add no safety over one reviewed, logged script and would interrupt each ladder. |
| Wi-Fi access point: a dedicated, isolated access point on a fixed 5 GHz channel. | 2026-11-30 | The laptop hotspot used for management has dropped out before, and shared radio traffic would confound the link factor. |
| Publishing the frozen design inputs: only byte-identical files listed in the digests. Files that carry access details stay private and are marked as such. | 2026-11-30 | Scrubbing a file changes its digest and so breaks the frozen record. |
| Image sets and window lengths are routine: calibration images for Phases 0 and 1, the 300 held-out images with block rotation for Phases 2 and 3 and D5, and 60 s windows for lender-harm confirmation. | 2026-11-30 | The calibration images stay free for design-time work; the held-out images are used only where a result is reported. Longer windows give the lender-harm tail enough samples. |
| D3 shape and timing: three blocks with 10 warm-up calls each for helper, requester and foreground, and a throttle flag counted as a disruption; the start lead is 60 s in D3 and 30 s in D4 and D5 if the shake-down shows readiness within 15 s. | 2026-11-30 | D3 stays comparable with the frozen D2 design apart from warm-up; a shorter lead saves about 15 percent of D4 and D5 time once readiness is shown. |
| Retry-gate recording fix applies prospectively from D0 (recording only); the two D2 cells stay excluded, and new B5 fault arms in D5 are labelled separately. Contract-changing mitigations in D5 are approved per variant, starting with a B4 timeline that models concurrent GPU execution. | 2026-11-30 | Reclassifying D2 would change a recorded verdict; each contract change needs its own evidence. |
| The helper model for E.1 is the official YOLOX-S ONNX of the release already pinned, pinned with digests after the Nano quality table. D4 is the full programme as the target, with the core programme (about 50 h) as the first commitment, re-estimated after Phase 1. | 2026-11-30 | The YOLOX-S file needs no new source; the board time of the full programme is large enough to be staged. |
| The held-out session used the applied recommendations of OQ1 to OQ11 listed in the freeze (section 12); no per-question confirmation was recorded. The freeze document's chance-rate statement is corrected by a dated erratum line only, and executed `week3-*` runbooks and task lists are indexed by pointer rather than moved. | 2026-11-30 | The values used are the evidence; the freeze and the files that frozen records cite by path never move. |

## 3. Blocks at a glance

| Block | Scope | Status | Key evidence or document |
| --- | --- | --- | --- |
| A | Foundations and measurement: testbed, clocks, artifacts, CPU and CUDA profiles, load, constrained link, paired foreground trials | Done | [Testbed setup](testbed-setup.md), [performance profiling](performance-profiling.md) |
| B | Runtime: contract, helper admission, requester state machine, fault tools, trace checker, 31 of 31 acceptance scenarios on the boards | Done | [Runtime acceptance](runtime-acceptance.md), [architecture and contracts](checkpoint-1/architecture-and-contracts.md) |
| C | Policies and evaluation method: B0 to B5, the fallback variants, guards, harness, split, scoring, analysis rules, reproduction tool | Done | [Policy evaluation](policy-evaluation.md), [reproducibility](reproducibility.md) |
| D | Policy evaluation: D1 calibration (done), D2 held-out baseline (done, cold-start caveat), D0 instrumentation, D3 warm-started baseline, D4 breadth and stress, D5 failure points and mitigations | D1, D2 done; D0, D3 to D5 PLANNED | [Held-out results](week3-heldout-results.md), [diagnosis](week3-findings-diagnosis.md), [design outline](experiments/breadth-experiments-design.md) |
| E | Models, quality and workload realism | PLANNED | [Block E](#block-e-models-quality-and-workload-realism-planned) in section 4 |
| F | Single-pair extensions: Wi-Fi (access point), AP-less link, TensorRT, MAXN power mode, stricter COCO scoring, thermal correlation | PLANNED | [Block F](#block-f-single-pair-extensions-planned) in section 4 |
| G | Evidence, reproducibility and documentation, ending with the name refactor | In progress (this restructure) | [Block G](#block-g-evidence-reproducibility-and-documentation) in section 4 |
| H | Deliverables: report, deck, demo, monitoring view | Report and deck folded 2026-12-01 (issue #15); later updates on request; S10 on hold | [Block H](#block-h-deliverables-parked) in section 4 |
| I | Directions beyond Checkpoint 1 | Recorded, not scheduled | [Block I](#block-i-directions-beyond-checkpoint-1-recorded-not-scheduled) in section 4; private archive document 11 |

**D0 in the block structure.** One sub-block is added to Block D: **D0, instrumentation and harness extensions**. Warm-up in policy arms, per-arm temperature and throttle recording, the retry-gate and send-path records, link shaping in the board driver, new schedule shapes and the ladder analysis tool are shared prerequisites of D3, D4, D5 and F.5. Placing them in C would reopen a finished block; placing them in each experiment would duplicate them. Two PLAN extensions (a more sophisticated reservation and Jetson queue-depth polling) are placed in D5 as mitigation candidates rather than in F, because they are policy variants whose purpose is to avoid harm found in D4. Everything else follows the block structure recorded in section 2.

**Naming.** Block items are written with a dot (A.1, F.2) except the Block D items D0 to D5 (written without a dot because they name sub-blocks and experiments). Policies are B0 to B5 (no dot), calibration stages are B-0 to B-4 (hyphen), the Checkpoint 1 experiments are written "experiment E1" to "experiment E4", and Week 2 scenarios are F0 to F22. The [label mapping](label-mapping.md) lists every collision.

## 4. Blocks in detail

### Block A: foundations and measurement (done)

Testbed bring-up and matched inference (S1), clock reference and the drift-based bound, artifact and dataset provenance, warm CPU and CUDA profiles, the remote load pilot and sweep, the constrained-link arm, and the paired foreground trials. Evidence: `week1-tenda-c0c22b3-20261126T181830Z`, `week1-clock-20261126T205355Z`, `week1-cpu-warm-c0c22b3-20261126T205636Z`, `week1-jetson-accel-3fea0df-20261126T212015Z`, `week1-smoke-xprov-c0c22b3-20261126T214407Z`, `week1-load-pilot-20261126T214615Z`, `week1-constrained-c0c22b3-20261127T010554Z`, the three `week1-paired-c0c22b3-*` runs.

Measured numbers the later blocks build on (MEASURED): Pi Tiny service p50 / p99 103.7 / 120.6 ms (4 threads); Pi Nano 50.9 / 54.7 ms; Jetson CUDA Tiny 24.8 ms p50; helper worker time p50 47 ms at 4 requests/s falling to 31 ms at 24/s (the GPU idles between sparse requests); load knee between 16 and 20 offered/s with the Week 1 helper; constrained link (10 Mbit/s, +20 ms) ceiling about 3.9 completed/s; foreground whole-job p99 46.22 ms (50 ms steady) and 55.42 ms (100 ms variable); zero foreground misses added by borrowing at 8 and 16/s.

Open items moved elsewhere: the unexplained constrained-link ceiling and the single shaping configuration go to D4 Phase 0; latency decomposition (transfer attribution) is D0.13; the draft status of Week 1 settings and the pending note on the 16/s sweep reference are documentation fixes (G.2).

### Block B: runtime (done)

The wire contract, helper admission (dedup ledger, cache, bounded FIFO), the requester state machine (reserve, retry gate, fallback, single commit), telemetry, the trace checker, fault tools, and the acceptance drivers. All 31 catalog scenarios passed on the boards and the 43-run repeat schedule completed across three driver runs (`week2-direct-ef30efa-20261127T025722Z`, `...T030448Z`, `...T031212Z`); a fourth run (`...T032107Z`) repeated F12a outside the schedule. Reproduced by `python -m fleetmesh.reproduce`.

Open items: the runtime profile keeps its `test-provisional` label because its bytes were frozen into the held-out design (OQ11); F12a's 1 percent tail risk is unmeasured (one run) and F17 and F20 have workstation evidence only (both D5.8); the three nominal per-value breaches (F12a, F10a, F8) were ruled acceptable scenario-design breaches on 27 Nov, which is recorded on the presentation branch and must be recorded in the decision log on `main` (G.3).

### Block C: policies and evaluation method (done)

Policies B0 to B5, the route-cost estimator, the B3 fixed-allowance and B4 foreground guards, the separate foreground process, `seq-nano` and `par-nano`, the workstation harness and board driver, the calibration and held-out split, the frozen scoring rule (person, IoU 0.5, score 0.35), the analysis rules (OD3), the plan generator and checker, `heldout_report` and `reproduce`. IMPLEMENTED and used on the boards in D1 and D2.

Open items: `reproduce` covers Blocks A and B only (G.4); the chance-rate caveat printed by `heldout_report` is wrong (G.2); a fresh clone cannot rebuild the frozen design because its inputs are private (G.6).

### Block D: policy evaluation

#### D1 calibration (done)

`week3-board-885595b-20261129T041620Z`: B4 guard check, the B4 ONNX-only sensitivity pair, the B3 allowance sweep at 0, 100, 200 and 400 ms, smoke arms of every policy and variant, and a reversed repeat. MEASURED, calibration only. The four `par-nano` attempts are excluded permanently; they led to the prospective withdrawal rule. Results: [board results](week3-board-results.md).

#### D2 held-out baseline (done, with the cold-start caveat)

`week3-board-458fa0f-20261129T125002Z`, frozen design rev 3 ([freeze](week3-heldout-freeze.md)), analysis `week3-heldout-analysis-20261129T172922Z`. 108 experiment-E3 arms (54 pairs, MAIN and HEAVY, three blocks), 20 of 22 policy-level fault arms, six contract cases. MEASURED. Results: [held-out results](week3-heldout-results.md); every repeat and exclusion: [diagnosis](week3-findings-diagnosis.md).

What it shows, at 8 offers/s, a 250 ms deadline and the wired link: local-only B0 had the highest timely-useful rate; every borrowing arm cost foreground tail and slack; the foreground never missed a job (0.00 pp in every arm); B4 kept the MAIN tail within +0.14 to +0.47 ms of B0 by borrowing little and borrowed nothing in HEAVY (phase lock); the B3 allowance acts as a rate limiter; parallel Nano fallback kept the requester useful under unavailability, blackhole and expiry.

**Cold-start caveat.** Policy-arm helpers started without a warm-up inference; the first inference took 748 to 808 ms, and 127 of the 129 requests lost in the 54 treatment arms fell at arm start. The useful-rate deficits of the borrowing arms against B0 measure this start-up transient, not a steady-state cost. D3 re-establishes the reference.

#### D0 instrumentation and harness extensions (PLANNED, prerequisite of D3 to D5 and F.5)

Recording-only and harness changes; no policy, guard, contract or frozen value changes. Each is a separate reviewed change with tests.

| Item | What | Size |
| --- | --- | --- |
| D0.1 | Warm-up in policy arms: helper `--warmup N --warmup-dataset`, requester `--warmup N`, foreground count as designed; warm-up count and per-call times in each `run_start` | S |
| D0.2 | Hardware-state sampler per arm (1 s): Jetson thermal zones, GPU, memory and CPU clocks, power mode; Pi temperature, ARM clock and `get_throttled` bits; summary in the per-arm verification record | M |
| D0.3 | Retry-gate record: the retry placement logs the gate's own time, caller wait and estimate, so the checker compares like with like (prospective only) | S |
| D0.4 | Helper send-path record: remaining time at the send and the call's final status, to separate "sent but late" from "never written" | S |
| D0.5 | Schedule shapes: requester phase offset against the foreground anchor; foreground burst regime; recorded phase of each borrowed admission | M |
| D0.6 | Policy and guard pairing override in the board driver (for example B1 requester with the foreground guard) | S |
| D0.7 | Link-condition stage: owned netem handle install, verify and restore per level (the Week 1 procedure moved into the tracked driver), TCP state sampling on the Pi | M |
| D0.8 | Wi-Fi data-link deployment variant (with F.1) | S |
| D0.9 | Ladder design generator and checker in the repository (factor, level, block, derived settings, digests) | M |
| D0.10 | Ladder analysis tool: factors and levels, shared controls, onset rules, hardware-state covariates; foreground-deadline re-scoring of retained traces | L |
| D0.11 | Phase-aware B4 admission replay for pre-registered predictions | S |
| D0.12 | Run-name prefix option for the drivers, so new runs carry block names while the defaults stay unchanged for the existing tests | S |
| D0.13 | Latency decomposition: per-request split of the Pi-observed round trip into transfer, helper queue wait, service and reply, so the constrained-link ceiling and added delay can be attributed (recording only) | M |
| D0.14 | Radio-statistics recorder for wireless levels (with F.1 and F.6): per-arm samples of RSSI, link rate, retries, channel utilisation and interface drop counters, read without privileges where possible; summary in the per-arm verification record (recording only) | M |

Entry: master plan approved. Exit is staged. For D3: D0.1 to D0.4, D0.10 and D0.12 merged with tests, a loopback stand-in of a D3-shaped session passes, and a short board shake-down (about 8 arms on calibration images, about 1 h) confirms warm-up timing, sampler permissions and readiness time. The other items are merged just before the first step that needs them (D0.9 before any D4 freeze, D0.13 and D0.7 before Phase 0, D0.5 before the jitter, burst and phase-lock work, D0.6 before D5.1c, D0.8 with F.1, D0.14 with F.1 and again before F.6, D0.11 before the B4 predictions). Decisions: the D0.3 and D0.4 recording changes, any sudo needed by D0.2 or D0.7.

#### D3 warm-started baseline (PLANNED)

The frozen D2 design (rev 3 E3 part) rerun unchanged except for warm-up (D0.1) and the added recording (D0.2 to D0.4): same settings, conditions, arms, order, held-out offers per block, analysis. It isolates the cold-start effect (D2 against D3, block by block) and becomes the reference cell of every D4 ladder. Pre-registered predictions: B1 against B0 within one image per block; B4's offer-1 loss persists (its cause is a cold refusal round trip on the Pi, not the helper); foreground tail and slack effects unchanged within noise. 108 arms, about 5 h of board time (6.5 h at the planning rate). Decisions: the D3 freeze, warm-up counts, three or five blocks, throttle handling.

#### D4 breadth and stress experiments (PLANNED)

Vary one factor at a time from the D3 reference until a predeclared failure criterion, then cross two factors around the knees. Factors: offered load (4 to 32/s), requester deadline (250 down to 40 ms), network (wired, shaped rate and delay, Wi-Fi), foreground period, deadline, jitter and burstiness. Four phases: Phase 0 characterises each condition and derives its settings without any policy arm; Phase 1 screens every ladder with one block on calibration images; Phase 2 confirms the safe and onset levels with three blocks on held-out images; Phase 3 runs two-factor grids around the knees. The full design, predictions, metrics, stop rules, analysis rules and estimates are in the [design outline](experiments/breadth-experiments-design.md). About 76 h of board time expected for D4 (about 104 h at the planning rate; Phase 3 is recounted in the design outline, section 18, because the foreground-deadline cells of most policies are re-scored offline). At requester deadlines of about 101 ms or less the shipped 100 ms remote-attempt floor makes B3 and B4 drop the remote route; the design outline records the prediction and a decision pending on a labelled no-floor variant.

#### D5 failure points and mitigations (PLANNED)

Where D4 finds a policy hurting the requester or the lender, D5 explains the failure and tests whether it can be avoided. Includes the borrower without a fallback (B1 against B5 under every fault case, each with a no-fault baseline, three repeats; B1 facing a protective lender guard), B4 under phase lock and with phase offsets, the deadline-boundary race rate, fallback variants under stress, the contract tail repeats, and mitigation variants (deadline-aware B3 allowance, B4 timeline that models concurrent GPU execution, requester phase jitter, reserve rule at tight deadlines, queue-depth polling, probing). About 23 h of board time expected (31 h planning), plus implementation of the approved variants.

**D3 to D5 total (including the D0 shake-down): about 104 h of board time expected, about 143 h at the planning rate, about 1,985 arms** (about 113 h, 155 h and 2,147 arms before the Phase 3 recount). A core programme that answers the two main questions on the most important axes takes about 50 h (68 h planning; 55 h and 75 h before the recount). The full scale only makes sense run in stages. Phase 2 and 3 are re-estimated from Phase 1 data at a decision point.

| Item | Entry | Exit | Depends on | Board time, expected (planning) |
| --- | --- | --- | --- | --- |
| D0 | Plan approved | Items merged, stand-in and shake-down pass | none | 0.9 h (1.2 h) |
| D3 | D0 exit; D3 freeze approved | 108 arms accepted or excluded by rule; D2 against D3 report | D0 | 4.8 h (6.5 h) |
| D4 Phase 0 | D3 exit; Phase 0 plan approved | Settings derived per condition and frozen | D3; F.1 for the Wi-Fi level | 7.6 h (11.0 h) |
| D4 Phase 1 | Phase 0 freeze | Every ladder screened; onset levels selected by rule | Phase 0 | 22.2 h (30.9 h) |
| D4 Phase 2 | Phase 1 selection approved | Onsets confirmed with three blocks | Phase 1 | 37.0 h (50.3 h) |
| D4 Phase 3 | Phase 2 exit | Grids around the knees | Phase 2 | 8.8 h (11.9 h) |
| D5 | D3 exit (fault and race parts); D4 onsets (mitigations) | Each failure point explained; each approved mitigation measured | D3, D4 | 22.8 h (30.9 h) |

### Block E: models, quality and workload realism (PLANNED)

| Item | Question | Approach | Entry and dependencies | Board time (rough) |
| --- | --- | --- | --- | --- |
| E.1 Worse but fast requester model against a better helper model | Does offloading pay in output quality for the added latency? | Step 1 (workstation): quality tables for Nano on the calibration split with its own threshold, and for a candidate larger helper model; step 2 (board): CUDA profile of that model; step 3: a pre-registered study of local Nano, remote Tiny and remote larger model, and a placement rule that prefers the better model until the cutoff and falls back to the local result. Kept separate from B0 to B5, which use the same model on both sides on purpose. | F.4 scoring; approval to pin a new model artifact (the official YOLOX-S ONNX of the same release is the natural first candidate); D3 reference | about 1 h profile, 3 to 4 h study |
| E.2 Sporadic expensive computations | What happens when some requests cannot run locally at all (cloud-style offload)? | A second request class that only the helper can serve (heavy model), sparse or bursty arrivals, no local fallback; measured success of that class against lender harm and against routine requests | Multi-model helper (contract and runtime change, size L, maintainer approval); D5 no-fallback results | 4 to 6 h |
| E.3 Realistic workloads | Do the D4 conclusions survive realistic arrival processes and content? | Camera-rate arrivals with drop-if-busy, Poisson and on-off bursts; optionally temporally correlated video frames from a pinned public dataset (licence checked); scenario definitions carried over from the simulation (SIMULATED) turned into board traces | D0.5 schedule shapes; D4 knees | 6 to 10 h |

Exit for E: each study pre-registered, run and reported with the same analysis rules as D4.

### Block F: single-pair extensions (PLANNED)

| Item | Approach | Entry and decisions | Board time (rough) |
| --- | --- | --- | --- |
| F.1 Wi-Fi data link | Commission a Wi-Fi data path (dedicated isolated access point, fixed channel, helper bound to the Wi-Fi address, Pi-only firewall rule, chrony kept on the wired link), then characterise it (latency distribution, throughput ceiling, loss, variance) with B1 load steps. The policy comparison over Wi-Fi is the Wi-Fi level of the D4 network ladder, so it is not repeated here. | Access-point hardware, sudo actions | 3 to 5 h |
| F.2 TensorRT execution provider | Separate environment (the runtime adds 2.4 GB), engine build and cache, cross-provider check against CUDA at the approved tolerance, service profile, then a labelled repeat of the D3 reference with the TensorRT helper | Disk space, package source, sudo, whether the foreground also moves to TensorRT | 2 h setup, 2 to 5 h repeat |
| F.3 MAXN power mode | Change the power mode, profile CUDA service with hardware-state recording, a labelled repeat of the D3 reference, verified return to 25 W | Sudo; whether a reboot is needed (to be read from the board, not assumed) | 1 h, plus 2 to 5 h repeat |
| F.4 Stricter all-class COCO scoring | One-to-one matching, precision and recall per class with explicit crowd and ignore handling, computed offline from the retained `app_terminal` winner detections (all classes, up to 100 per result, detector floor 0.1). Pre-declared before it is computed; applied to D2 and D3 as a labelled secondary analysis. | Definition approved before computation | none |
| F.5 Thermal correlation | Per-arm temperatures, clocks and throttle flags (D0.2) against service-time medians and tails across D3 to D5; an optional heat-soak arm within the boards' own limits | D0.2 data | 0 to 2 h |
| F.6 AP-less link (peer-to-peer, no router or access point in the path) | Extends the Wi-Fi characterisation with a peer link between the two boards: ad hoc Wi-Fi (IBSS) or Wi-Fi Direct, the first of which the hardware supports. It is a further level of the D4 link-condition factor (D4 link ladder, after the Wi-Fi level), not a new experiment family. Characterise first with B1 load steps, as F.1 does: latency distribution, throughput ceiling, loss, variance, plus the peer-link effects an access point hides (rate adaptation, contention, hidden terminals, link loss, asymmetric delay between directions). The policy comparison on the peer link is the AP-less level of the D4 network ladder, so it is not repeated here. **Instrumentation:** D0.14 radio statistics (RSSI, link rate, retries, channel utilisation) recorded per arm, in addition to D0.7 TCP state sampling and D0.13 latency decomposition. **Prerequisites:** a Wi-Fi interface on both boards that supports ad hoc or Wi-Fi Direct mode (to be read from the boards, not assumed); a dedicated clean channel, with a scan before and after each session; no sudo in sub-processes, with the privileged mode switch and address setup written as one approved runbook step (install, verify, restore, logged) like the link-shaping handle; chrony kept on the wired link. **Relationship to F.1:** the access-point level is measured first and F.6 reuses its drivers, deployment variant (D0.8) and analysis; F.6 adds only what differs without an access point, so nothing is duplicated. Multi-node and multi-hop topologies are not in F.6; they are Block I. | F.1 and the D4 Wi-Fi level done; D0.14 merged; boards confirmed to support the mode; privileged setup approved as a runbook step; channel choice approved | 3 to 5 h characterisation (placeholder; no estimate for the policy level) |

Optional extension placements: the plan's "repeat over Wi-Fi" is F.1 plus the D4 Wi-Fi level; AP-less links are F.6 plus the AP-less level of the D4 link factor, after F.1; "more sophisticated reservation" and "Jetson queue-depth polling" are D5 mitigation candidates; "stricter all-class COCO" is F.4; TensorRT is F.2.

### Block G: evidence, reproducibility and documentation

| Item | What | Status |
| --- | --- | --- |
| G.1 | Onboarding and structure: START-HERE, this master plan, label mapping, archive folder and guide, repository map and README links | Applied (closes issue #6) |
| G.2 | Stale statements fixed across the docs and two code strings; the fix list is the body of the issue "docs: correct stale statements after the block restructure" | Text fixes applied with G.1; the two code strings are tracked in a separate issue |
| G.3 | Decision log on `main`: the 30 Nov decisions, the 27 Nov ruling on the three nominal breaches, the superseded git rule, the confirmation status of OQ1 to OQ11 | PLANNED |
| G.4 | Reproduction of the held-out headline numbers from raw traces (extend `reproduce` or add a held-out section driven by `heldout_report`), and a pinned-evidence check before any change to `profiling` or `profile_summary` | PLANNED |
| G.5 | A private errata index for run READMEs with stale status text (evidence directories are never edited) | PLANNED |
| G.6 | Publish the frozen design inputs that carry no access details, byte-identical and listed by digest (scrubbing a file breaks its digest), so a fresh clone can verify the frozen design | Approved 2026-11-30 (byte-identical digest-listed files only); PLANNED |
| G.7 | Evidence layout and index: `runs/` grouped by purpose with a resolver (`src/run_layout.py`), a generated private `runs/INDEX.md` and a journalled, reversible migration ([evidence layout](evidence-layout.md)); then a public evidence index: run families, what each proves, where it is cited | Layout and private index done 2026-11-30 at `3855223`; public index PLANNED |
| G.8 | Test-suite count quoted only from a fresh run; optional CI for the unit tests | Decision pending (CI) |
| G.9 | Complete name refactor (doc files, headings, help strings, template names, with link and test updates), never run IDs or recorded strings | Last, after every other block including H and S10 |

### Block H: deliverables (parked)

H.1 report fold and H.2 deck fold: done on 2026-12-01 (issue #15). The branch `feat/presentation` was brought up to date with `main` by a merge, and the report and deck were rewritten around the completed study (characterisation, runtime verification, held-out comparison and policy-level fault runs). H.3 demo prototype and the simulation travel with them. H.4, the monitoring view (S10), starts only after every other block. Experiments run later (D3 onwards) update the report and deck only on explicit request.

### Block I: directions beyond Checkpoint 1 (recorded, not scheduled)

Broadcast a job to several helpers and keep the first valid response (compute waste on otherwise idle nodes); confirm-then-execute assignment to one helper (an added round trip); negotiated guaranteed-compute contracts between helper and requester, with priority for nodes that have no fallback and for nodes that need a better model; heterogeneous multi-node networks; and peer-to-peer topology and discovery for many nodes without infrastructure access points (ad hoc Wi-Fi, Wi-Fi Direct, 802.11s and batman-adv style mesh routing, other direct radio links). The peer-to-peer direction covers neighbour discovery, multi-hop relaying against direct links, partition and churn tolerance, how admission, deadlines and the freshness bound behave over multi-hop paths, clock alignment without infrastructure time sources, broadcast and first-responder over a shared medium against unicast assignment, and negotiated guarantees over lossy links; it builds on the single-pair AP-less link (F.6) and is recorded in archive document 11, section 5. Each is written up with mechanism, hypothesis, falsifier, what the single-pair evidence already says and a minimal experiment in the private knowledge archive (document 11). Parts that can be measured on one pair (the latency cost of confirm-then-execute; two requester classes sharing one helper) can be promoted into E or D5 by a maintainer decision.

## 5. Recommended order

Ordered by value per hour of board time, so that each stage answers a question before the next one is paid for.

1. **No board time:** G.2 and G.3 (documentation and the decision log); W3, the foreground-deadline re-scoring of the D2 traces, which answers the 0.00 pp question for 7 of the 9 policy arms (every arm except B4 and B4-onnx); W1 (feasibility map refined with the D2 trace distributions), W4 (harness runs of the reserve band, the 122 ms edge and `NO_FEASIBLE_ROUTE`), W7 (queueing sketch of the current helper), F.4 (stricter COCO scoring), E.1 step 1 (Nano quality table).
2. **A minimal D0** (D0.1 to D0.4, D0.10 and D0.12), then the board shake-down and **D3**, about 6 h. Nothing else runs on the boards before D3, because D3 is the reference of every later comparison.
3. **D5.1a** (the borrower without a fallback under faults) and **D5.3** (the deadline-boundary race), about 3.5 h; both need only D3 and the recording items.
4. **D4, one ladder at a time, Phase 1 then Phase 2:** requester deadline, then offered load, then foreground deadline (B4 and B4-onnx only; the other arms are re-scored), then foreground period, then the grids G1 and G3, then D5.1c. This is the core programme, about 50 h (68 h planning).
5. **Link rate**, **F.1** (Wi-Fi commissioning) together with the Wi-Fi level, then **added delay**. **F.6** (AP-less link) only afterwards, as a later level of the link factor; it is not part of the first phases.
6. **F.3 and F.2** as labelled repeats at a knee level.
7. **Last:** foreground jitter, bursts, D5.5 (phase lock), D5.7 (fallback variants under stress) and D5.6 (mitigations), then E.2 and E.3.

Best value per hour: W3, D3, the requester-deadline ladder and D5.1a. Lowest value per hour: D5.6, the jitter, burst, delay and loss ladders, grids G4 and G5, and five-block D3. The full scale (about 1,985 arms and 104 h expected; 2,147 arms and 113 h before the Phase 3 recount; D5 is exactly 452 arms) only makes sense run in stages, with a re-estimate after Phase 1.

Remaining D0 items are merged just before the first step that needs them (section 4, D0). **H** starts on request, **H.4** after everything else, **G.9** last. The boards are a single shared testbed, so board work is serial; workstation work runs in parallel with it.

## 6. Decision points

Decided on 2026-11-30 and recorded in section 2: the master plan and blocks, shared controls, the 100 ms remote-attempt floor, the deadline-boundary race rule, sudo handling for link shaping, the Wi-Fi access point, publishing the frozen design inputs, image sets and window lengths, the D3 shape and start lead, the retry-gate recording fix, per-variant mitigations, the E.1 helper model and the scope of D4.

Still to be decided, each when it is reached: D0 recording changes; the D3 freeze; each D4 phase freeze and the Phase 1 level selection; for F.6, whether the boards' Wi-Fi interfaces support ad hoc or Wi-Fi Direct mode, the dedicated clean channel, and the privileged mode-switch step as a runbook step; new labelled B5 fault arms in D5; policy and guard combinations; each contract-changing mitigation; TensorRT and MAXN; new model artifacts; CI; when to fold H; when to start H.4; when to run G.9. Every board session, every sudo action and every merge into `main` needs explicit approval.

## 7. What is parked

H.4 (monitoring view) until every other block is done; later updates to the report and deck only on request; G.9 (name refactor) last; Block I unscheduled.

## 8. Specification coverage

| ID | Where it is met | Gap and block |
| --- | --- | --- |
| S1 | A | TensorRT not run (F.2) |
| S2 | A, C, D2 | none for held-out; foreground uses the three calibration images (OQ4) |
| S3 | B, D2 | refusal-never-reaches-worker shown by the checker |
| S4 | D1, D2 | B4 dispatch recheck refusing on the boards not located; lender harm threshold not found (D4) |
| S5 | B | F17 and F20 workstation only (D5.8) |
| S6 | B | per-class board coverage of altered payloads not mapped (G.7) |
| S7 | B, D2 | two B5 cells excluded; F12a once (D5) |
| S8 | B, D2 | none |
| S9 | C, D1, D2 | the plan allows reporting the B3 tradeoff without an operating point when none is defensible, which the frozen design did; one pair, n=3 |
| S10 | C (recompute) | held-out recomputation outside `reproduce` (G.4); monitoring view on hold (H.4) |

## 9. Keeping the plan current

Documentation in this repository is maintained as part of the work, not after it.

- Update a stale document in the same pull request as the change that made it stale.
- When a block or an experiment closes, run the freshness checklist: the [repository map](repository-map.md), the status table in this plan, the current state in [START-HERE](START-HERE.md), the rules in [AGENTS.md](../AGENTS.md), the [label mapping](label-mapping.md), the [archive guide](archive/README.md), the [evidence layout](evidence-layout.md) with `runs/INDEX.md` regenerated and `python -m fleetmesh.run_layout lint` clean, and the workspace map.
- Stamp each of those documents "last verified" with the date and the head revision it was checked against.
- Open an issue for any stale statement that cannot be fixed at once, and link it from the page.
- Never leave "not run" or "planned" text standing after the work it describes has run; replace it with the result and its run ID, or with a pointer.

Last verified: 2026-11-30 against `main` at `3855223`.
