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

- **Warm profiling sizes** (27 Nov). Approved 10 warmups and about 64 images at 10 repetitions (640 samples per configuration) at one thread and all cores. Why: per-repetition p50 drift was 0.3 ms or less, so the sample is adequate. Evidence: `week1-cpu-warm-c0c22b3-20261126T205636Z`.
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
