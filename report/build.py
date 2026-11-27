"""Build report/FleetMesh-Report.docx and .pdf.

    python build.py              # figures + docx + pdf (Word COM) from data.json
    python build.py --refresh    # first re-read run directories, the reproduction output and sim outputs into data.json
    python build.py --no-pdf     # skip the Word/PDF step

Use the venv at ..\\..\\FleetMesh-Presentation\\.venv (matplotlib, python-docx, pywin32).
Numbers in tables and figures come from data.json (written by refresh_data.py from run directories and the
reproduction tool's output); narrative numbers cite the evidence labels in the evidence key.
"""
import json, sys
from pathlib import Path
from collections import defaultdict
from docx_helpers import *  # noqa
import docx_helpers as H

HERE = Path(__file__).resolve().parent
FIG = HERE / "figures"
OUT_DOCX, OUT_PDF = HERE / "FleetMesh-Report.docx", HERE / "FleetMesh-Report.pdf"


def prof(D, board, model, prov, thr):
    for r in D["profiles"]:
        if r["board"] == board and r["model"] == model and r["provider"].startswith(prov) and r["threads"] == thr:
            return r
    raise KeyError((board, model, prov, thr))


def build_doc(D):
    d = new_document()
    ids = D["ids"]
    header_footer(d, "FLEETMESH  /  DEADLINE-AWARE DISTRIBUTED INFERENCE", "ML SYSTEMS  -  RESEARCH REPORT    |")
    pt, pn = lambda t: prof(D, "Pi", "Tiny", "CPU", t), lambda t: prof(D, "Pi", "Nano", "CPU", t)
    jc, jg = prof(D, "Jetson", "Tiny", "CPU", 6), prof(D, "Jetson", "Tiny", "CUDA", 1)
    jg6, jc1 = prof(D, "Jetson", "Tiny", "CUDA", 6), prof(D, "Jetson", "Tiny", "CPU", 1)
    clk, xp, L, S, R = D["clock"], D["xprov"], D["load"], D["sim"], D["repro"]
    crh = S["city-rush-hour"]["comparison"]
    pc = lambda x: f"{x * 100:.1f}"
    spd = f"{jc['p50'] / jg['p50']:.1f}"

    # ---------- cover block ----------
    d.add_paragraph("FleetMesh: Borrowing a Nearby Node's GPU Under a Deadline, With a Safe Local Fallback", style="Title")
    para(d, "*A measured study of deadline-aware inference offloading on a Raspberry Pi 5 and a Jetson Orin Nano testbed*", after=6, size=11)
    for k, v in [("ML Systems research report", ""), ("Author", "Sarthak Rathi"), ("Institution", "Ashoka University"),
                 ("Scope", "Measurements come from my own runs on two physical boards and are tied to evidence labels. Simulation results are labelled SIMULATED. The six scheduling policies are built and tested on a workstation, and their comparison on the boards was not run. The live demo is a prototype.")]:
        q = d.add_paragraph(); q.paragraph_format.space_after = Pt(1)
        if not v:
            H._run(q, k, bold=True, color=H.BLUE, font=H.HEAD, size=10)
        else:
            H._run(q, k + ": ", bold=True, color=H.BLUE, font=H.HEAD, size=10); H._run(q, v, size=10, font=H.HEAD)

    d.add_heading("Abstract", 1)
    para(d, "A small or weaker node often sits next to a stronger one that is only partly busy. Borrowing the stronger node's GPU could help the weaker one, but it adds transfer and queueing delay, and it can make the lender miss its own deadlines. FleetMesh asks when borrowing pays, and what it costs, under two rules held fixed: every request has a hard deadline, and the borrower always has a safe local fallback. The lender decides what it admits. The testbed is a Raspberry Pi 5 requester and a Jetson Orin Nano helper on an isolated Ethernet link, running pretrained YOLOX detectors through ONNX Runtime and unary gRPC.", align="j")
    para(d, f"Four findings come from the boards. First, only the accelerator makes borrowing pay: the Jetson CPU needs {jc['p50']:.1f} ms against {pt(4)['p50']:.1f} ms on the Pi, while CUDA takes {jg['p50']:.1f} ms, {spd} times faster than six CPU threads. Second, the helper serves every request up to about 16 requests/s, its knee lies between 16 and 20/s, and beyond it overload shows up as fast refusals, not queueing. On a 10 Mbit/s link the bottleneck moves to the network and completions saturate near 3.9/s. Third, borrowing at 8 and 16/s into a 100 ms-deadline foreground added 0.0 percentage points of foreground deadline misses (0 of 300 in all 24 arms) and cost only tail latency, and a heavier 50 ms foreground showed the same, with about 2.6 percent misses in both arms of the variable regime, from the foreground's own overflow, not from borrowing. Fourth, the runtime passed all 31 acceptance scenarios on the boards with 0 checker violations, 84 of 86 mutants were killed by the tests, and a reproduction tool recomputed headline checks from raw traces: its first run covered 300 checks, 295 passed and 5 were documentation mismatches, now corrected. The speed-up is profiled service time, and end to end it is about 2 times (Section 11).", align="j")
    para(d, "Six scheduling policies (B0 to B5) are implemented on the verified runtime and exercised on a workstation harness, but they were not measured on the boards, so no policy is claimed to be better. A fleet simulation, labelled SIMULATED, shows the mechanism at a scale two boards cannot reach. Its foreground damage for always-borrow policies is an assumption-driven upper bound that the measured 0.0 pp at light load contradicts.", align="j")
    para(d, "**Keywords:** edge inference; deadline-aware offloading; admission control; load shedding; ONNX Runtime; Jetson Orin Nano; fault injection; mutation testing; reproducibility.", align="j")

    # ---------- 1 ----------
    d.add_heading("1. Introduction", 1)
    para(d, "A delivery robot running a perception model has a heavy workload that benefits from acceleration, and a localisation and planning loop that is lighter but has to finish on time, every time. Across a group of devices the spare capacity is uneven: one node may have only a small CPU while its neighbour has an accelerator that is briefly idle. Sharing inference over a local network sounds like an easy win.", align="j")
    para(d, "It is not automatically one. Remote execution adds serialisation, network, queueing and return time, and a result that arrives after its deadline is worth nothing. Borrowed work also competes with the lender's own processing. Low measured utilisation on the lender does not mean capacity that can safely be lent, because its own demand can change after it accepts a request. Even a very fast accelerator may not help if most of the request path is spent elsewhere. My central question is: *how can a weaker node borrow neural inference from a stronger neighbour while meeting its own deadlines and limiting interference with the neighbour's latency-sensitive work?*", align="j")
    para(d, "The story line is general: a small node borrows GPU inference from a stronger nearby node, with a hard deadline and a safe local fallback. The testbed is two devices, one model family and a deterministic image replay, because a small system can be checked completely. The aim is a result I can defend from saved evidence. This report has four contributions. (1) A measured characterisation of when borrowing pays and what it costs the lender (Section 5). (2) A runtime verified on the boards under fault injection (Sections 3 and 6). (3) A set of six scheduling policies and an evaluation harness, built but not run on the boards (Section 7). (4) A reproduction tool that recomputes the headline numbers from raw traces, and a record of the review that found and fixed real defects (Section 10). I worked alone, with the work divided among reviewed agent roles (Section 10).", align="j")
    para(d, "**How to read the numbers.** Every claim carries one tag. [[MEASURED]] means it was produced on the physical boards and is saved under a run directory, cited by an evidence label. [[IMPLEMENTED]] means it is built and tested, but not yet a board result. [[SIMULATED]] means it came from the simulator, which uses a few measured inputs and many assumptions. [[PROTOTYPE]] means a demonstration that is not the reviewed runtime. The tags mark where a number comes from, not how good it is. The evidence key below maps each short label to its run directories, whose names begin with a run-series prefix and are not a project schedule.", align="j")
    table(d, ["Label", "Run ID or source", "What it holds"], [
        ["R-CPU", ids["cpu"], "Warm host-local CPU profiles, Pi and Jetson"],
        ["R-CUDA", ids["cuda"], "Jetson CUDA installation, provider proof, warm profile"],
        ["R-XP", ids["xprov"], "Pi CPU against Jetson CUDA cross-provider smoke"],
        ["R-CLK", ids["clock"], "Qualifying 12 minute clock window (drift-based bound)"],
        ["R-CLK0", "week1-clock-20261126T201632Z", "First clock record, direct-link bring-up, half-span result"],
        ["R-DIR", ids["direct"], "Direct-link runbook and clock-source decision evidence"],
        ["R-TENDA", "week1-tenda-c0c22b3-20261126T181830Z", "Matched Pi local and Jetson gRPC smoke (old cable, 100 Mb/s)"],
        ["R-LOAD", ids["load"], "Remote load pilot: 12-step ramp, 21-trial sweep, clock and margin analysis"],
        ["R-CONS", ids["constrained"], "Constrained link (10 Mbit/s, +20 ms): 12 trials against the normal sweep"],
        ["R-PAIR", ids["paired8"] + " (8/s); " + ids["paired16"] + " (16/s)", "Paired foreground trials, 100 ms-period foreground, 24 arms"],
        ["R-PAIRH", ids["pairedh"], "Paired foreground trials, 50 ms-period foreground, 8/s borrowed"],
        ["R-RT", "; ".join(x.replace("week2-direct-ef30efa-", "") for x in ids["rt"]) + " (prefix week2-direct-ef30efa-)", "Runtime acceptance on the boards: 31 scenarios, 43-run schedule"],
        ["R-POL", ids["pol"], "Policy harness on a workstation (harness exercised, not a result)"],
        ["R-REPRO", ids["repro"], "Reproduction tool output: 299 checks recomputed from raw traces"],
        ["DEMO", "demo-live-20261126T2344Z-steady-remote, ...T2346Z-helper-kill, ...T2352Z-contrast", "Demo recordings (not under runs/, not controlled evidence)"],
        ["S-*", "FleetMesh-Presentation/sim/out/<scenario>/summary.json", "Simulation summaries: city-rush-hour, helper-failure-t60, link-degradation, lab-pair"],
    ], [2.0, 8.4, 6.0], "Evidence key. Short labels used in the text and captions, with the run directories under `fleetmesh/runs/` that hold the raw data. Full IDs appear only here and in Appendix A.", font_size=8)

    # ---------- 2 ----------
    d.add_heading("2. Where FleetMesh Fits", 1)
    para(d, "**Cooperative perception and offloading.** The closest recent paper I read is Dong et al. on vehicular cooperative perception [1]. They propose an integrated sensing, communication and computation framework that decides what sensing data to share, which vehicles take part and how the work is processed, and they solve the resulting mixed-integer problem with a sensing-task allocation algorithm plus a proximal-policy-optimisation method for offloading and resource allocation. Their evaluation is simulation-based. FleetMesh differs in scale and in what is optimised. It is a two-device physical testbed, it treats the helper's own deadline-bound workload as something to protect, and it uses simple, inspectable policies instead of a learned allocator. I treat [1] as motivation and vocabulary, not as a baseline, since the settings are not comparable.", align="j")
    para(d, "**Partitioning and offloading in general.** MAUI [2] decides at run time which methods of a smartphone application to execute remotely, using measured connection conditions, to save energy and improve responsiveness. Neurosurgeon [3] splits a neural network between a mobile device and a datacentre at a layer boundary, predicting per-layer latency and power, and reports that the best choice depends on the network and the model. I checked their publication details and abstracts but did not re-read the full papers for this report. What I take from them is the habit of measuring per-device cost before choosing a placement, which is what Section 5 does.", align="j")
    para(d, "**Tail latency and redundant requests.** Dean and Barroso [4] discuss why tail latency matters at scale and describe techniques such as hedged requests, which send a duplicate request and use whichever answer arrives first, trading extra load for lower tail latency. FleetMesh's parallel-race variant (first valid result wins) is a small instance of that trade; it is left for future work (Section 12), with the losing work to be recorded so its cost stays visible.", align="j")
    para(d, "**Models, data and tooling.** The detector is YOLOX [5], run through ONNX Runtime [6] on COCO 2017 validation images [7], with gRPC and Protocol Buffers [8] for the wire. Clock alignment uses chrony and the NTP model [9]. A lesson from my midsem review of PagedAttention [10] carries over directly: the fastest isolated component need not give the best system, so each choice should be judged at the level of the whole request path. Here that means a faster accelerator does not by itself make remote execution the right choice.", align="j")

    # ---------- 3 ----------
    d.add_heading("3. System Design", 1)
    para(d, "This section describes the runtime as built and tested [S1, S2]. The pieces are tagged [[IMPLEMENTED]]; Section 6 reports how they behaved on the boards. The profile values quoted here (deadline, reserve, estimates) are the test profile used for acceptance and are provisional, not frozen.", align="j")
    figure(d, FIG / "fig-architecture.png", 11.5, "System architecture. The Pi replays observations and chooses a route. The Jetson independently runs a periodic foreground stream and decides whether it can admit each borrowed request. [[IMPLEMENTED]]; board behaviour in Section 6.")
    d.add_heading("3.1 Roles", 2)
    para(d, "The **requester** (Raspberry Pi 5, 8 GB) replays recorded COCO images at scheduled release times, estimates the cost of each route, and commits at most one valid result per observation. The **helper** (Jetson Orin Nano, 8 GB) serves a preinstalled, allowlisted model over unary gRPC, runs its own independent periodic YOLOX-Tiny foreground stream, and owns admission. Placement and admission are separate on purpose: the requester may choose remote, and the helper may still refuse, even in remote-only mode. This stops the requester from treating reported spare capacity as a promise.", align="j")
    d.add_heading("3.2 Wire contract", 2)
    para(d, "The service is `/fleetmesh.v1.InferenceService/Infer`, a unary call defined in proto3. Every attempt carries an identity: run ID, request ID, attempt number, observation ID, the SHA-256 of the original JPEG bytes, and the SHA-256 of the model manifest. The helper checks the JPEG digest on every submission, including retries, and rejects an identity that conflicts with an earlier one. Detections use a normalised format and failures use structured gRPC statuses with reason details, so a refusal, a timeout and an expiry can be told apart in the traces. Unknown or unbounded fields are rejected, and message sizes, decoded-image dimensions and detection counts are bounded [S2].", align="j")
    d.add_heading("3.3 Deadlines and the commit point", 2)
    para(d, "For an observation released at time R on the Pi's monotonic clock, the application deadline is D and the freshness cutoff is F, both derived from R. Everything uses the effective cutoff C = min(D, F). The Pi commits a result only if final validation finishes strictly before C, checked inside one atomic commit with a final monotonic clock read. A result at or after C is late, even if it was otherwise correct. Each offered observation ends in exactly one recorded terminal outcome, and later or losing outcomes are trace events only. Elapsed time is always measured on one host's monotonic clock. The Jetson never subtracts a Pi timestamp. It receives the remaining validity and the RPC time remaining, and it samples its own clock at request entry [S2].", align="j")
    figure(d, FIG / "fig-timeline.png", 13.0, "Time budget for one observation under sequential fallback. The remote caller waits at most C minus the local reserve, which includes a handoff estimate, so a feasible local fallback remains possible. [[IMPLEMENTED]].")
    d.add_heading("3.4 Fallback and the single retry", 2)
    para(d, "Where a policy allows sequential fallback, the requester reserves the profiled time for one local attempt when local completion is feasible, plus a small handoff estimate for the switch (25 ms in the test profile, the time between the remote call's library deadline and the local worker starting), and caps the remote wait at C minus that reserve. It recomputes the budget just before dispatch and skips the call if the budget is already gone. After a remote failure it rechecks whether a local attempt still fits. Exactly one remote retry is allowed, only after a gRPC `UNAVAILABLE`, and only if the estimate still fits while preserving the reserve. The retry reuses the logical request identity, increments the attempt number and shrinks the RPC deadline, but never moves C. A timeout, a refusal or a malformed call never triggers a retry, because a transport failure or cancellation does not prove that inference stopped on either board.", align="j")
    para(d, "The retry design was settled by an experiment (spike S0) on gRPC failure codes. Every failure surfaced as `UNAVAILABLE`, and a retry on the same channel reached the helper reliably only if it waited for the connection to be ready: 2 of 20 times without waiting, 20 of 20 with it, and 16 of 20 on a fresh channel. That was measured on Windows loopback, so it was re-checked on the Linux boards, where a refused connect and a reset after admission both surfaced as `UNAVAILABLE` and attempt 2 reached the helper. That is a small sample (F10a, F10b and the F11 runs), not a re-confirmation of every failure type [R-RT]. A second design gap was found in review: a remote wait that ran to its full timeout left no time for the local fallback. The handoff estimate in the reserve closes it.", align="j")
    d.add_heading("3.5 Admission, queues and duplicates", 2)
    para(d, "Both nodes use bounded FIFO queues with explicit worker counts, and the helper reserves a slot, any policy allowance and a deduplication entry atomically before it enqueues work. Work that has expired in the queue leaves without running the model, and non-preemptible GPU work is charged until it physically completes. Duplicates are keyed on (run ID, request ID). A matching retry attaches to active work only before the original work expiry, or replays a retained result strictly before that expiry. After expiry, nothing replays and nothing is redispatched, and a compact tombstone persists for the run so the same key never dispatches twice. Admission refusals carry explicit reasons, which lets the evaluation prove that refused work never reached an inference worker [S2]. A request for a closed or superseded run is refused (`FAILED_PRECONDITION`, F18). This is exactly-once-style behaviour: each observation gets one committed outcome and each key at most one borrowed dispatch, while wasted work remains possible and is charged and recorded.", align="j")
    d.add_heading("3.6 Clocks", 2)
    para(d, "Deadlines are enforced on each host's monotonic clock, so wall-clock agreement is needed only to start paired runs together and to check cross-host coverage. For that, the Jetson acts as the Pi's sole chrony reference over the direct link, with NTP never shaped. The qualification criteria are a bound of at most 5 ms and at most 10 percent of the smallest cross-host timing margin. The bound supports relative alignment and does not support any absolute UTC claim (Section 4.3).", align="j")
    d.add_heading("3.7 The six policies and the metrics", 2)
    table(d, ["Policy", "Placement rule", "Fallback"], [
        ["B0", "Local only", "None"],
        ["B1", "Remote only; helper may still refuse", "None"],
        ["B2", "Estimated fastest route; not screened against C", "Budget-gated Tiny fallback"],
        ["B3", "Fixed reserve: helper-side rolling service-time allowance", "Budget-gated Tiny fallback"],
        ["B4", "Foreground-informed: helper backlog, slack and next release, rechecked at dispatch", "Budget-gated Tiny fallback"],
        ["B5", "Remote first, local fallback", "Budget-gated Tiny fallback"],
    ], [1.6, 9.8, 5.0], "The six scheduling policies. [[IMPLEMENTED]] on the runtime and exercised on a workstation harness (Section 7); not measured on the boards. The same labels are used in the simulator (Section 8). A smaller-model (YOLOX-Nano) and a parallel-race variant are kept separate from this comparison.")
    para(d, "Two outcomes matter. **Timely useful inference** is the fraction of *all offered* observations for which the Pi delivered one valid result before C that also passes the person-detection criterion, with rejections, expiries and wrong detections staying in the denominator, so a policy cannot look good by dropping work. **Foreground interference** is the change, in percentage points, in the Jetson's foreground deadline-miss rate between a sharing run and its matched helper-only run. Supporting measures are latency, refusals, retries, fallbacks and wasted work [S1].", align="j")

    d.add_heading("3.8 Key design decisions", 2)
    table(d, ["Decision", "Alternative considered", "Why"], [
        ["Placement and admission are separate: the helper may refuse any request", "Trust the helper's reported spare capacity", "A report is not a promise; the lender's own demand can change after it accepts"],
        ["Fast explicit refusal when full, bounded FIFO", "Deep queue", "A queue turns overload into missed deadlines; a refusal leaves time to run locally"],
        ["Effective cutoff C = min(D, F), atomic commit strictly before C", "Commit any correct result", "A late result is worth nothing"],
        ["Monotonic clocks per host; the Jetson never subtracts a Pi timestamp", "Wall-clock deadlines", "Wall-clock agreement is only needed to start paired runs together"],
        ["One retry, only after `UNAVAILABLE`, same identity", "Retry on timeout or refusal", "Failures do not prove inference stopped; duplicates are suppressed by (run, request) keys"],
        ["Local fallback with a reserve and handoff estimate", "Remote wait up to the full cutoff", "A full-timeout wait left no time for the local run (found in review)"],
        ["Drift-based clock bound, frozen before the window", "Half-span or full-span", "The method must be fixed before the data (Section 4.3)"],
        ["Pinned onnxruntime-gpu 1.32.0, no TensorRT", "1.31.1; TensorRT", "1.31.1 has no kernel for this GPU; TensorRT adds 2.4 GB for a capped gain"],
        ["Unary gRPC with bounded, allowlisted messages", "Streaming", "Simplest contract to check completely on two boards"],
    ], [5.8, 4.2, 6.4], "Design decisions, the alternative and the reason. [[IMPLEMENTED]]; reasons are from the design record and review, not measurements.", font_size=8.5)

    # ---------- 4 ----------
    d.add_heading("4. Testbed and Method", 1)
    d.add_heading("4.1 The testbed", 2)
    para(d, "The requester is a Raspberry Pi 5 (8 GB) on 64-bit Raspberry Pi OS Lite. The helper is a Jetson Orin Nano 8 GB developer kit booting JetPack 7.2.2 (Jetson Linux 39.2.2) from NVMe, run at NV Power Mode 25 W. The test link is a direct Pi-to-Jetson cable with static addresses and no gateway or DNS, while a separate Wi-Fi path carries SSH and management. The helper's port is restricted to the Pi at the firewall. The Pi is a CPU-only requester and the Orin Nano is a small board with a real GPU, so the CPU-versus-accelerator question sits inside the testbed.", align="j")
    para(d, "Inputs are original JPEG bytes from a deterministic COCO 2017 validation subset (seed 20261127, 64 images, smoke images excluded). Both boards use the same pinned YOLOX-Tiny ONNX file, preprocessing and label map. The downloaded weights matched the official release digests byte for byte in a workstation provenance run. Timing is service time per image on the board's monotonic clock, split into decode, preprocess, ONNX and postprocess stages. Warm profiling uses 10 warm-ups and 64 images at 10 repetitions (640 samples per configuration), with persistent sessions and preloaded JPEGs. I report p50, p95 and p99 and keep every run, including failed attempts, so that nothing is chosen after seeing results. Settings that depend on profiling (deadlines, queue limits, margins, scoring parameters) need owner approval before they are frozen, and none is frozen.", align="j")
    para(d, "Experiments are controlled in four ways. Load sweeps use balanced, shuffled blocks so every cell appears once per block. Interference is measured with paired trials: the same foreground schedule and the same borrowed schedule, helper-only against shared, with alternating arm order and three repeats. Every shaped or paired trial gets its own clock qualification. Failed attempts are kept with their raw data and repeated, not overwritten.", align="j")
    d.add_heading("4.2 Commissioning in order", 2)
    para(d, "The table lists the bring-up steps in the order they happened, including the ones that failed, because several of them changed later choices.", align="j")
    table(d, ["Step", "What happened", "Outcome and what it changed", "Run"], [
        ["Matched smoke, 100 Mb/s switch", "Pi-local and Pi-origin Jetson gRPC on COCO images 139 and 308391.", "16 and 0 detections on both paths, one-to-one match at zero tolerance. The empty reply carries status OK. First end-to-end check of the contract.", "R-TENDA"],
        ["Direct link", "Cable swapped for CAT6A; link negotiated 1000 Mb/s, MTU 1500; four bound ICMP probes.", "RTT 0.230 / 0.288 / 0.414 ms (min / mean / max). No cause claimed for the speed change; earlier runs labelled old-cable.", "R-CLK0, R-DIR"],
        ["Clock reference", "Compared Cloudflare NTP with a local reference.", "Best root delay about 164 ms against a 5 ms budget, so the Jetson became the Pi's only reference.", "R-DIR"],
        ["Numerical edge case", "On the Pi, Tiny gave raw probabilities of exactly -2^-24 on two images, which a strict range check rejected.", "A bounded-clip diagnostic gave 16 detections and a valid empty result. Owner accepted values within 2^-23 of [0, 1] with clipping on both boards. Cause of the variant unverified.", "workstation-rounding"],
        ["Warm CPU profile", "Four launches aborted before the profile completed.", "All kept. Final profile: per-repetition p50 spread 0.18 to 0.90 ms (up to 1.46 ms for Jetson Tiny at one thread), throttle register 0x0 in all 306 samples.", "R-CPU"],
        ["Jetson CUDA", "onnxruntime-gpu 1.31.1 loads but fails on the first Slice node; 1.32.0 works.", "Pinned 1.32.0 with a wheel hash and 19 packages. All 2178 profiled nodes on CUDA. First inference takes about 0.7 s, so the helper must warm up.", "R-CUDA"],
        ["Cross-provider smoke", "Pi CPU against Jetson CUDA on the two pinned images.", "One-to-one agreement within 1e-3 (Section 5.2).", "R-XP"],
        ["Clock qualification", "Two sampling-error models rejected, a third frozen before the window.", "2 ms bound over a 12 minute window (Section 4.3).", "R-CLK0, R-CLK"],
        ["Load pilot", "A dry run, then a 12-step ramp and a 21-trial sweep.", "Capacity about 16 requests/s, knee between 16 and 20 (Section 5.3). One hung SSH job kept and repeated.", "R-LOAD"],
    ], [3.0, 4.6, 6.8, 2.0], "Commissioning log. [[MEASURED]] where a number appears; labels as in the evidence key. Failed attempts are listed because they shaped later steps.")
    d.add_heading("4.3 Clock qualification and the decision behind it", 2)
    para(d, "Paired runs need the two nodes' wall clocks aligned well enough to start together and to check coverage. The first question was the reference source. Cloudflare NTP's best observed root delay was about 164 ms against a 5 ms budget, so no external source could qualify. The owner chose the Jetson as a local reference for the Pi over the direct link, with NTP never shaped (R-DIR). Deadlines never use wall time.", align="j")
    para(d, "The harder question was how the *sampling error* of the diagnostic should enter the bound. Three options were considered:", align="j", after=3)
    item(d, "1.", "**Half-span** adds half of the `chronyc tracking` call span per host. It reported 4 ms on the first run (R-CLK0). It assumes where inside the call the reply was formed, which is an assumption and not a measurement. I picked it after seeing a first result, so it was rejected, by the owner and by the independent reviewer.")
    item(d, "2.", "**Full-span** adds the whole collection span per host. It reported 16 ms for the first three-call collector and 7 ms when only the tracking exchange is charged. It measures how long the collector took to run, which is a property of the tool and not of the clocks.")
    item(d, "3.", "**Drift-based** charges only what the clock can do while a reading ages: rate x (worst gap or source age, plus sample span), using chrony's measured frequency and skew. It was chosen by the owner and frozen in code before the qualifying window.")
    table(d, ["Model", "Reported bound (ms)", "Status", "Run"], [
        ["Fixed 10 ppm drift (comparison)", "1", "Reported beside the result", "R-CLK"],
        ["Drift-based (adopted)", str(clk["CLOCK_UNCERTAINTY_MS"]), "Passes 5 ms bound", "R-CLK"],
        ["Half-span", "4", "Rejected, chosen after seeing a result", "R-CLK0, R-CLK"],
        ["Full-span", "7 to 16", "Rejected, charges collector latency", "R-CLK0, R-CLK"],
    ], [5.4, 3.4, 5.6, 2.0], "Clock bound under each sampling-error model. [[MEASURED]] R-CLK0 and R-CLK. Only drift-based is a qualifying result.", align=["l", "r", "l", "l"])
    para(d, f"Under the frozen model, the 12 minute window ({clk['samples']} samples per board at 5 s, no step, restart, reboot or source change, Pi selected the Jetson throughout) gave `CLOCK_UNCERTAINTY_MS` = {clk['CLOCK_UNCERTAINTY_MS']}, passing the 5 ms criterion ([[MEASURED]] R-CLK). The terms were a maximum Pi offset error of {clk['client_max_E_ms']:.3f} ms, a combined drift rate of {clk['drift_rate_ppm']:.1f} ppm, a worst source age of {clk['worst_source_age_s']:.1f} s and a maximum sample span of {clk['max_sample_span_s'] * 1e3:.1f} ms. The load pilot then closed the 10 percent check: all 33 accepted trials have a bound of 1 to 3 ms, and the smallest cross-host timing margin is 2.18 s (the gap between the last outcome and the helper's stop request, in trial b1-normal-p50-w4), so 10 percent is 218 ms. Later shaped and paired trials each qualified again, at 1 to 2 ms. The bound supports relative alignment only.", align="j")
    para(d, "I report the post-hoc half-span choice and its reversal on purpose. A pass is only meaningful if the method was fixed before the data. An independent reviewer recomputed the model, and the bound changed from 4 ms to 2 ms because the method changed, not because the clocks did.", align="j")

    # ---------- 5 ----------
    d.add_heading("5. Measured Characterisation", 1)
    para(d, "All results in this section are [[MEASURED]] on the physical boards at runtime revision `c0c22b3`, at 25 W, with the clock qualified for every trial. Settings are draft by the project's own rule until the owner approves them.", align="j")
    d.add_heading("5.1 CPU versus CUDA", 2)
    rows = [[f'{r["board"]} {r["model"]}', r["provider"], r["threads"], f'{r["p50"]:.1f}', f'{r["p95"]:.1f}', f'{r["p99"]:.1f}', f'{r["onnx_p50"]:.1f}', "R-CPU" if r["run"] == "cpu" else "R-CUDA"] for r in D["profiles"]]
    table(d, ["Board and model", "Provider", "Threads", "p50", "p95", "p99", "ONNX p50", "Run"], rows, [3.0, 3.4, 1.6, 1.4, 1.4, 1.4, 1.9, 2.0],
          "Warm service time per image in milliseconds. [[MEASURED]] R-CPU and R-CUDA, 640 samples per row, 25 W mode.", align=["l", "l", "r", "r", "r", "r", "r", "l"])
    figure(d, FIG / "fig-profiles.png", 13.5, "Warm service p50 with p95 whiskers. [[MEASURED]] R-CPU, R-CUDA. The CPU baselines used ONNX Runtime 1.22.0 and the CUDA runs used 1.32.0.")
    para(d, f"Four threads make Pi Tiny {pt(1)['p50'] / pt(4)['p50']:.1f} times faster than one thread ({pt(1)['p50']:.1f} to {pt(4)['p50']:.1f} ms). On one thread the Jetson CPU is {jc1['p50'] / pt(1)['p50']:.1f} times slower than the Pi, and at all cores they tie ({jc['p50']:.1f} against {pt(4)['p50']:.1f} ms). So **CPU-only borrowing gives no advantage** on this hardware. YOLOX-Nano on the Pi at four threads ({pn(4)['p50']:.1f} ms) is about half the Tiny service time, which makes it a plausible local fallback. Every profiled operator ran on `CPUExecutionProvider` ({pt(4)['events']} Tiny and {pn(4)['events']} Nano events, no fallback). Per-repetition p50 spread was 0.18 to 0.90 ms, up to 1.46 ms for Jetson Tiny at one thread, small against 100 ms-scale service times, and the Pi `get_throttled` register read 0x0 in all 306 samples. The all-core tails are heavier, with single samples reaching 177.6 ms on the Jetson and 141.4 ms on the Pi; I treat those as outliers, not as a distribution.", align="j")
    para(d, f"With onnxruntime-gpu 1.32.0 (CUDA 13.2, cuDNN 9.20) in a separate environment, Tiny runs entirely on `CUDAExecutionProvider`: {jg['events']} profiled node events per probe, none on CPU (the ORT profiler placed every node on CUDA, so there was no silent CPU fallback). Warm service p50 is {jg['p50']:.1f} ms at one thread and {jg6['p50']:.1f} ms at six, against {jc['p50']:.1f} ms for six CPU threads. That is **{spd} times faster** than the six-thread CPU ({jc['p50']:.2f} / {jg['p50']:.2f} = {jc['p50'] / jg['p50']:.2f}) and {pt(4)['p50'] / jg['p50']:.1f} times faster than the Pi's best Tiny result; the ONNX stage alone is about 7 times faster. Once the model is this fast, decode, preprocess and postprocess make up about half the service time, so by Amdahl's law the host path, not the model, dominates and thread count no longer matters.", align="j")
    para(d, "Two cautions come from the process. First, onnxruntime-gpu 1.31.1 loads and lists the CUDA provider but fails on the first Slice node with `cudaErrorNoKernelImageForDevice`, because its wheel carries no kernel image for this GPU. Version 1.32.0 works, so I pinned it with a wheel hash. The failure is kept as a finding. Second, the first inference in a process takes about 0.7 s for CUDA and cuDNN initialisation, so a helper must warm up before it reports ready. The CPU and CUDA profiles used different ONNX Runtime versions (1.22.0 and 1.32.0), so part of the gap could be a version effect; the ONNX stage alone being about 7 times faster makes it unlikely to explain the result, but a CPU profile on 1.32.0 would settle it. TensorRT was left out (its runtime adds 2.4 GB, and Amdahl's law caps its gain once the model is about half the time).", align="j")
    d.add_heading("5.2 Cross-provider agreement", 2)
    para(d, f"CUDA output is not bit-identical to CPU output, because TF32 is enabled by default. On the two pinned smoke images, Pi CPU against Jetson CUDA agreed one to one with a maximum confidence difference of {xp['max_conf_diff']:.1e} and a maximum normalised-coordinate difference of {xp['max_coord_diff']:.1e} ([[MEASURED]] R-XP). The owner chose a 1e-3 tolerance on both quantities for Pi CPU against Jetson CUDA comparisons only, with TF32 left on, and same-provider checks keep exact agreement. The observed maxima are about three and eight times below the tolerance. The runtime acceptance runs add three Pi-local against Jetson-remote pairs with a maximum absolute difference of 2.5e-4 (Section 6). The sample is small: two images and three pairs, none with an empty detection list.", align="j")
    d.add_heading("5.3 Load and the knee", 2)
    para(d, "The load pilot offers Pi-origin requests to the Jetson helper (CUDA provider, one helper worker, four client workers) in two stages. A ramp steps the offered rate through 1 to 62.5 requests/s in 30 s steps. A sweep then offers 0.25 to 2 times a capacity anchor of 16 requests/s in 60 s trials, in three shuffled blocks (7 rates, 21 trials in all). All 21 trials completed ([[MEASURED]] R-LOAD). The helper ran alone, with no foreground stream, so this finds the operating range and not the capacity under sharing.", align="j")
    figure(d, FIG / "fig-load.png", 10.5, "Successful responses per second against offered rate (ramp: 12 rates from 1 to 62.5/s, 30 s steps). [[MEASURED]] R-LOAD. Hollow squares are the completed sweep trials.")
    para(d, "Up to about 16 requests/s every offered request succeeded. In the sweep the 16.1/s cell reached 99.9 percent (4 refusals in about 2,900 offers across three trials), the 20/s cell 97.3 percent, the 23.8/s cell 85.8 percent and the 32.3/s cell 50.3 percent, so the knee lies between 16 and 20 requests/s. Every failure was a fast, explicit helper-side `RESOURCE_EXHAUSTED` refusal. There were no timeouts, no expiries and no client-side overflow, and peak client in-flight never exceeded 2 against a cap of 4. This is the intended shape: a fast refusal is backpressure that leaves the requester time to run locally, while a queue would turn overload into missed deadlines. Above the knee the completed rate is non-monotonic (it reaches 29 requests/s at the top of the ramp, because the single-worker helper has no waiting room and refuses whatever arrives while it is busy), and I do not interpret it as capacity.", align="j")
    by = defaultdict(list)
    for s_ in L["sweep"]:
        by[round(s_["offered_per_s"], 1)].append(s_)
    rows = []
    for k in sorted(by):
        ss = by[k]; n = sum(x["offered"] for x in ss); ref = sum(x["statuses"].get("RESOURCE_EXHAUSTED", 0) for x in ss)
        rows.append([f"{k:.1f}", len(ss), f'{sum(x["success_per_s"] for x in ss) / len(ss):.1f}', f'{ref / n * 100:.1f}%', f'{sum(x["p50_ms"] for x in ss) / len(ss):.1f}', f'{sum(x["p95_ms"] for x in ss) / len(ss):.1f}'])
    total = L["planned_cells"] * L["planned_blocks"]
    table(d, ["Offered/s", "Trials", "Successful/s", "Refused", "p50 (ms)", "p95 (ms)"], rows, [2.6, 2.0, 3.0, 2.4, 2.8, 2.8],
          f"Sweep trials, averaged over three blocks ({len(L['sweep'])} of {total} planned trials). [[MEASURED]] R-LOAD. Latency is the successful-response time seen by the Pi.", align=["r"] * 6)
    para(d, "Latency has a surprising shape. Over the fully served range, successful-response p50 falls from 52 ms at 4 requests/s to 39 ms at 20/s (successes only), roughly half the Pi's local Tiny service time of 103.7 ms at the start. The curve bottoms at 35.3 ms at 23.8/s, then rises to 43.7 ms at 32.3/s, so it is not monotonic and I quote 4 to 20/s as the trend. The helper's worker-side p50 falls the same way, from 47 ms to 31 ms, while the warm profile gave 24.8 ms for the model alone. The GPU clock was observed moving between 306 MHz when idle and 918 MHz under load, which is consistent with the trend up to the knee, but the cause was not isolated. A single latency figure for the helper would therefore mislead, and estimators must not use the busy-state 25 ms for sparse requests. I did not run the eight-client-worker arm: client in-flight never exceeded half the cap and the refusals come from the helper, so more client workers cannot add capacity. One trial (8/s) hung on an SSH status call and hit its 210 s limit; I kept it and re-ran it with hard SSH timeouts.", align="j")
    d.add_heading("5.4 A constrained link", 2)
    para(d, "To see where the bottleneck moves when the link is poor, I shaped the Pi's egress to 10 Mbit/s with +20 ms delay and no extra loss, and replayed the same schedules at 4, 8, 12.8 and 16/s in three balanced blocks (12 trials, [[MEASURED]] R-CONS). NTP bypassed the shaper, the Jetson was not shaped, and each block removed the shaper and verified the qdisc listing equal to its pre-install state (three of three).", align="j")
    nrm = {k: sum(x["success_per_s"] for x in v) / len(v) for k, v in by.items()}
    rows = []
    for r_ in R["constrained"]:
        key = min(nrm, key=lambda k: abs(k - r_["offered"]))
        f = r_["failures"]
        rows.append([f'{r_["offered"]:.2f}'.rstrip("0").rstrip("."), f"{nrm[key]:.2f}", f'{r_["ok_per_s"]:.2f}', f'{r_["success_pct"]:.1f}%',
                     f'{r_["n_p50"]:.0f}', f'{r_["p50"]:.0f} / {r_["p95"]:.0f}', ", ".join(f"{v} {k}" for k, v in f.items())])
    table(d, ["Offered/s", "Direct completed/s", "10 Mbit/s completed/s", "Success", "Direct p50 (ms)", "10 Mbit/s p50 / p95 (ms)", "Failures (3 trials)"], rows,
          [1.7, 2.2, 2.4, 1.7, 2.0, 3.0, 3.4],
          "Constrained link against the normal sweep, same schedules. [[MEASURED]] R-CONS and R-LOAD. OVERFLOW is the client in-flight cap (4) being full at the offer time.", align=["r", "r", "r", "r", "r", "r", "l"], font_size=8)
    figure(d, FIG / "fig-constrained.png", 13.0, "Completed responses per second and response-time p50, direct link against 10 Mbit/s with +20 ms. [[MEASURED]] R-CONS, R-LOAD.")
    para(d, f"On the shaped link completions saturate near 3.9/s from an offered 8/s, which the direct link completes in full, and p50 grows from about 52 ms to {R['constrained'][-1]['p50']:.0f} ms. The helper's trace shows only `OK` attempts ({R['constrained_helper_statuses']['OK']} over the 12 trials) and its worker time stays at about {R['constrained_helper_worker_p50']:.0f} ms, so requests are not reaching the helper faster than it can serve them: the bottleneck moves from the helper to the network, and the refusals are no longer helper admission. The mean request is 154 KB, so 10 Mbit/s carries at most about 8 requests/s of payload by arithmetic, and the measured ceiling is about half that. The gap is unexplained (candidates: netem rate accounting with delay, TCP behaviour with +20 ms and a 1000-packet queue, partial transfers), and the source of the `RESOURCE_EXHAUSTED` failures, which have no matching helper attempt, was not isolated. I therefore quote 3.9/s as the ceiling of this one shaped configuration, and not as a property of 10 Mbit/s links. The practical lesson is that a placement decision needs a route-cost estimate and not only the compute speed of the helper. Only one shaping configuration and one direction were tested.", align="j")
    d.add_heading("5.5 Does borrowing hurt the helper?", 2)
    P = R["paired"]; H_ = P["pairedh"]
    para(d, "The Jetson runs its own periodic YOLOX-Tiny foreground stream in a separate process and ONNX session: a 100 ms period, 100 ms deadline, in-flight cap 2, 300 scheduled jobs per arm, steady and seeded variable (40 ms jitter) regimes. For each regime the same foreground schedule runs helper-only and shared, with the same borrowed schedule in every shared arm, and three balanced repeats of each regime. Misses count completion at or after the deadline, in-flight overflow and execution failure over all scheduled jobs. The primary borrowed rate is 8/s, inside the fully served region, with 16/s at the knee as a stress case. A second experiment then halves the foreground period to 50 ms, so the foreground alone uses about half the GPU, to look for where borrowing starts to hurt ([[MEASURED]] R-PAIR, R-PAIRH).", align="j")
    ov = lambda xs: f"{min(xs):.0f} to {max(xs):.0f}"
    rows = [
        ["8/s", "100 ms", "steady", "0 / 0", "0.0", f"{P['paired8']['steady']['fg_p95_base']:.1f} to {P['paired8']['steady']['fg_p95_shared']:.1f}", ov(P["paired8"]["overlap_pct"][:3])],
        ["8/s", "100 ms", "variable", "0 / 0", "0.0", f"{P['paired8']['variable']['fg_p95_base']:.1f} to {P['paired8']['variable']['fg_p95_shared']:.1f}", ov(P["paired8"]["overlap_pct"][3:])],
        ["16/s", "100 ms", "steady", "0 / 0", "0.0", f"{P['paired16']['steady']['fg_p95_base']:.1f} to {P['paired16']['steady']['fg_p95_shared']:.1f}", ov(P["paired16"]["overlap_pct"][:3])],
        ["16/s", "100 ms", "variable", "0 / 0", "0.0", f"{P['paired16']['variable']['fg_p95_base']:.1f} to {P['paired16']['variable']['fg_p95_shared']:.1f}", ov(P["paired16"]["overlap_pct"][3:])],
        ["8/s", "50 ms", "steady", f"{sum(H_['steady']['misses_base'])} / {sum(H_['steady']['misses_shared'])}", f"{H_['steady']['pp']:.2f}", f"{H_['steady']['p95_base']:.1f} to {H_['steady']['p95_shared']:.1f}", ov(H_["steady"]["overlap_pct"])],
        ["8/s", "50 ms", "variable", f"{sum(H_['variable']['misses_base'])} / {sum(H_['variable']['misses_shared'])}", f"+{H_['variable']['pp']:.2f}", f"{H_['variable']['p95_base']:.1f} to {H_['variable']['p95_shared']:.1f}", ov(H_["variable"]["overlap_pct"])],
    ]
    table(d, ["Borrowed", "Foreground period", "Regime", "Misses, helper-only / shared", "Change (pp)", "Foreground p95 (ms), helper-only to shared", "Borrowed runs overlapping foreground (%)"], rows,
          [1.8, 2.0, 1.7, 2.7, 1.8, 3.6, 2.9],
          "Paired foreground trials: misses are pooled over three repeats (900 jobs per arm; 100 ms-period rows show 0 in every arm of 300), p95 is the mean of three repeats. [[MEASURED]] R-PAIR and R-PAIRH.", align=["l", "l", "l", "r", "r", "r", "r"], font_size=8)
    figure(d, FIG / "fig-paired.png", 14.0, "Foreground p95 response, helper-only against shared, and the share of borrowed executions that overlapped foreground inference. [[MEASURED]] R-PAIR, R-PAIRH.")
    para(d, f"At light load the result is clean. Foreground deadline misses were 0 of 300 in every arm of every pair at both borrowed rates and both regimes, so the shared-minus-helper-only change is 0.0 percentage points per repeat and pooled, and all {R['paired']['paired8']['arms_ok']} foreground offers returned `OK`. The contention was real: 36 to 44 percent of borrowed GPU executions overlapped a foreground execution on the Jetson, and the GPU absorbed it within the deadline. Borrowing showed up only in the tail: foreground p95 rose from about 51 ms to 57 to 60 ms at 8/s and to 52 to 53 ms at 16/s, still about 40 ms inside the deadline.", align="j")
    para(d, f"With the foreground at a 50 ms period, about 61 to 68 percent of borrowed executions overlapped foreground ones, yet the steady regime again showed 0 misses in both arms (+0.00 pp). The variable regime showed {sum(H_['variable']['misses_base'])} misses helper-only against {sum(H_['variable']['misses_shared'])} shared out of 900 (+0.11 pp, per repeat +0.33, +0.33 and -0.33). All of those misses are in-flight-cap overflows, about 2.6 percent in *both* arms: a jittered arrival burst finds both slots busy at a 50 ms mean period, so they come from the foreground's own schedule and not from borrowing. Steady foreground p95 went from {H_['steady']['p95_base']:.0f} to {H_['steady']['p95_shared']:.0f} ms and p99 from {H_['steady']['p99_base']:.0f} to {H_['steady']['p99_shared']:.0f} ms.", align="j")
    para(d, "The honest reading is narrow. At these loads borrowing cost the helper tail latency and no deadline misses; +0.11 pp is inside the repeat spread of one request in 300, so I claim that no effect was detected, not that there is none. The 100 ms deadline is four times the 25 ms service time, which is part of why nothing broke, and I have not yet found the point where borrowing hurts; that would need a tighter deadline, a higher foreground rate or borrowing at the knee. The result holds for one foreground model and deadline at 25 W, and I do not generalise it to heavier foregrounds.", align="j")
    d.add_heading("5.6 Summary of the measured findings", 2)
    table(d, ["Finding", "Value", "Interpretation / limit", "Run"], [
        ["CPU-only borrowing", f"Jetson CPU {jc['p50']:.1f} ms against Pi {pt(4)['p50']:.1f} ms (Tiny, all cores)", "No advantage from the CPU. One pair of boards at 25 W.", "R-CPU"],
        ["CUDA speed-up", f"{jg['p50']:.1f} ms, {spd} times faster than six CPU threads", "ORT versions differ (1.22.0 and 1.32.0). Profile ran with the test link idle.", "R-CUDA"],
        ["Provider agreement", f"Max confidence difference {xp['max_conf_diff']:.1e}, coordinates {xp['max_coord_diff']:.1e}", "Two images only; tolerance 1e-3 applies to Pi CPU against Jetson CUDA.", "R-XP"],
        ["Clock bound", f"{clk['CLOCK_UNCERTAINTY_MS']} ms (qualifying window), 1 to 3 ms in later trials", "Relative alignment only, method frozen first.", "R-CLK, R-LOAD"],
        ["Helper capacity", "About 16 requests/s fully served, knee between 16 and 20", "Helper alone, one worker, 60 s trials.", "R-LOAD"],
        ["Failure mode", "All failures were fast helper-side RESOURCE_EXHAUSTED", "Backpressure, not queueing; no foreground load present.", "R-LOAD"],
        ["Constrained link", "Completions saturate near 3.9/s at 10 Mbit/s, +20 ms", "Ceiling of this configuration only; gap to the 8/s arithmetic unexplained.", "R-CONS"],
        ["Foreground interference", "0.0 pp at 8 and 16/s; heavy foreground +0.00 / +0.11 pp, overflow in both arms", "Tail latency cost only; no effect detected at these loads.", "R-PAIR, R-PAIRH"],
    ], [3.2, 5.4, 6.0, 1.8], "Measured findings in one place. [[MEASURED]] Each row cites its evidence label; none is a policy result.")

    # ---------- 6 ----------
    d.add_heading("6. Runtime Correctness on the Boards", 1)
    para(d, "The runtime of Section 3 was verified against a catalog of 31 scenarios, each with an executable expectation, and run on the boards under fault injection. [[IMPLEMENTED]] and [[MEASURED]] on R-RT, at runtime revision `ef30efa`, with the test-only provisional profile (1500 ms deadline and freshness, local estimate 121 ms, handoff estimate 25 ms, connect allowance 10 ms, helper pending cap 25).", align="j")
    d.add_heading("6.1 Method: scenarios, fault injection and the trace checker", 2)
    para(d, "Fault injection uses a userspace TCP proxy on the Pi (modes pass, refuse, refuse-window, reset-after, blackhole and delay) plus hooks behind a flag that is off unless asked for, and a dedup probe that sends timed, crafted attempts. The trace checker reads the Pi, Jetson and proxy traces and verifies them against the contract: one terminal outcome per observation, commit strictly before C, no dispatch after expiry, retry only on `UNAVAILABLE` and within budget, queue and dedup bounds, and refused work never reaching a worker. A scenario passes only if the checker reports zero violations and every expectation is met. A board driver deploys an exact revision on both boards over SSH without root, runs a preflight (revision, CUDA provider first, power mode, firewall, a reconnect probe of 100 connects, a handoff probe of 50 timeouts, and five served probe requests for the measured service time), runs the catalog, fetches traces and cleans up. A failed preflight bound goes back to the owner and the driver does not rescale it.", align="j")
    table(d, ["Scenarios", "Behaviour exercised", "Specification rows"], [
        ["F0a to F0c", "Matched smoke: Pi local, remote, remote with fallback; cross-provider comparison", "S6"],
        ["F1, F5, F7a to F7c, F8a, F8b, F9a, F9b", "Queue, ingress, overflow and bounds; expiry in queue; non-preemptible work", "S3, S5"],
        ["F10a to F10c, F11, F12a, F12b, F16", "Refused connect, reset, timeout and non-retryable failures; one budget-gated retry", "S7"],
        ["F2 to F4, F11, F13 to F16, F18, F21, F22", "Attach, expiry, replay, identity conflict, restart, cross-clock late result", "S8"],
        ["F6a, F6b", "Cutoff and freshness: commit strictly before C", "S6"],
        ["F19", "Bad input: zero dispatch", "S3"],
    ], [5.4, 8.0, 3.0], "Scenario coverage by specification row (31 scenarios; F17 and F20 ran on the workstation only). [[IMPLEMENTED]] checked on the boards in R-RT.")
    d.add_heading("6.2 Results", 2)
    para(d, f"All {R['rt']['scenarios']} catalog scenarios passed on the boards with 0 checker violations, and the approved 43-run repeat schedule is complete (F2 to F4, F11, F14 and F21 three times each). That is the union of three driver runs of 15, 24 and 4 runs; with a fourth run that repeated the preflight and the service-dependent scenarios after a review finding (Section 6.4), there were {R['rt']['executions']} executions, each with its own wire run ID. The reproduction tool re-ran the checker in memory on every trace and found no disagreement with the saved results. Timing was stable to a few milliseconds:", align="j", after=3)
    item(d, "-", "**F11, reset after admission:** attempt 1 `UNAVAILABLE` in 37.7 to 38.6 ms, attempt 2 `OK` with disposition `ATTACHED` in 369 to 377 ms across runs, committed 1085 to 1090 ms before C.")
    item(d, "-", "**F14, replay:** attempt 2 `REPLAYED` in 4.8 to 5.2 ms with no second dispatch; the retry after expiry returned `DEADLINE_EXCEEDED` in 4.1 to 4.3 ms.")
    item(d, "-", "**F21, late result:** attempt 1 `DEADLINE_EXCEEDED` after 602 to 603 ms against a 600 ms deadline, terminal outcome `REMOTE_FAILED` 3 to 4 ms after the cutoff, with derived margins of 150 ms either side.")
    item(d, "-", f"**Preflight against the profile:** reconnect p99 {R['rt']['reconnect_p99_final']:.2f} ms against a 10 ms allowance (n = 100), handoff overshoot p99 {R['rt']['overshoot_p99_final']:.2f} ms against the 25 ms estimate (n = 50), helper service p50 {R['rt']['service_p50_final']:.1f} ms (five samples).")
    item(d, "-", "**B01 smoke:** all three modes succeeded 3 of 3, and Pi CPU against Jetson CUDA agreed within 2.5e-4 over three pairs.")
    figure(d, FIG / "fig-rt.png", 14.0, "Elapsed time inside three observations on the boards: reset after admission with attach (F11), replay (F14) and late result (F21). [[MEASURED]] R-RT; values are the ranges quoted in the runtime acceptance record.")
    para(d, "These are the failure semantics working as designed. A retry after a reset attaches to the running work instead of dispatching again; a retry after a finished result replays it without touching the GPU; and a result that arrives after the cutoff is never committed. The F12a scenario, where a slow helper forces a timeout and a local fallback, committed 39.4 to 40.4 ms before C in its two runs.", align="j")
    d.add_heading("6.3 Per-value checks and the three accepted breaches", 2)
    para(d, "The test profile carries per-value checks derived from the profile. All were met except three, which are nominal breaches caused by scenario design. I disclose them, and the owner reviewed and ruled them acceptable breaches that the scenario design causes; no check was changed.", align="j")
    table(d, ["Check", "Evidence", "Result"], [
        ["Preflight reconnect p99 at most 10 ms; handoff overshoot p99 at most 25 ms", "p99 2.23 ms (n = 100); p99 3.19 ms (n = 50)", "met"],
        ["Non-late terminals commit at least 100 ms before C", "F0 1309 to 1458; F8 702 to 1095; F10a 1204; F10b 593; F12b 1382; **F12a 39.4 to 40.4**", "met except F12a: F12a waits out the 1500 ms deadline and falls back, so it commits close to C by construction"],
        ["Pi local work_end p99 at most 121 ms, maximum at most 146 ms", "F0a 103.5; F10b 104.9; F12 103.6; **F8a and F8b 401 to 405**", "met except F8: those scenarios pad the local service to about 400 ms to build a queue"],
        ["Retry attempt 2 rpc at most 100 ms", "**F10a attempt 2 293.7 ms**", "breach: attempt 2 includes the padded helper service of that scenario"],
        ["Validation p99 at most 1 ms with the local lane busy", "maximum 0.233 ms", "met"],
        ["F12a fallback placement minus library deadline at most 25 ms", "3.4 ms (4 placements, 2 runs)", "met"],
        ["B01 rpc p99 at most 66 ms, no reconnect", "maximum 59.8 ms (n = 6)", "met"],
        ["Queue, cache, occupancy and overflow limits", "checked against the run_start limits on every trace", "met (0 violations)"],
    ], [5.2, 6.2, 5.0], "Per-value checks of the test profile against the board evidence. [[MEASURED]] R-RT. The three accepted scenario-design breaches are F12a, F10a attempt 2 and the F8 local service.")
    d.add_heading("6.4 What was found, and what may not be claimed", 2)
    para(d, "An independent review of the first board evidence found that the preflight service time was one sample, not five: four of five probe requests were refused because the probe timeout equalled the helper's request-validity cap. A green summary had hidden it. The driver was fixed so that preflight fails on any refusal or on fewer than five samples, the preflight and the service-dependent scenarios were re-run on the boards with the approved probe size and warm-up, and the service p50 moved from 49.1 to 47.6 ms with every derived margin and every result unchanged. Earlier runs also used a smaller reconnect probe (n = 20, approved 100) and warm-up (3, approved 10); this is recorded. The board driver had never run for real and needed three fixes to workstation-side code only; none touched the runtime, the contract or a pass criterion. Three failed attempts are kept.", align="j")
    para(d, "What may not be claimed: F17 and F20 have workstation evidence only; the handoff estimate was measured on an idle Pi over loopback and end to end only by F12a, so a loaded Pi is not covered; F12a's tail is unmeasured because it ran twice and sits outside the repeat schedule; the B01 comparison has three pairs and no empty detection list; most scenarios ran once, which shows the contract paths work on hardware but does not measure the tails of the margins; and every setting is test-provisional, not frozen.", align="j")

    # ---------- 7 ----------
    d.add_heading("7. Policies and the Evaluation Harness", 1)
    callout(d, "IMPLEMENTED, not measured on the boards", ["Policies B0 to B5 and their evaluation harness are built on the verified runtime and tested on a workstation with a fake-service model. The comparison on the boards was not run, so no policy result is reported, and no policy is claimed to be better."], fill="E2EFDA", edge="548235")
    para(d, "The policy layer adds a route-cost estimator and reply-timing tracker (the estimate for the remote route is learned from the helper's observed replies), helper-side guards (the B3 rolling service-time allowance and the B4 foreground-aware check on helper backlog, slack and next release, rechecked at dispatch because the earlier check can go stale before work starts), and a separate-process foreground stream. The B4 guard is conservative by construction: it walks a serial timeline of foreground work, while the measured GPU ran foreground and borrowed work concurrently without misses, so B4 may refuse work the device could have absorbed. Relaxing it would be a contract change for the owner. A policy that never probes the helper never learns its reply time, so a conservative estimate can keep it local indefinitely; the harness found this directly, when a slow helper meant the estimator never saw an OK reply.", align="j")
    para(d, "The evaluation harness runs the real helper, foreground stream and requester as separate loopback processes against a shared fake device that serialises work on purpose, which is the opposite of how the Jetson GPU behaved at the measured loads. Its outputs carry the label *harness exercised, not a result* (R-POL, and a 396-test suite), and a workstation curve is never a tradeoff, a guard result or a held-out result. Metrics come from retained traces: timely valid and timely useful rate over all offered observations, foreground miss rate, paired deltas in percentage points with foreground p95 and p99 response deltas and minimum slack, and sweep tables that list every point and select nothing. Because the measured foreground never missed, a curve on a miss axis would be flat, so the tail deltas and minimum slack are the visible signal.", align="j")
    para(d, "A resumable board driver is written: it runs stages in value order, gates each arm on remaining board-time budget, repeats a failed arm once and reuses the clock rules of Section 4.3. Its SSH paths have not run against hardware, and its held-out split, scoring and any setting freeze wait on five owner decisions (board parameters, scoring and split, analysis rules, setting freeze, and whether the requester keeps trying remote during an outage). The held-out manifest is a draft only. This is the work that Section 12 lists first.", align="j")

    # ---------- 8 ----------
    d.add_heading("8. Fleet Simulation (SIMULATED)", 1)
    callout(d, "SIMULATED, not measured", ["Everything in this section comes from a discrete-event simulator, calibrated from three measured inputs and many assumed ones. It illustrates mechanisms in a fleet far larger than my two-board testbed. It is not a measurement and not a prediction. Its foreground damage for always-borrow policies rests on an assumed shared queue: it is an assumption-driven upper bound, and the measured paired runs (0.0 pp at 8 and 16/s) contradict it at light load."], fill="FBE4D5", edge="B44A00")
    para(d, "The simulator is seeded, stdlib-only Python. Vehicles release periodic observations with deadlines. Jetson-like helpers have a bounded FIFO, one worker and a periodic foreground task. Links have latency, jitter, loss and bandwidth, and scenarios can fail helpers and degrade links. It implements B0 to B5 with a YOLOX-Nano local fallback where the design allows it. The same seed gives identical output. I built it to compare the six policies at a scale the testbed cannot reach and to choose which experiments deserve board time.", align="j")
    d.add_heading("8.1 Calibration: what is measured and what is assumed", 2)
    table(d, ["Input", "Value", "Basis", "Source"], [
        ["Pi Tiny service, 4 threads (local)", "101.3 / 103.7 / 107.0 / 120.6 / 141.4 ms (min, p50, p95, p99, max)", "[[MEASURED]]", "R-CPU"],
        ["Pi Nano service, 4 threads (fallback)", "48.6 / 50.9 / 53.1 / 54.7 / 72.1 ms", "[[MEASURED]]", "R-CPU"],
        ["Jetson Tiny service, CUDA (helper and foreground)", "21.2 / 24.8 / 27.5 / 30.4 / 31.0 ms", "[[MEASURED]]", "R-CUDA"],
        ["Direct wired link round trip", "0.29 ms mean", "[[MEASURED]]", "R-CLK0"],
        ["Service-time sampler", "Piecewise-linear through the five quantiles", "Assumed shape", "Simulator"],
        ["Local fallback reserve", "Nano p95 + 2 ms = 55.1 ms", "Derived", "R-CPU"],
        ["Wireless link", "4 ms one-way base, 0.5 ms/km, lognormal jitter 0.3, 100 Mb/s, 1% loss with 50 ms retransmit", "Assumed", "None"],
        ["Payloads, workload, queues, mobility", "160 KB request, 2 KB response; periods 80 to 200 ms, deadline 140 ms, foreground period 100 ms and deadline 60 ms; helper borrowed queue 4, local waiting cap 1, failure detection 50 ms, B3 depth allowance 2; speeds 6 to 14 m/s on a 250 m grid, helpers at centre plus a ring", "Assumed", "None"],
        ["Contention model", "Foreground and borrowed work share one FIFO worker", "Assumed (the real foreground is a separate process, and measured pairs show no misses)", "None"],
    ], [4.6, 6.6, 2.8, 2.4], "Calibration table. Everything marked Assumed has no measurement behind it. Full list in `sim/CALIBRATION.md`.")
    para(d, "Loaded-helper variance and cross-process GPU contention were not in the calibration, and the paired runs of Section 5.5 now show the shared-FIFO assumption is wrong at light load. B3's settings were not swept or frozen on calibration data and no miss budget was approved, so B3 and B4 results are illustrations and not a tuned comparison.", align="j")
    d.add_heading("8.2 Scenarios and results", 2)
    para(d, "Four scenarios were run with seeds 1, 2 and 3: **city-rush-hour** (40 vehicles, 5 helpers, load ramps to 1.5 times between 60 and 100 s), **helper-failure-t60** (nominal load, two helpers fail at 60 s and recover at 100 s), **link-degradation** (all links degrade from 40 to 80 s, latency x4, bandwidth x0.25, +3% loss) and **lab-pair** (one Pi-like requester and one Jetson-like helper at 10 Hz, mirroring the testbed). In every scenario the foreground baseline is B0, with the same seeded foreground schedule and failures.", align="j")
    rows = []
    for p, v in crh.items():
        sd = v["timely_rate_by_seed"]
        rows.append([p, v["name"], pc(v["timely_useful_rate_mean"]), f"{min(sd) * 100:.1f} to {max(sd) * 100:.1f}", f'{v["fg_miss_change_pp_mean"]:.1f}', f'{v["helper_utilization_mean"] * 100:.0f}%'])
    table(d, ["Policy", "Name", "Timely useful (%)", "Seed range (%)", "Foreground change (pp, upper bound)", "Helper util."], rows, [1.4, 4.4, 2.6, 2.6, 3.2, 2.2],
          "City rush hour, mean over 3 seeds. [[SIMULATED]] S-city-rush-hour, calibrated from R-CPU, R-CUDA and R-CLK0. The foreground change is an assumption-driven upper bound (shared FIFO). B3 and B4 settings are not tuned.", align=["l", "l", "r", "r", "r", "r"])
    figure(d, FIG / "fig-sim-tradeoff.png", 9.0, "Timely useful rate against simulated foreground interference, city rush hour. [[SIMULATED]] S-city-rush-hour, 3 seeds. The dotted line marks the measured 0.0 pp at light load; the simulated foreground values are an assumption-driven upper bound.")
    para(d, f"Three patterns stand out, and I label each as a property of the model. B2 ({pc(crh['B2']['timely_useful_rate_mean'])}%) and B5 ({pc(crh['B5']['timely_useful_rate_mean'])}%) have high timely rates but a simulated foreground rise of {crh['B2']['fg_miss_change_pp_mean']:.0f} and {crh['B5']['fg_miss_change_pp_mean']:.0f} points, because nothing protects the helper from borrowed work in the model. B3 ({pc(crh['B3']['timely_useful_rate_mean'])}%) and B4 ({pc(crh['B4']['timely_useful_rate_mean'])}%) give up only 1 to 2 points of timely rate against B5 and keep the simulated foreground change to {crh['B3']['fg_miss_change_pp_mean']:.1f} and {crh['B4']['fg_miss_change_pp_mean']:.1f} points. B1, remote only, collapses to {pc(crh['B1']['timely_useful_rate_mean'])}% because the helpers saturate. The direction is plausible, but the foreground figures for B1, B2 and B5 are upper bounds that the assumed shared FIFO inflates, and the measured pairs (0.0 pp at 8 and 16/s) contradict them at light load. The sizes matter less than the direction, and I do not quote any of them as a foreground effect.", align="j")
    figure(d, FIG / "fig-sim-fg.png", 13.5, "Simulated change in foreground deadline-miss rate by policy and scenario, an assumption-driven upper bound; the diamond marks the measured 0.0 pp at light load. [[SIMULATED]] same runs. B0 never borrows, so its change is zero by construction.")
    para(d, "The other scenarios fit the same story (Appendix B). Under helper failure, B3 and B4 reach about 99% with a simulated foreground change of 3 to 5 points, and B1 stays near 36%. Under link degradation, B2 falls to 89% while B3 and B4 hold near 99%; I have not traced why in the model, but B2 is the policy that does not screen its choice against the deadline. In lab-pair, a single requester at 10 Hz never saturates the helper, so every remote policy reaches 100% (B4 99.9%) with no foreground change. That matches the measurements, where the helper's 24.8 ms service time against a 100 ms period leaves plenty of headroom, and it is a useful check that the simulator does not invent contention where the testbed has none. It also means the two-board testbed will not separate B3 from B4 or B2 from B5 without deliberately loading the helper.", align="j")

    # ---------- 9 ----------
    d.add_heading("9. Live Demo Prototype (Not the Reviewed Runtime)", 1)
    callout(d, "PROTOTYPE of the fallback idea", ["The demo backend is a prototype that shows the fallback idea to an audience. It is not the reviewed runtime of Section 3, is committed on the presentation branch (demo code 8e274bd), and has no retry, deduplication or bounded-queue contract."], fill="E2EFDA", edge="548235")
    para(d, "I built the demo because a deadline-bound request that moves to the local path when the helper dies is easier to see than to describe. The requester process on the Pi has three policies: LOCAL, REMOTE and FALLBACK. Each request has a per-request deadline. REMOTE gets the whole remaining deadline. FALLBACK gives the remote call the remaining time minus an estimate of local latency (a moving average of local runs), and skips remote with a recorded `SKIPPED_BUDGET` when that is under 15 ms. Any non-OK remote status runs local Tiny. This is a simplification of the budget rule in Section 3.4, and I would not cite it as evidence for the contract.", align="j")
    para(d, "A laptop server shows telemetry from both boards (CPU, GPU and temperature at 1 Hz, plus the helper log) in a dashboard over a WebSocket. It has mock and replay modes for rehearsal without boards, a loopback helper with a stub detector for workstation testing, and a control that kills and restarts the helper to trigger the fallback on stage.", align="j")
    para(d, "I ran the demo on the real boards on 27 November (fleetmesh c0c22b3, demo code 8e274bd; recordings DEMO). With a 200 ms deadline at 6 req/s, local Tiny on the Pi took 103 ms median (106 ms p95) and the Jetson CUDA remote path 52 ms median (57 ms p95), both end to end. Killing the helper moved FALLBACK to the local path with every deadline met (worst request 172 ms), and the first remote request came about 5 s after the restarted helper reported ready (5.3 s in the recording). At 12 req/s local alone collapsed (1.44 s median, 1 of 60 on time, consistent with a utilisation above 1: 12 per second times 0.103 s is about 1.24) while remote held 48 ms. Only 6 and 12 req/s were recorded. These are recordings of the prototype, not controlled evidence: no run directory under `runs/` exists for them, the recordings had state lines stripped and metadata added by hand, the FALLBACK local reserve is a running average and not a p95, and the dashboard hit rate ignored requests that raised an exception before a later fix. A review of the demo caught that its slides had quoted a recovery time shorter than the 5.3 s in the recording, and rates that were never recorded; both were corrected.", align="j")

    # ---------- 10 ----------
    d.add_heading("10. Verification, Review and Reproducibility", 1)
    d.add_heading("10.1 Independent review", 2)
    para(d, "Every milestone was reviewed by an agent that was never its author, against the contract and the saved evidence. The table lists what review and failures forced. Each item would have weakened a later result had it gone unnoticed.", align="j")
    table(d, ["Problem", "How it was found", "Fix", "Effect"], [
        ["Half-span clock model chosen after seeing a result", "Independent reviewer recomputed the bound", "Reverted; drift-based model frozen in code before the window", "Bound moved from 4 ms to 2 ms because the method changed, not the clocks"],
        ["onnxruntime-gpu 1.31.1 has no kernel for this GPU", "First Slice node failed with cudaErrorNoKernelImageForDevice", "Pinned 1.32.0 by wheel hash in a separate environment", "CUDA profile became possible and reproducible"],
        ["Hung SSH job aborted a load trial", "210 s limit on trial b1 at 8/s", "Hard SSH timeouts in the driver; trial repeated and both attempts kept", "Sweep completed with 21 of 21 trials"],
        ["Retry and channel-design weaknesses; a pre-admission pixel check flaw", "Review of the runtime plan", "Fixed in the plan before any code was written", "Runtime started from a reviewed design"],
        ["Runtime and board-driver reviews P1, P2 and P3 each returned revise-first", "Independent review against the contract", "Fixed and re-reviewed before hardware", "P1: helper admitted expired work (wrong entry time). P2: a call with no gRPC deadline was admitted, and refusals skipped the end-of-wait event. P3: the driver would have bypassed the fault proxy and preflight could never pass"],
        ["Preflight service time was one sample, not five", "Review read the raw traces", "Probe timeout below the cap; fail on any refusal or short sample", "Service p50 49.1 to 47.6 ms; results unchanged"],
        ["Demo quoted a recovery time shorter than recorded, and unrecorded rates", "Demo review against the recording", "Corrected to about 5 s (5.3 s recorded)", "Slides match the evidence"],
        ["Semantic merge conflict: the runtime test built its arguments by hand and the policy work added three fields", "Test of the merged tree, not each side", "Merged tree tested; failing test fixed", "A merge of two reviewed branches needs its own test"],
        ["A 64-key dedup fixture cap silently limited sweep points", "Review of the harness", "Sweep reports every refusal reason per point; cap sized from offers", "Curve ends reflect the policy, not the ledger"],
        ["The foreground stream's script mode published idle heartbeats", "Review of the harness", "Fixed so the stale-signal and recheck scenarios can be produced", "B4 would otherwise have admitted work it should refuse"],
        ["The reproduction tool wrote a file into saved evidence", "Review of the tool", "Fixed with a test that hashes every run directory before and after", "Read-only promise now tested; evidence hash unchanged"],
    ], [4.6, 3.4, 4.6, 3.8], "Review-driven and failure-driven fixes. [[MEASURED]] where a number appears; the review items are process records and not measurements.", font_size=8)
    d.add_heading("10.2 Testing the tests: mutation testing", 2)
    para(d, "The reviewers inserted deliberate bugs (mutants) into a copy of the code and checked that the tests fail. The first helper tests killed 5 of 16 mutants and the requester core 17 of 20, which showed that a green suite said little. After the first fix pass 53 of 56 were killed, and two of the three survivors died once tests were added. After the board-driver fixes, the reviewer's mutants plus new ones numbered 86 and 84 were killed. The two survivors are one equivalent mutant (nothing can finish an observation before an `UNAVAILABLE` outcome, so the change is unobservable) and one that cannot be tested on Windows (leaving the port-reuse option on). A reviewer also found that the first mutation harness reused stale bytecode, so its log was unreliable until bytecode writing was disabled.", align="j")
    d.add_heading("10.3 Reproducibility", 2)
    para(d, f"A reproduction tool (`python -m fleetmesh.reproduce`) recomputes every headline number from the raw traces and per-run summaries and compares it with what is quoted, offline and read-only, in about 10 seconds. It reuses the project's own validators for traces and clocks. The first run (reproduce-20261127T040221Z) made 300 checks: 295 PASS and 5 MISMATCH. All five were documentation errors, corrected in the docs and not in the data: the per-repetition p50 spread (0.18 to 0.90 ms, up to 1.46 ms, which an earlier draft understated), the CUDA speed-up ({spd} times over six CPU threads, which an earlier draft rounded down), the borrowed overlap at 16/s (36.3 to 40.9 percent), and the overlap for the heavier foreground (60.8 to 65 and 60.8 to 68 percent). After the corrections the tool recomputes **{R['summary']['PASS']} checks with 0 mismatches** against this report's data ([[MEASURED]] R-REPRO), with {R['summary']['NOTE']} noted items such as rejected clock models whose code was not retained and preflight statistics saved without raw samples. The constrained-link, paired-foreground and runtime tables of this report are read from the tool's output by `refresh_data.py`, not typed by hand. The tool's read-only guarantee is itself tested: the evidence hash is unchanged before and after a run.", align="j")
    d.add_heading("10.4 Process and git", 2)
    para(d, "I used five agent roles: an Orchestrator, a Planner, a Reviewer, an Implementer and a QA agent. The Planner and Reviewer ran on the stronger model and the others on the cheaper one. The rules came from usage limits as much as from quality: contexts stay small, each delegate gets one bounded task, agents are reused across related steps so the cache stays warm, and authorship, review and QA are kept separate so review is genuinely independent. Scheduled cache keep-alive pings were tried and stopped, because a resumed agent replayed its whole final report for no benefit. Git was kept simple: small changes go straight to the main branch, a larger work stream gets a branch merged with an explicit non-fast-forward merge and then deleted, and commits are small Conventional Commits.", align="j")
    para(d, "Lessons. **Fix the method before the data:** a number from a method chosen after the result is not evidence. **Failures are data:** the 1.31.1 CUDA failure, aborted profile launches, the hung SSH job and the management-link drops are all kept because they explain why the final runs look the way they do. **A passing test suite says little until it fails when the logic is wrong:** mutation testing and independent review found what green summaries hid. **Admission matters more than routing:** this is a hypothesis from the simulator, and the board comparison is what would turn it into a result.", align="j")

    # ---------- 11 ----------
    d.add_heading("11. Limitations", 1)
    para(d, "Attribution key: [M] a limit of the measurements, [R] a limit of the runtime evidence, [P] a limit of the policy work, [S] a limit of the simulation, [D] a limit of the demo, [I] my interpretation. No claim generalises beyond this testbed.", align="j")
    para(d, "**Threats to validity.** (1) The 4.1 times speed-up is profiled service time. End to end it is about 2 times: the helper worker p50 is about 47 ms and the end-to-end p50 about 52 ms, against 104 ms local on the Pi. (2) The 100 ms foreground deadline is four times the 25 ms service time, so 0.0 pp at light load is expected and not evidence of safety; the heavy regime missed about 2.6 percent in both arms. (3) The Nano local fallback runs at 50.9 ms, but its accuracy cost against Tiny was not measured. (4) Timely useful inference was not measured on the boards. (5) F12a ran twice, with the fallback starting 147 ms before C against a 141 ms local maximum; the planned late risk of about 1 percent was not measured. (6) The load, link and paired results came from the first-stage helper `c0c22b3` (single worker, no waiting room), not from the verified runtime `ef30efa` (pending cap 25), so they describe the first-stage helper.", align="j", after=4)
    for t in [
        "**[M] Two boards, one model family, one link.** The numbers describe one Pi 5 and one Orin Nano at 25 W, one direct link, one ambient condition and evidence from about two days. MAXN_SUPER was not tried; I would repeat the CUDA profile there as a separately approved, labelled run.",
        "**[M] Mixed software versions.** The CPU baselines used ONNX Runtime 1.22.0 and the CUDA runs 1.32.0. The ONNX stage alone being about 7 times faster makes a version effect unlikely to explain the gap, but a CPU profile on 1.32.0 would settle it. Cross-provider agreement rests on two smoke images and three runtime pairs, none with an empty detection.",
        "**[M] Load and link.** The knee was measured with the helper alone and one worker, and the fall in latency under load is not explained beyond the observed GPU clock changes. The constrained-link ceiling (3.9/s against the 8/s arithmetic) and the source of its refusals were not isolated, and only one shaping configuration and one direction were tested.",
        "**[M] Foreground: 0.0 pp holds only at a 100 ms deadline** with 10/s and 20/s foregrounds, and the heavier 50 ms pair showed overflow in both arms. The point where borrowing starts to hurt was not found.",
        "**[M] Clock claims are relative.** The 2 ms bound supports relative Pi-to-Jetson alignment, not UTC; it was qualified on the unshaped link, and every shaped or paired trial was qualified again.",
        "**[R] Provisional profile, mostly single runs.** The runtime profile is test-provisional, most scenarios ran once (43 runs in all), F12a's tail is unmeasured, F17 and F20 have workstation evidence only, the handoff estimate was measured on an idle Pi, and three per-value checks are nominally breached by scenario design (accepted).",
        "**[P] No board comparison of the policies.** The held-out split and scoring are pending owner decisions. Workstation curves come from a fake device that serialises work, the opposite of the measured GPU, so they are not results. B4 is conservative by construction, and a policy that never probes never learns.",
        "**[S] The simulation is only as good as its assumptions.** Three inputs are measured and most are assumed. The foreground damage is an upper bound contradicted at light load, there are 3 seeds and no confidence intervals, B3 and B4 are untuned, and the Nano fallback counts as fully useful.",
        "**[D] The demo is a prototype** with no dedup, bounded queue or retry. Its recordings had metadata added by hand and are not under `runs/`, and its local reserve is a running average.",
        "**[I] Process.** The work was done by an agent workflow under usage limits. The owner made the decisions, and delegated approvals were bounded and recorded.",
    ]:
        para(d, t, align="j", after=4)
    table(d, ["Spec row", "Requirement (short)", "Status"], [
        ["S1", "Matched inference on both boards, providers recorded", "Measured (R-CPU, R-CUDA, R-XP)"],
        ["S2", "Reproducible inputs and release schedules", "Measured (seeded subset; schedule files reused with matching digests)"],
        ["S3", "Placement separate from admission; refused work never runs", "Partly: refusals and zero dispatch on bad input measured (R-LOAD; R-RT F7, F19); B2 to B5 never ran on the boards, and S3 needs the Pi to pick a route from measured costs"],
        ["S4", "Protect the foreground with bounded admission", "Partly: paired helper-only against shared trials measured (R-PAIR, R-PAIRH); B3 allowance and B4 guard on the workstation only"],
        ["S5", "Bounded queues, workers, dedup storage", "Measured against test-provisional bounds, not yet approved bounds (R-LOAD; R-RT F1, F7, F8, F9)"],
        ["S6", "Commit strictly before the cutoff", "Measured (R-RT F0, F6)"],
        ["S7", "Fallback, one budget-gated retry, one terminal outcome", "Measured (R-RT F10, F11, F12, F16)"],
        ["S8", "Duplicate suppression; parallel race", "Dedup measured (R-RT); parallel race not run"],
        ["S9", "Matched B0 to B5 comparisons, tuned reserve", "Not run on the boards; workstation only (R-POL)"],
        ["S10", "Timely useful inference and foreground deltas from traces", "Partly: foreground deltas measured (R-PAIR); timely useful scoring not run (needs the approved split)"],
    ], [1.6, 7.0, 7.8], "Coverage of the specification rows [S1]: measured, workstation only, or not run.", font_size=8.5)

    # ---------- 12 ----------
    d.add_heading("12. Future Work", 1)
    para(d, "In order of how much each should change the conclusions: (1) the held-out board comparison of B0 to B5, which needs the five owner decisions of Section 7 and at least 90 minutes of board time; (2) tighter foreground regimes, with a shorter deadline or a higher foreground rate, to turn the null result into a measured tradeoff and give B3 and B4 something to separate; (3) TensorRT on the Jetson; (4) policy experiments on the constrained link; (5) the parallel-race and smaller-model (Nano) fallback experiments; and (6) a Wi-Fi comparison under matched conditions. If a simple policy such as B0 or B2 turns out to be as good as the tuned ones under controlled conditions, that is the result I will report.", align="j")

    # ---------- 13 ----------
    d.add_heading("13. Conclusion", 1)
    para(d, f"A small node can borrow a stronger neighbour's GPU under a hard deadline and a safe local fallback, and the measurements say when that pays. Only the accelerator makes it pay: {spd} times faster than six CPU threads, while the Jetson CPU merely ties the Pi. The helper serves every request up to about 16/s and then refuses fast, so overload leaves the requester time to run locally. At the tested loads borrowing cost the helper tail latency and no deadline misses (0.0 pp), and a constrained link moves the bottleneck to the network. The runtime built around these facts held on the boards under fault injection (31 of 31 scenarios, 0 checker violations), the tests that proved it were themselves checked (84 of 86 mutants killed), and every quoted number recomputes from raw traces (299 checks).", align="j")
    para(d, "What I do not have is any policy result from the boards, and I do not claim that any policy is best. The simulation suggests that informed admission protects the helper at little cost in timeliness, but its foreground figures are an assumption-driven upper bound that the measurements contradict at light load. The next experiment is concrete: find where borrowing starts to hurt a tighter foreground, and then run B0 to B5 on the boards against that regime.", align="j")

    # ---------- refs ----------
    d.add_heading("References", 1)
    refs = [
        "[1] Dong, M., Fu, Y., Li, C., Tian, M., Yu, F. R., & Cheng, N. (2025). Task Offloading and Resource Allocation in Vehicular Cooperative Perception With Integrated Sensing, Communication, and Computation. IEEE Transactions on Intelligent Transportation Systems, 26(6).",
        "[2] Cuervo, E., Balasubramanian, A., Cho, D., Wolman, A., Saroiu, S., Chandra, R., & Bahl, P. (2010). MAUI: Making Smartphones Last Longer with Code Offload. ACM MobiSys 2010, 49-62.",
        "[3] Kang, Y., Hauswald, J., Gao, C., et al. (2017). Neurosurgeon: Collaborative Intelligence Between the Cloud and Mobile Edge. ACM ASPLOS 2017. https://doi.org/10.1145/3037697.3037698",
        "[4] Dean, J., & Barroso, L. A. (2013). The Tail at Scale. Communications of the ACM, 56(2), 74-80.",
        "[5] Ge, Z., Liu, S., Wang, F., Li, Z., & Sun, J. (2021). YOLOX: Exceeding YOLO Series in 2021. arXiv:2107.08430. https://arxiv.org/abs/2107.08430",
        "[6] ONNX Runtime developers. ONNX Runtime. https://onnxruntime.ai",
        "[7] Lin, T.-Y., Maire, M., Belongie, S., et al. (2014). Microsoft COCO: Common Objects in Context. ECCV 2014, 740-755. arXiv:1405.0312. https://arxiv.org/abs/1405.0312",
        "[8] gRPC and Protocol Buffers documentation. https://grpc.io and https://protobuf.dev",
        "[9] Mills, D., Martin, J. (Ed.), Burbank, J., & Kasch, W. (2010). Network Time Protocol Version 4: Protocol and Algorithms Specification. RFC 5905; chrony documentation, https://chrony-project.org",
        "[10] Kwon, W., Li, Z., Zhuang, S., et al. (2023). Efficient Memory Management for Large Language Model Serving with PagedAttention. SOSP 2023. https://doi.org/10.1145/3600006.3613165",
        "[S1] FleetMesh Checkpoint 1 specification, fleetmesh/docs/checkpoint-1/specification.md.",
        "[S2] FleetMesh Checkpoint 1 architecture and contracts, fleetmesh/docs/checkpoint-1/architecture-and-contracts.md.",
    ]
    for r in refs:
        q = para(d, r, size=9.5, after=3); q.paragraph_format.left_indent = Cm(0.8); q.paragraph_format.first_line_indent = Cm(-0.8)

    # ---------- appendix ----------
    d.add_heading("Appendix A. Reproducibility Index", 1)
    para(d, "Commands are shown as run from the implementation repository root (`fleetmesh/`) in PowerShell 5.1 unless noted. Board passwords are read only from the environment variable `FM_SUDO_PW` and are never stored. Raw run directories are local evidence and are not committed to the public repository. The `week1-`, `week2-` and `week3-` prefixes are run-series directory names; renaming them would break the reproduction tool and the audit trail.", align="j")
    table(d, ["Item", "Run ID", "Command or note"], [
        ["Warm CPU profiling", ids["cpu"], "`powershell -File runs/week1-cpu-warm-driver/run-b1.ps1`; seed 20261127, 64 images, 10 warm-ups, 10 repetitions"],
        ["Jetson CUDA profile", ids["cuda"] + " (profile-20261126T213339Z)", "`driver/run-profile.ps1` in the run; ORT 1.32.0 wheel sha256 44c13542...530f2"],
        ["Clock qualification", ids["clock"], "`python src/clock_qualification.py collect` then `bound`, drift-based model; 12 minute window, 5 s cadence"],
        ["Cross-provider smoke", ids["xprov"], "`smoke-board.sh`; see `max-diff.txt`"],
        ["Remote load pilot", ids["load"], "`pilot.ps1 -Mode ramp`, then `-ResumeDir runs/" + ids["load"] + " -Mode sweep -Arms normal,constrained`"],
        ["Constrained link", ids["constrained"], "Pi egress shaper `netem.sh` (prio qdisc with a netem child: 10 Mbit/s, +20 ms, UDP 123 bypass); same schedules as the normal sweep; `compare.py` in the run"],
        ["Paired foreground, 8/s and 16/s", ids["paired8"] + "; " + ids["paired16"], "`paired.ps1`; 100 ms period, 100 ms deadline, cap 2, 300 offers, 3 repeats; `extract-summary.py` reads the pair files"],
        ["Paired foreground, 50 ms period", ids["pairedh"], "`paired.ps1 -KneePeriodMs 125 -FgPeriodMs 50 -Links normal -Repeats 3 -StartLeadSec 60`"],
        ["Runtime acceptance", "; ".join(ids["rt"]), "`python -m fleetmesh.acceptance boards --deployment runs/<private deployment>.json` (CORE set; `--full` for every scenario; `--only` for a subset); workstation: `python -m fleetmesh.acceptance workstation`"],
        ["Policy harness", ids["pol"], "`python -m fleetmesh.policy_runs workstation` (harness exercised, not a result); board stage written, not run"],
        ["Reproduction", ids["repro"], "`python -m fleetmesh.reproduce [--report-data FILE] [--deck-data FILE]`; read-only, about 10 s"],
        ["Direct link", ids["direct"], "`RUNBOOK.md`; ICMP result in week1-clock-20261126T201632Z"],
        ["Simulation", "S-* (seeds 1, 2, 3)", "`python -m fleetmesh_sim run all --seeds 1,2,3` in `sim/`; `python -m unittest discover -s tests`"],
        ["This report", "report/data.json", "`python build.py --refresh` then `python build.py` using the venv with matplotlib, python-docx and pywin32"],
    ], [3.4, 5.6, 7.4], "Reproducibility index. Run IDs match directories under `fleetmesh/runs/`; simulation commands run from the simulator folder.")
    para(d, "Runtime revisions on the boards: `c0c22b3` for the profiling, load, constrained and paired runs (installed archive sha256 7614bbfd...), and `ef30efa` for the acceptance runs (archive sha256 a4311683...). The dataset manifest sha256 for the 64-image calibration subset is recorded in R-CPU, as are the Tiny and Nano manifest digests. The Pi and Jetson run on a seeded replay, so a rerun uses the same images and release schedules.", align="j")
    d.add_heading("Appendix B. Simulation Results for All Scenarios", 1)
    rows = []
    for sc in ["city-rush-hour", "helper-failure-t60", "link-degradation", "lab-pair"]:
        for p, v in S[sc]["comparison"].items():
            rows.append([sc if p == "B0" else "", p, pc(v["timely_useful_rate_mean"]), f'{v["fg_miss_change_pp_mean"]:.1f}', f'{v["helper_utilization_mean"] * 100:.0f}%'])
    table(d, ["Scenario", "Policy", "Timely useful (%)", "Foreground change (pp, upper bound)", "Helper util."], rows, [4.0, 1.6, 3.4, 4.0, 2.6],
          "All scenarios, mean over seeds 1 to 3. [[SIMULATED]] S-city-rush-hour, S-helper-failure-t60, S-link-degradation, S-lab-pair. Not measurements; the foreground change rests on an assumed shared FIFO and is an upper bound that the measured 0.0 pp at light load contradicts.", align=["l", "l", "r", "r", "r"])

    q = para(d, "*Report scope: the measured numbers come from my own runs on two physical boards and are saved under the run IDs above. The simulation numbers are not measurements. The policies B0 to B5 are built and tested on a workstation and were not measured on the boards, and the demo is a prototype.*", size=9.5)
    return d


def to_pdf(docx_path, pdf_path):
    import win32com.client
    w = win32com.client.DispatchEx("Word.Application"); w.Visible = False
    try:
        doc = w.Documents.Open(str(docx_path))
        doc.Fields.Update()
        for i in range(doc.TablesOfContents.Count):
            doc.TablesOfContents(i + 1).Update()
        doc.Fields.Update()
        doc.Save()
        doc.ExportAsFixedFormat(str(pdf_path), 17)  # wdExportFormatPDF
        n = doc.ComputeStatistics(2)
        doc.Close(False)
        return n
    finally:
        w.Quit()


def main():
    if "--refresh" in sys.argv:
        import refresh_data; refresh_data.main()
    import figures; figures.all_figs()
    D = json.loads((HERE / "data.json").read_text(encoding="utf-8"))
    d = build_doc(D)
    d.save(OUT_DOCX)
    print("wrote", OUT_DOCX)
    if "--no-pdf" not in sys.argv:
        print("pages:", to_pdf(OUT_DOCX, OUT_PDF)); print("wrote", OUT_PDF)


if __name__ == "__main__":
    main()
