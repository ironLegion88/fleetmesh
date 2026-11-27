"""Build report/FleetMesh-Report.docx and .pdf.

    python build.py              # figures + docx + pdf (Word COM) from data.json
    python build.py --refresh    # first re-read run directories and sim outputs into data.json
    python build.py --no-pdf     # skip the Word/PDF step

Use the venv at ..\\..\\FleetMesh-Presentation\\.venv (matplotlib, python-docx, pywin32).
All numbers in tables and figures come from data.json; narrative numbers cite the run IDs in Table 1.
"""
import json, sys, subprocess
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
    clk, xp, L, S = D["clock"], D["xprov"], D["load"], D["sim"]
    crh = S["city-rush-hour"]["comparison"]
    pc = lambda x: f"{x * 100:.1f}"

    # ---------- cover block ----------
    d.add_paragraph("FleetMesh: Borrowing a Neighbour's Accelerator Without Missing Deadlines", style="Title")
    para(d, "*A Measured Study of Deadline-Aware Edge Inference on a Raspberry Pi 5 and a Jetson Orin Nano, with a Labelled Fleet Simulation*", after=6, size=11)
    for k, v in [("ML Systems research report", ""), ("Author", "Sarthak Rathi"), ("Institution", "Ashoka University"),
                 ("Scope", "Measurements are from my own runs on two physical boards and are tied to run IDs. Simulation results are labelled SIMULATED. The deadline-aware runtime and the policy comparison on the boards (Weeks 2 to 4) are not built.")]:
        q = d.add_paragraph(); q.paragraph_format.space_after = Pt(1)
        if not v:
            H._run(q, k, bold=True, color=H.BLUE, font=H.HEAD, size=10)
        else:
            H._run(q, k + ": ", bold=True, color=H.BLUE, font=H.HEAD, size=10); H._run(q, v, size=10, font=H.HEAD)

    d.add_heading("Abstract", 1)
    para(d, "A small device often sits next to a more capable neighbour that is only partly busy. Borrowing that neighbour's accelerator could help the weaker device, but it adds transfer and queueing delay, and it can make the neighbour miss its own deadlines. FleetMesh asks when borrowing is worth it, with one rule held fixed: the helper decides what it admits. The testbed is a Raspberry Pi 5 requester and a Jetson Orin Nano helper on an isolated Ethernet link, running pretrained YOLOX detectors through ONNX Runtime and unary gRPC.", align="j")
    para(d, f"This report is mostly about what I have measured so far. I commissioned the testbed, profiled both boards on CPU and the Jetson on CUDA, checked that the two providers agree, qualified a relative clock bound after rejecting two sampling-error models, and ran a remote load pilot to find where the helper stops accepting work. The CPU-only result is negative: the Jetson CPU needs {jc['p50']:.1f} ms against {pt(4)['p50']:.1f} ms on the Pi, so borrowing without the accelerator gains nothing. With CUDA the same model takes {jg['p50']:.1f} ms. In the pilot every request succeeded up to about 16 requests/s, the knee lies between 16 and 20 requests/s, and every failure was an explicit helper-side refusal. I also built a fleet simulation calibrated from these runs, which illustrates mechanisms and predicts nothing, and a demo prototype of the fallback idea. A short section at the end describes the design intent for Weeks 2 to 4. None of it is implemented, and no policy comparison on the boards is reported.", align="j")
    para(d, "**Keywords:** edge inference; deadline-aware offloading; admission control; ONNX Runtime; Jetson Orin Nano; clock qualification; load testing; discrete-event simulation.", align="j")

    # ---------- 1 ----------
    d.add_heading("1. Introduction", 1)
    para(d, "A delivery robot running a perception model has a heavy workload that benefits from acceleration, and a localisation and planning loop that is lighter but has to finish on time, every time. Across a group of devices the spare capacity is uneven: one board may have only a small CPU while its neighbour has an accelerator that is briefly idle. Sharing inference over a local network sounds like an easy win.", align="j")
    para(d, "It is not automatically one. Remote execution adds serialisation, network, queueing and return time, and a result that arrives after its deadline is worth nothing. Borrowed work also competes with the helper's own processing. Low measured utilisation on the helper does not mean capacity that can safely be lent, because the helper's own demand can change after it accepts a request. Even a very fast accelerator may not help if most of the request path is spent elsewhere. My central question is therefore: *how can heterogeneous edge devices share neural inference while meeting the requester's deadlines and limiting interference with the helper's latency-sensitive local work?*", align="j")
    para(d, "I scoped the project small on purpose. There are two physical devices, one model family and a deterministic image replay, because a small system can be checked completely. The aim is a result I can defend from saved evidence, not a large fleet. The report therefore puts its weight on the measured work (Sections 4 and 5), supported by a simulation study that is clearly separated from it (Section 6) and by a record of the decisions and fixes along the way (Section 8). The design intent for the remaining weeks gets one short section (Section 10). This is my own course project with no teammates, so I also record how the work was divided among reviewed agent roles, since that process shaped what I can and cannot claim.", align="j")
    para(d, "**How to read the numbers.** Every number carries one of three tags and a run ID. [[MEASURED]] means it was produced on the physical boards and is saved under a run directory. [[SIMULATED]] means it came from the simulator, which uses a small set of measured inputs and many assumptions. [[PLANNED]] means a design intention that has not been run. The tags mark where a number comes from, not how good it is. Table 1 maps the short run labels used below to full run IDs. I do not claim that any policy is better on the real boards: B0 to B5 are not implemented there.", align="j")
    table(d, ["Label", "Run ID or source", "What it holds"], [
        ["R-CPU", ids["cpu"], "Warm host-local CPU profiles, Pi and Jetson"],
        ["R-CUDA", ids["cuda"], "Jetson CUDA installation, provider proof, warm profile"],
        ["R-CLK", ids["clock"], "Qualifying 12 minute clock window (drift-based bound)"],
        ["R-CLK0", "week1-clock-20261126T201632Z", "First clock record, direct-link bring-up, half-span result"],
        ["R-XP", ids["xprov"], "Pi CPU against Jetson CUDA cross-provider smoke"],
        ["R-DIR", ids["direct"], "Direct-link runbook and clock-source decision evidence"],
        ["R-TENDA", "week1-tenda-c0c22b3-20261126T181830Z", "Matched Pi local and Jetson gRPC smoke (old cable, 100 Mb/s)"],
        ["R-LOAD", ids["load"], "Remote load pilot: 12-step ramp, 21-trial sweep, clock and margin analysis"],
        ["S-*", "FleetMesh-Presentation/sim/out/<scenario>/summary.json", "Simulation summaries: city-rush-hour, helper-failure-t60, link-degradation, lab-pair"],
    ], [2.0, 8.4, 6.0], "Evidence key. Short labels used in the text and table captions, with the run directories under `fleetmesh/runs/` that hold the raw data.")

    # ---------- 2 ----------
    d.add_heading("2. Where FleetMesh Fits", 1)
    para(d, "**Cooperative perception and offloading.** The closest recent paper I read is Dong et al. on vehicular cooperative perception [1]. They propose an integrated sensing, communication and computation framework that decides what sensing data to share, which vehicles take part and how the work is processed, and they solve the resulting mixed-integer problem with a sensing-task allocation algorithm plus a proximal-policy-optimisation method for offloading and resource allocation. Their evaluation is simulation-based. FleetMesh differs in scale and in what is optimised. It is a two-device physical testbed, it treats the helper's own deadline-bound workload as something to protect, and it uses simple, inspectable policies instead of a learned allocator. I treat [1] as motivation and vocabulary, not as a baseline, since the settings are not comparable.", align="j")
    para(d, "**Partitioning and offloading in general.** MAUI [2] decides at run time which methods of a smartphone application to execute remotely, using measured connection conditions, to save energy and improve responsiveness. Neurosurgeon [3] splits a neural network between a mobile device and a datacentre at a layer boundary, predicting per-layer latency and power, and reports that the best choice depends on the network and the model. I checked their publication details and abstracts but did not re-read the full papers for this report. What I take from them is the habit of measuring per-device cost before choosing a placement, which is what Week 1 does.", align="j")
    para(d, "**Tail latency and redundant requests.** Dean and Barroso [4] discuss why tail latency matters at scale and describe techniques such as hedged requests, which send a duplicate request and use whichever answer arrives first, trading extra load for lower tail latency. FleetMesh's separate parallel variant (first valid result wins) is a small instance of that trade, and I plan to record the losing work so the cost is visible instead of hidden.", align="j")
    para(d, "**Models, data and tooling.** The detector is YOLOX [5], run through ONNX Runtime [6] on COCO 2017 validation images [7], with gRPC and Protocol Buffers [8] for the wire. Clock alignment uses chrony and the NTP model [9]. A lesson from my midsem review of PagedAttention [10] carries over directly: the fastest isolated component need not give the best system, so each choice should be judged at the level of the whole request path. Here that means a faster accelerator does not by itself make remote execution the right choice.", align="j")

    # ---------- 3 ----------
    d.add_heading("3. System Design", 1)
    para(d, "The design below is the reviewed Checkpoint 1 specification [S1] and contracts [S2]. It is a design record. Only the pieces named in Section 5 have been exercised on the boards.", align="j")
    figure(d, FIG / "fig-architecture.png", 13.8, "System architecture. The Pi replays observations and chooses a route. The Jetson independently runs a periodic foreground stream and decides whether it can admit each borrowed request. [[PLANNED]] design; the Week 1 runs exercised the inference path, gRPC path and monitor inputs only.")
    d.add_heading("3.1 Roles", 2)
    para(d, "The **requester** (Raspberry Pi 5, 8 GB) replays recorded COCO images at scheduled release times, estimates the cost of each route, and commits at most one valid result per observation. The **helper** (Jetson Orin Nano, 8 GB) serves a preinstalled, allowlisted model over unary gRPC, runs its own independent periodic YOLOX-Tiny foreground stream, and owns admission. Placement and admission are separate on purpose: the requester may choose remote, and the helper may still refuse, even in remote-only mode. This stops the requester from treating reported spare capacity as a promise.", align="j")
    d.add_heading("3.2 Wire contract", 2)
    para(d, "The service is `/fleetmesh.v1.InferenceService/Infer`, a unary call defined in proto3. Every attempt carries an identity: run ID, request ID, attempt number, observation ID, the SHA-256 of the original JPEG bytes, and the SHA-256 of the model manifest. The helper checks the JPEG digest on every submission, including retries, and rejects an identity that conflicts with an earlier one. Detections use a normalised format and failures use structured gRPC statuses with reason details, so a refusal, a timeout and an expiry can be told apart in the traces. Unknown or unbounded fields are rejected, and message sizes, decoded-image dimensions and detection counts are bounded [S2].", align="j")
    d.add_heading("3.3 Deadlines and the commit point", 2)
    para(d, "For an observation released at time R on the Pi's monotonic clock, the application deadline is D and the freshness cutoff is F, both derived from R. Everything uses the effective cutoff C = min(D, F). The Pi commits a result only if final validation finishes strictly before C, checked inside one atomic commit with a final monotonic clock read. A result at or after C is late, even if it was otherwise correct. Each offered observation ends in exactly one recorded terminal outcome, and later or losing outcomes are trace events only. Elapsed time is always measured on one host's monotonic clock. The Jetson never subtracts a Pi timestamp. It receives the remaining validity and the RPC time remaining, and it samples its own clock at request entry [S2].", align="j")
    figure(d, FIG / "fig-timeline.png", 14.5, "Time budget for one observation under sequential fallback. The remote caller waits at most C minus the profiled local-attempt reserve, so a feasible local fallback remains possible. [[PLANNED]] design.")
    d.add_heading("3.4 Fallback and the single retry", 2)
    para(d, "Where a policy allows sequential fallback, the requester reserves the profiled time for one local attempt when local completion is feasible, and caps the remote wait at C minus that reserve. It recomputes the budget just before dispatch and skips the call if the budget is already gone. After a remote failure it rechecks whether a local attempt still fits. Exactly one remote retry is allowed, and only after a gRPC `UNAVAILABLE`, only if the estimate still fits while preserving the reserve. The retry reuses the logical request identity, increments the attempt number and shrinks the RPC deadline, but never moves C. A timeout, a refusal or a malformed call never triggers a retry. The reason is that a transport failure or cancellation does not prove that inference stopped on either board.", align="j")
    d.add_heading("3.5 Admission, queues and duplicates", 2)
    para(d, "Both boards use bounded FIFO queues with explicit worker counts, and the helper reserves a slot, any policy allowance and a deduplication entry atomically before it enqueues work. Work that has expired in the queue leaves without running the model. Duplicates are keyed on (run ID, request ID). A matching retry attaches to active work only before the original work expiry, or replays a retained result strictly before that expiry. After expiry, nothing replays and nothing is redispatched, and a compact tombstone persists for the run so the same key never dispatches twice. Admission refusals carry explicit reasons, which lets the evaluation prove that refused work never reached an inference worker [S2].", align="j")
    d.add_heading("3.6 Clocks", 2)
    para(d, "Deadlines are enforced on each host's monotonic clock, so wall-clock agreement is needed only to start paired runs together and to check cross-host coverage. For that, the Jetson acts as the Pi's sole chrony reference over the direct link, with NTP never shaped. The qualification criteria are a bound of at most 5 ms and at most 10 percent of the smallest cross-host timing margin. The bound supports relative alignment and does not support any absolute UTC claim (Section 5.4).", align="j")
    d.add_heading("3.7 The six policies and the metrics", 2)
    table(d, ["Policy", "Placement rule", "Fallback"], [
        ["B0", "Local only", "None"],
        ["B1", "Remote only; helper may still refuse", "None"],
        ["B2", "Estimated fastest route; not screened against C", "Budget-gated Tiny fallback"],
        ["B3", "Fixed reserve: helper-side rolling service-time allowance", "Budget-gated Tiny fallback"],
        ["B4", "Foreground-informed: helper backlog, slack and next release, rechecked at dispatch", "Budget-gated Tiny fallback"],
        ["B5", "Remote first, local fallback", "Budget-gated Tiny fallback"],
    ], [1.6, 9.8, 5.0], "The six primary scheduling policies. [[PLANNED]] for the boards; the same labels are used in the simulator (Section 6). A smaller-model (YOLOX-Nano) and a parallel-race variant are kept separate from this comparison.")
    para(d, "Two outcomes matter. **Timely useful inference** is the fraction of *all offered* observations for which the Pi delivered one valid result before C that also passes the person-detection criterion, with rejections, expiries and wrong detections staying in the denominator. **Foreground interference** is the change, in percentage points, in the Jetson's foreground deadline-miss rate between a sharing run and its matched helper-only run. Supporting measures are latency, refusals, retries, fallbacks and wasted work [S1].", align="j")

    # ---------- 4 ----------
    d.add_heading("4. Testbed Commissioning and Method", 1)
    d.add_heading("4.1 The testbed", 2)
    para(d, "The requester is a Raspberry Pi 5 (8 GB) on 64-bit Raspberry Pi OS Lite. The helper is a Jetson Orin Nano 8 GB developer kit booting JetPack 7.2.2 (Jetson Linux 39.2.2) from NVMe, run at NV Power Mode 25 W. The test link is a direct Pi-to-Jetson cable with static addresses and no gateway or DNS, while a separate Wi-Fi path carries SSH and management. The helper's port is restricted to the Pi at the firewall, and a laptop connection was dropped while Pi requests were allowed. Keeping management traffic off the test link matters, because it keeps later latency measurements from sharing the wire with my own commands.", align="j")
    para(d, "Inputs are original JPEG bytes from a deterministic COCO 2017 validation subset (seed 20261127, 64 images, smoke images excluded). Both boards use the same pinned YOLOX-Tiny ONNX file, preprocessing and label map. The downloaded weights matched the official release digests byte for byte in a workstation provenance run (`upstream-asset-verification/official-20261126`). Timing is service time per image on the board's monotonic clock, split into decode, preprocess, ONNX and postprocess stages. Warm profiling uses 10 warm-ups and 64 images at 10 repetitions (640 samples per configuration), with persistent sessions and preloaded JPEGs. I report p50, p95 and p99 and keep every run, including failed attempts, so that nothing is chosen after seeing results. Settings that depend on profiling (deadlines, queue limits, margins, scoring parameters) need owner approval before they are frozen.", align="j")
    d.add_heading("4.2 Commissioning in order", 2)
    para(d, "Table 3 lists the bring-up steps in the order they happened, including the ones that failed. I include the failures because several of them changed later choices.", align="j")
    table(d, ["Step", "What happened", "Outcome and what it changed", "Run"], [
        ["Matched smoke, 100 Mb/s switch", "Pi-local and Pi-origin Jetson gRPC on COCO images 139 and 308391.", "16 and 0 detections on both paths, one-to-one match at zero tolerance. The empty reply carries status OK. First end-to-end check of the contract.", "R-TENDA"],
        ["Direct link", "Cable swapped for CAT6A; link negotiated 1000 Mb/s, MTU 1500; four bound ICMP probes.", "RTT 0.230 / 0.288 / 0.414 ms (min / mean / max). No cause claimed for the speed change; earlier runs labelled old-cable.", "R-CLK0, R-DIR"],
        ["Clock reference", "Compared Cloudflare NTP with a local reference.", "Best root delay about 164 ms against a 5 ms budget, so the Jetson became the Pi's only reference.", "R-DIR"],
        ["Numerical edge case", "On the Pi, Tiny gave raw probabilities of exactly -2^-24 on two images, which a strict range check rejected.", "A bounded-clip diagnostic gave 16 detections and a valid empty result. Owner accepted values within 2^-23 of [0, 1] with clipping on both boards. Cause of the variant unverified.", "workstation-rounding"],
        ["Warm CPU profile", "Four launches aborted before the profile completed.", "All kept. Final profile: per-repetition p50 drift at most 0.3 ms, throttle register 0x0 in all 306 samples.", "R-CPU"],
        ["Jetson CUDA", "onnxruntime-gpu 1.31.1 loads but fails on the first Slice node; 1.32.0 works.", "Pinned 1.32.0 with a wheel hash and 19 packages. All 2178 profiled nodes on CUDA. First inference takes about 0.7 s, so the helper must warm up.", "R-CUDA"],
        ["Cross-provider smoke", "Pi CPU against Jetson CUDA on the two pinned images.", "One-to-one agreement within 1e-3 (Section 5.3).", "R-XP"],
        ["Clock qualification", "Two sampling-error models rejected, a third frozen before the window.", "2 ms bound over a 12 minute window (Section 5.4).", "R-CLK0, R-CLK"],
        ["Load pilot", "A dry run, then a 12-step ramp and a 21-trial sweep.", "Capacity about 16 requests/s, knee between 16 and 20 (Section 5.6). One hung SSH job kept and repeated.", "R-LOAD"],
    ], [3.0, 4.6, 6.8, 2.0], "Commissioning log. [[MEASURED]] where a number appears; run labels as in Table 1. Failed attempts are listed because they shaped later steps.")
    para(d, "A few interruptions deserve a mention. A laptop Wi-Fi change dropped the hotspot that the boards use for management, and a later Pi management dropout lasted about five minutes. I checked both for reboots and clock effects and found none. A setup check also rejected a harmless display form of the bound address, which I fixed in the check and not in the data. These are small, but a repeat on another day would be stronger evidence than a single session.", align="j")

    # ---------- 5 ----------
    d.add_heading("5. Measured Results", 1)
    para(d, "All results in this section are [[MEASURED]] on the physical boards. The runtime revision on the boards is `c0c22b3`. Settings are marked draft by the project's own rule until the owner confirms them. The load pilot is complete for the normal arm. The paired foreground trials and the constrained-link arm have not run.", align="j")
    d.add_heading("5.1 Warm CPU profiles", 2)
    rows = [[f'{r["board"]} {r["model"]}', r["provider"], r["threads"], f'{r["p50"]:.1f}', f'{r["p95"]:.1f}', f'{r["p99"]:.1f}', f'{r["onnx_p50"]:.1f}', "R-CPU" if r["run"] == "cpu" else "R-CUDA"] for r in D["profiles"]]
    table(d, ["Board and model", "Provider", "Threads", "p50", "p95", "p99", "ONNX p50", "Run"], rows, [3.0, 3.4, 1.6, 1.4, 1.4, 1.4, 1.9, 2.0],
          "Warm service time per image in milliseconds. [[MEASURED]] R-CPU and R-CUDA, 640 samples per row, 25 W mode.", align=["l", "l", "r", "r", "r", "r", "r", "l"])
    figure(d, FIG / "fig-profiles.png", 15.0, "Warm service p50 with p95 whiskers. [[MEASURED]] R-CPU, R-CUDA. The CPU baselines used ONNX Runtime 1.22.0 and the CUDA runs used 1.32.0.")
    para(d, f"Four threads make Pi Tiny {pt(1)['p50'] / pt(4)['p50']:.1f} times faster than one thread ({pt(1)['p50']:.1f} to {pt(4)['p50']:.1f} ms, derived from Table 4). On one thread the Jetson CPU is {jc1['p50'] / pt(1)['p50']:.1f} times slower than the Pi, and at all cores they tie ({jc['p50']:.1f} against {pt(4)['p50']:.1f} ms). So **CPU-only borrowing gives no advantage** on this hardware. YOLOX-Nano on the Pi at four threads ({pn(4)['p50']:.1f} ms) is about half the Tiny service time, which is what makes it a plausible local fallback. Every profiled operator ran on `CPUExecutionProvider` ({pt(4)['events']} Tiny and {pn(4)['events']} Nano events, no fallback), per-repetition p50 drifted by 0.3 ms or less, and the Pi `get_throttled` register read 0x0 in all 306 samples. The all-core tails are heavier, with single samples reaching 177.6 ms on the Jetson and 141.4 ms on the Pi, and I treat those as outliers, not as a distribution.", align="j")
    d.add_heading("5.2 Jetson CUDA execution", 2)
    para(d, f"With onnxruntime-gpu 1.32.0 (CUDA 13.2, cuDNN 9.20) in a separate environment, Tiny runs entirely on `CUDAExecutionProvider`: {jg['events']} profiled node events per probe, none on CPU. Warm service p50 is {jg['p50']:.1f} ms at one thread and {jg6['p50']:.1f} ms at six, against {jc['p50']:.1f} ms for six CPU threads. That is {jc['p50'] / jg['p50']:.1f} times faster than the six-thread CPU and {pt(4)['p50'] / jg['p50']:.1f} times faster than the Pi's best Tiny result (both derived). Once the model is this fast, decode, preprocess and postprocess make up about half the service time, so the host path, not the network, dominates. Thread count no longer matters.", align="j")
    para(d, "Two cautions come from the process. First, onnxruntime-gpu 1.31.1 loads and lists the CUDA provider but fails on the first Slice node with `cudaErrorNoKernelImageForDevice`, because its wheel carries no kernel image for this GPU. Version 1.32.0 works, so I pinned it with a wheel hash. That failure is kept in the evidence as a finding. Second, the first inference in a process takes about 0.7 s for CUDA and cuDNN initialisation, so a helper must warm up before it reports ready. TensorRT was left out of this environment because its runtime adds 2.4 GB, and is listed under future work.", align="j")
    d.add_heading("5.3 Cross-provider agreement", 2)
    para(d, f"CUDA output is not bit-identical to CPU output, because TF32 is enabled by default. On the two pinned smoke images, Pi CPU against Jetson CUDA agreed one to one with a maximum confidence difference of {xp['max_conf_diff']:.1e} and a maximum normalised-coordinate difference of {xp['max_coord_diff']:.1e} ([[MEASURED]] R-XP, and the earlier comparison in R-CUDA). The owner chose a 1e-3 tolerance on both quantities for Pi CPU against Jetson CUDA comparisons only, with TF32 left on. Same-provider checks keep exact agreement. The observed maxima are about three times and eight times below that tolerance, which is comfortable, though two images are a small sample.", align="j")
    d.add_heading("5.4 Clock qualification and the decision behind it", 2)
    para(d, "Paired runs need the two boards' wall clocks aligned well enough to start together and to check coverage. The first question was the reference source. Cloudflare NTP's best observed root delay was about 164 ms against a 5 ms budget, so no external source could qualify. The owner chose the Jetson as a local reference for the Pi over the direct link, with NTP never shaped (evidence in R-DIR).", align="j")
    para(d, "The harder question was how the *sampling error* of the diagnostic should enter the bound. Three options were considered:", align="j", after=3)
    item(d, "1.", "**Half-span** adds half of the `chronyc tracking` call span per host. It reported 4 ms on the first run (R-CLK0). It assumes where inside the call the reply was formed, which is an assumption and not a measurement. I picked it after seeing a first result, so it was rejected, by the owner and by the independent reviewer.")
    item(d, "2.", "**Full-span** adds the whole collection span per host. It reported 16 ms for the first three-call collector and 7 ms when only the tracking exchange is charged. It measures how long the collector took to run, which is a property of the tool and not of the clocks.")
    item(d, "3.", "**Drift-based** charges only what the clock can do while a reading ages: rate x (worst gap or source age, plus sample span), using chrony's measured frequency and skew. It was chosen by the owner on 27 November and frozen in code before the qualifying window.")
    table(d, ["Model", "Reported bound (ms)", "Status", "Run"], [
        ["Fixed 10 ppm drift (comparison)", "1", "Reported beside the result", "R-CLK"],
        ["Drift-based (adopted)", str(clk["CLOCK_UNCERTAINTY_MS"]), "Passes 5 ms bound", "R-CLK"],
        ["Half-span", "4", "Rejected, chosen after seeing a result", "R-CLK0, R-CLK"],
        ["Full-span", "7 to 16", "Rejected, charges collector latency", "R-CLK0, R-CLK"],
    ], [5.4, 3.4, 5.6, 2.0], "Clock bound under each sampling-error model. [[MEASURED]] R-CLK0 and R-CLK. Only drift-based is a qualifying result.", align=["l", "r", "l", "l"])
    figure(d, FIG / "fig-clock.png", 10.5, "Reported clock uncertainty by model against the 5 ms budget. [[MEASURED]] R-CLK0, R-CLK.")
    para(d, f"Under the frozen model, the 12 minute window ({clk['samples']} samples per board at 5 s, no step, restart, reboot or source change, Pi selected the Jetson throughout) gave `CLOCK_UNCERTAINTY_MS` = {clk['CLOCK_UNCERTAINTY_MS']}, passing the 5 ms criterion ([[MEASURED]] R-CLK). The terms were a maximum Pi E of {clk['client_max_E_ms']:.3f} ms, a combined drift rate of {clk['drift_rate_ppm']:.1f} ppm, a worst source age of {clk['worst_source_age_s']:.1f} s and a maximum sample span of {clk['max_sample_span_s'] * 1e3:.1f} ms. The 10 percent check against the smallest cross-host timing margin was open at this point and was closed by the load pilot (Section 5.6). The bound supports relative alignment only. A Pi management-link outage of about five minutes preceded the window without any reboot or clock effect.", align="j")
    para(d, "I report the post-hoc half-span choice and its reversal on purpose. A pass is only meaningful if the method was fixed before the data. Here an independent reviewer recomputed the model, and the bound changed from 4 ms to 2 ms because the method changed, not because the clocks did.", align="j")
    d.add_heading("5.5 Direct link and matched smoke", 2)
    para(d, "After the owner replaced the direct cable with CAT6A, the link negotiated 1000 Mb/s full duplex with MTU 1500, up from 100 Mb/s on the earlier cable, and four bound ICMP probes gave a round-trip minimum, mean and maximum of 0.230, 0.288 and 0.414 ms ([[MEASURED]] R-CLK0, `direct-up-JetsonWifi.txt`; four probes is a small sample). The earlier matched smoke through the Tenda switch (R-TENDA, 100 Mb/s) is the first end-to-end check: Pi-local inference and Pi-origin Jetson gRPC each returned 16 detections for COCO image 139 and zero for image 308391, and a one-to-one comparison passed at zero tolerance. Both are small checks. Their value is that the whole path works before any load is applied.", align="j")
    d.add_heading("5.6 Remote load pilot", 2)
    para(d, "The pilot offers Pi-origin requests to the Jetson helper (CUDA provider, one helper worker, four client workers) in two stages. A ramp steps the offered rate through 1 to 64 requests/s in 30 s steps. A sweep then offers 0.25 to 2 times a capacity anchor of 16 requests/s in 60 s trials, in three shuffled blocks, so every cell appears once per block (7 rates and 21 trials in all). All 21 trials completed ([[MEASURED]] R-LOAD). This is a pilot to find the operating range and the margin for the clock check. It is **not** a policy comparison, and the helper ran alone, with no foreground stream.", align="j")
    rows = []
    for s_ in L["ramp"]:
        refused = s_["statuses"].get("RESOURCE_EXHAUSTED", 0); ok = s_["statuses"].get("OK", 0)
        rows.append([f'{s_["offered_per_s"]:.1f}', f'{s_["success_per_s"]:.1f}', ok, refused, f'{refused / max(1, ok + refused) * 100:.0f}%'])
    table(d, ["Offered/s", "Successful/s", "OK", "RESOURCE_EXHAUSTED", "Refused"], rows, [2.8, 3.2, 2.4, 4.4, 2.4],
          "Ramp steps (30 s each). [[MEASURED]] R-LOAD, 4 client workers, 1 helper worker, CUDA provider.", align=["r"] * 5)
    figure(d, FIG / "fig-load.png", 12.5, "Successful responses per second against offered rate. [[MEASURED]] R-LOAD. Hollow squares are the completed sweep trials.")
    para(d, "Up to about 16 requests/s every offered request succeeded. In the sweep the 16.1/s cell reached 99.9 percent (4 refusals in about 2,900 offers across three trials), the 20/s cell 97.3 percent, the 23.8/s cell 85.8 percent and the 32.3/s cell 50.3 percent. I therefore place the knee between 16 and 20 requests/s. Every failure in the ramp and the sweep was a helper-side `RESOURCE_EXHAUSTED` refusal. There were no timeouts, no expiries and no client-side overflow, and peak client in-flight never exceeded 2 against a cap of 4. Above the knee, successful throughput stays between 16 and 22 requests/s in the sweep and reaches 29 requests/s at the top of the ramp. That is non-monotonic, and I do not interpret it. The useful reading is qualitative: overload shows up as fast, explicit refusals and not as unbounded queueing, which is what the admission design is meant to do.", align="j")
    by = defaultdict(list)
    for s_ in L["sweep"]:
        by[round(s_["offered_per_s"], 1)].append(s_)
    rows = []
    for k in sorted(by):
        ss = by[k]; n = sum(x["offered"] for x in ss); ref = sum(x["statuses"].get("RESOURCE_EXHAUSTED", 0) for x in ss)
        rows.append([f"{k:.1f}", len(ss), f'{sum(x["success_per_s"] for x in ss) / len(ss):.1f}', f'{ref / n * 100:.1f}%', f'{sum(x["p50_ms"] for x in ss) / len(ss):.1f}', f'{sum(x["p95_ms"] for x in ss) / len(ss):.1f}'])
    total = L["planned_cells"] * L["planned_blocks"]
    table(d, ["Offered/s", "Trials", "Successful/s", "Refused", "p50 (ms)", "p95 (ms)"], rows, [2.6, 2.0, 3.0, 2.4, 2.8, 2.8],
          f"Sweep trials, averaged over three blocks ({len(L['sweep'])} of {total} planned trials in the normal arm). [[MEASURED]] R-LOAD. Latency is the successful-response time seen by the Pi.", align=["r"] * 6)
    para(d, "Latency has a surprising shape. At 4 requests/s the successful-response p50 is about 52 ms, roughly half the Pi's local Tiny service time of 103.7 ms, and it falls to about 35 ms at 23.8 requests/s. The helper's worker-side p50 falls the same way, from 47 ms to 31 ms, while the warm profile gave 24.8 ms for the model alone. Two readings seem plausible: the GPU clocks down when the helper is idle, or a fixed per-request cost is amortised at higher rates. I did not test either, so I report the trend and not a cause. It also means a single latency figure for the helper would mislead, and Week 2 will need to profile under a standing load.", align="j")
    para(d, "The pilot also closed the open clock question. All 33 accepted trials (12 ramp steps and 21 sweep trials) have a clock bound of 1 to 3 ms. The smallest cross-host timing margin is 2.18 s, the gap between the last outcome and the helper's stop request, in trial b1-normal-p50-w4. A bound of 3 ms is well under 10 percent of that margin, and the criterion would still hold for any deadline above 30 ms. The check depends on which margin one accepts as the relevant one, so I state the margin used. One attempt was repeated: the first b1 trial at 8/s hung on an SSH status call and hit its 210 s limit, so I kept it and re-ran it after adding hard SSH timeouts.", align="j")
    para(d, "Two decisions follow from these numbers. I did not run the eight-client-worker arm, because the refusals originate in the helper and the clients never used more than half their capacity, so more client workers cannot add capacity. And the paired foreground trials will use 8 requests/s as the primary rate (inside the fully served region, 125 ms period) with 16/s only as a stress case, since above the knee the helper only refuses and says little about interference with its own task.", align="j")
    callout(d, "PENDING: results that do not exist yet", [
        "Paired Jetson foreground trials (helper-only against shared, 8 requests/s primary, 16/s stress if time allows): not run. No foreground-interference number is reported from the boards.",
        "Constrained-link arm (10 Mbit/s with +20 ms on Pi egress, offered 4, 8, 12.8 and 16/s): not run. The 154 KB mean request means 10 Mbit/s should cap the link near 8 requests/s, but that is arithmetic, not a measurement.",
        "Live demo board test: done 2026-11-27 on the real boards; the figures are recording-derived demo numbers, not controlled evidence, and are reported only in Section 7.",
        "Until these exist, no interference or constrained-link number should be quoted from this report."])

    d.add_heading("5.7 Summary of the measured findings", 2)
    table(d, ["Finding", "Value", "Interpretation / limit", "Run"], [
        ["CPU-only borrowing", f"Jetson CPU {jc['p50']:.1f} ms against Pi {pt(4)['p50']:.1f} ms (Tiny, all cores)", "No advantage from the CPU. One pair of boards at 25 W.", "R-CPU"],
        ["CUDA speed-up", f"{jg['p50']:.1f} ms, {jc['p50'] / jg['p50']:.1f} times faster than six CPU threads", "ORT versions differ (1.22.0 and 1.32.0). Profile ran with the test link idle.", "R-CUDA"],
        ["Provider agreement", f"Max confidence difference {xp['max_conf_diff']:.1e}, coordinates {xp['max_coord_diff']:.1e}", "Two images only; tolerance 1e-3 applies to Pi CPU against Jetson CUDA.", "R-XP"],
        ["Clock bound", f"{clk['CLOCK_UNCERTAINTY_MS']} ms (qualifying window), 1 to 3 ms in the pilot", "Relative alignment only, unshaped link, method frozen first.", "R-CLK, R-LOAD"],
        ["Helper capacity", "About 16 requests/s fully served, knee between 16 and 20", "Helper alone, one worker, normal arm, 60 s trials.", "R-LOAD"],
        ["Failure mode", "All failures were helper-side RESOURCE_EXHAUSTED", "Fast refusal and not queueing; no foreground load present.", "R-LOAD"],
    ], [3.2, 5.4, 6.0, 1.8], "Measured findings in one place. [[MEASURED]] Each row cites its run label; none is a policy result.")

    # ---------- 6 ----------
    d.add_heading("6. Fleet Simulation Study (SIMULATED)", 1)
    callout(d, "SIMULATED, not measured", ["Everything in this section comes from a discrete-event simulator, calibrated from three measured inputs and many assumed ones. It illustrates mechanisms in a fleet far larger than my two-board testbed. It is not a measurement and not a prediction."], fill="FBE4D5", edge="B44A00")
    para(d, "The simulator is seeded, stdlib-only Python. Vehicles release periodic observations with deadlines. Jetson-like helpers have a bounded FIFO, one worker and a periodic foreground task. Links have latency, jitter, loss and bandwidth, and scenarios can fail helpers and degrade links. It implements B0 to B5 with a YOLOX-Nano local fallback where the design allows it. The same seed gives identical output. I built it to let the six policies be compared at a scale the testbed cannot reach, and to find which questions are worth the board time in Weeks 3 and 4.", align="j")
    d.add_heading("6.1 Calibration: what is measured and what is assumed", 2)
    table(d, ["Input", "Value", "Basis", "Source"], [
        ["Pi Tiny service, 4 threads (local)", "101.3 / 103.7 / 107.0 / 120.6 / 141.4 ms (min, p50, p95, p99, max)", "[[MEASURED]]", "R-CPU"],
        ["Pi Nano service, 4 threads (fallback)", "48.6 / 50.9 / 53.1 / 54.7 / 72.1 ms", "[[MEASURED]]", "R-CPU"],
        ["Jetson Tiny service, CUDA (helper and foreground)", "21.2 / 24.8 / 27.5 / 30.4 / 31.0 ms", "[[MEASURED]]", "R-CUDA"],
        ["Direct wired link round trip", "0.29 ms mean", "[[MEASURED]]", "R-CLK0"],
        ["Service-time sampler", "Piecewise-linear through the five quantiles", "Assumed shape", "Simulator"],
        ["Local fallback reserve", "Nano p95 + 2 ms = 55.1 ms", "Derived", "R-CPU"],
        ["Wireless link", "4 ms one-way base, 0.5 ms/km, lognormal jitter 0.3, 100 Mb/s, 1% loss with 50 ms retransmit", "Assumed", "None"],
        ["Payload sizes", "160 KB request, 2 KB response", "Assumed", "None"],
        ["Workload and deadlines", "Periods 80 to 200 ms per vehicle, deadline 140 ms, foreground period 100 ms and deadline 60 ms", "Assumed", "None"],
        ["Queues and failure handling", "Helper borrowed queue 4, local waiting cap 1, failure detection 50 ms, B3 depth allowance 2", "Assumed", "None"],
        ["Contention model", "Foreground and borrowed work share one FIFO worker", "Assumed (real foreground is a separate process)", "None"],
        ["Mobility and placement", "Speeds 6 to 14 m/s on a 250 m grid; helpers at centre plus a ring", "Assumed", "None"],
    ], [4.6, 6.6, 2.8, 2.4], "Calibration table. Measured inputs come from the Week 1 runs and everything marked Assumed has no measurement behind it. Full list in `sim/CALIBRATION.md`.")
    para(d, "Loaded-helper variance and cross-process GPU contention are not measured, and that is the biggest gap. The 0.29 ms link figure appears in the simulator's calibration notes without a located source. I traced it to the four-probe measurement in R-CLK0. B3's settings were not swept or frozen on calibration data and no miss budget was approved, so B3 and B4 results are illustrations and not a tuned comparison.", align="j")
    d.add_heading("6.2 Scenarios and results", 2)
    para(d, "Four scenarios were run with seeds 1, 2 and 3: **city-rush-hour** (40 vehicles, 5 helpers, load ramps to 1.5 times between 60 and 100 s), **helper-failure-t60** (nominal load, two helpers fail at 60 s and recover at 100 s), **link-degradation** (all links degrade from 40 to 80 s, latency x4, bandwidth x0.25, +3% loss) and **lab-pair** (one Pi-like requester and one Jetson-like helper at 10 Hz, mirroring the testbed). In every scenario the foreground baseline is B0, with the same seeded foreground schedule and failures.", align="j")
    rows = []
    for p, v in crh.items():
        sd = v["timely_rate_by_seed"]
        rows.append([p, v["name"], pc(v["timely_useful_rate_mean"]), f"{min(sd) * 100:.1f} to {max(sd) * 100:.1f}", f'{v["fg_miss_change_pp_mean"]:.1f}', f'{v["helper_utilization_mean"] * 100:.0f}%'])
    table(d, ["Policy", "Name", "Timely useful (%)", "Seed range (%)", "Foreground change (pp)", "Helper util."], rows, [1.4, 4.4, 2.6, 2.6, 3.2, 2.2],
          "City rush hour, mean over 3 seeds. [[SIMULATED]] S-city-rush-hour, calibrated from R-CPU, R-CUDA and R-CLK. B3 and B4 settings are not tuned.", align=["l", "l", "r", "r", "r", "r"])
    figure(d, FIG / "fig-sim-tradeoff.png", 9.8, "Timely useful rate against foreground interference, city rush hour. [[SIMULATED]] S-city-rush-hour, 3 seeds. The preferred corner is upper left.")
    para(d, f"Three patterns stand out, and I label each as a property of the model. B2 ({pc(crh['B2']['timely_useful_rate_mean'])}%) and B5 ({pc(crh['B5']['timely_useful_rate_mean'])}%) have high timely rates but raise foreground misses by {crh['B2']['fg_miss_change_pp_mean']:.0f} and {crh['B5']['fg_miss_change_pp_mean']:.0f} points, because nothing protects the helper from borrowed work. B3 ({pc(crh['B3']['timely_useful_rate_mean'])}%) and B4 ({pc(crh['B4']['timely_useful_rate_mean'])}%) give up only 1 to 2 points of timely rate against B5 and keep foreground change to {crh['B3']['fg_miss_change_pp_mean']:.1f} and {crh['B4']['fg_miss_change_pp_mean']:.1f} points. B1, remote only, collapses to {pc(crh['B1']['timely_useful_rate_mean'])}% because the helpers saturate. The ordering is plausible, but the foreground figures for B1, B2 and B5 are probably exaggerated by the assumed shared FIFO, so the sizes matter less than the direction.", align="j")
    figure(d, FIG / "fig-sim-timely.png", 15.5, "Timely useful rate by policy and scenario. [[SIMULATED]] S-city-rush-hour, S-helper-failure-t60, S-link-degradation, S-lab-pair; 3 seeds, mean.")
    figure(d, FIG / "fig-sim-fg.png", 15.5, "Change in foreground deadline-miss rate by policy and scenario. [[SIMULATED]] same runs. B0 never borrows, so its change is zero by construction.")
    para(d, "The other scenarios fit the same story (Appendix B). Under helper failure, B3 and B4 reach about 99% with a foreground change of 3 to 5 points, and B1 stays near 36%. Under link degradation, B2 falls to 89% while B3 and B4 hold near 99%; I have not traced why in the model, but B2 is the policy that does not screen its choice against the deadline. In lab-pair, a single requester at 10 Hz never saturates the helper, so every remote policy reaches 100% (B4 99.9%) with no foreground change. That matches the Week 1 numbers, where the helper's 24.8 ms service time against a 100 ms period leaves plenty of headroom, and it is a useful check that the simulator does not invent contention where the testbed has none. It also means the two-board testbed will probably *not* separate B3 from B4 or B2 from B5 without deliberately loading the helper. The Week 3 and 4 experiments need to create contention instead of waiting for it.", align="j")

    # ---------- 7 ----------
    d.add_heading("7. Live Demo Prototype (Not the Reviewed Runtime)", 1)
    callout(d, "PROTOTYPE of the fallback idea", ["The demo backend is a prototype that shows the fallback idea to an audience. It is not the reviewed Week 2 runtime, is committed on the presentation branch (demo code 8e274bd), and has no retry, deduplication or queue contract."], fill="E2EFDA", edge="548235")
    para(d, "I built the demo because a deadline-bound request that moves to the local path when the helper dies is easier to see than to describe. The requester process on the Pi has three policies: LOCAL, REMOTE and FALLBACK. Each request has a per-request deadline. REMOTE gets the whole remaining deadline. FALLBACK gives the remote call the remaining time minus an estimate of local latency (a moving average of local runs), and skips remote with a recorded `SKIPPED_BUDGET` when that is under 15 ms. Any non-OK remote status runs local Tiny. This is a simplification of the budget rule in Section 3.4, and I would not cite it as evidence for the contract.", align="j")
    para(d, "A laptop server shows telemetry from both boards (CPU, GPU and temperature at 1 Hz, plus the helper log) in a dashboard over a WebSocket. It has mock and replay modes for rehearsal without boards, a loopback helper with a stub detector for workstation testing, and a control that kills and restarts the helper to trigger the fallback on stage. Workstation rehearsals produced recordings and dashboard screenshots of the sequence: idle, running, helper down, helper back. Those are rehearsals with mock or stub inputs, so they show the interface and not any property of the boards.", align="j")
    para(d, "I ran the demo on the real boards on 27 November (fleetmesh c0c22b3, demo code 8e274bd; laptop dashboard recordings with run IDs demo-live-20261126T2344Z-steady-remote, ...T2346Z-helper-kill and ...T2352Z-contrast). With a 200 ms deadline at 6 req/s, local Tiny on the Pi took 103 ms median (106 ms p95) and the Jetson CUDA remote path 52 ms median (57 ms p95), both end to end. Killing the helper moved FALLBACK to the local path with every deadline met (worst request 172 ms), and the first remote request came about 5 s after the restarted helper reported ready. At 12 req/s local alone collapsed (1.44 s median, 1 of 60 on time) while remote held 48 ms. Only 6 and 12 req/s were recorded. These are [[MEASURED]] demo recordings, not controlled evidence: no run directory under runs/ exists for them, the recordings had state lines stripped and metadata added by hand, the FALLBACK local reserve is a running average and not a p95, and the dashboard hit rate ignored requests that raised an exception before the later fix.", align="j")

    # ---------- 9 ----------
    d.add_heading("8. Decisions, Review-Driven Fixes and Lessons", 1)
    para(d, "The owner decides scope and any undocumented choice. I recorded each decision with the options, the reasons, the date and the run IDs, and the table lists the ones that shaped the evidence.", align="j")
    table(d, ["Decision", "Options considered", "Chosen and why"], [
        ["Clock reference", "Cloudflare NTP; wait for a management source; Jetson over direct link", "Jetson, Pi-only. Best Cloudflare root delay was about 164 ms against a 5 ms budget."],
        ["Sampling-error model", "Half-span; full-span; drift-based", "Drift-based, frozen before the final data. The first two charge collector latency as clock error."],
        ["Warm profile size", "Smaller samples; 10 warm-ups, 640 samples", "10 and 640, since per-repetition p50 drift was 0.3 ms or less."],
        ["Power mode", "Keep 25 W; maximum; 25 W with a labelled repeat later", "Keep 25 W for comparability and add a repeat under separate approval."],
        ["Jetson accelerator", "CPU only; CUDA; CUDA and TensorRT", "CUDA with ORT 1.32.0 and 19 pinned packages. TensorRT deferred (2.4 GB)."],
        ["Cross-provider tolerance", "1e-3; disable TF32", "1e-3 on confidence and coordinates, Pi CPU against Jetson CUDA only, TF32 on."],
        ["Probability rounding", "Reject; fixed epsilon clip", "Accept within 2^-23 of [0, 1] and clip, both boards, after a diagnostic."],
        ["Load and shaping drafts", "Various rates and arms", "0.25 to 2 times capacity, 1 helper worker, 60 s trials, 3 balanced blocks, +20 ms constrained arm, NTP never shaped."],
        ["Eight client workers", "Run; skip", "Skip. Client in-flight peaked at 2 of 4 and refusals come from the helper."],
        ["Paired foreground trials", "8/s primary then 16/s; both rates; skip", "8/s primary (100% success), 16/s stress only if time allows. Foreground 100 ms period, 40 ms jitter, 100 ms deadline, 3 repeats."],
        ["Constrained link", "Various shapes", "10 Mbit/s plus 20 ms on Pi egress, no extra loss, NTP unshaped; only if time allows."],
    ], [3.4, 5.4, 7.6], "Owner decisions that shaped the Week 1 evidence, with the chosen option and reason. Sources: decisions record and run READMEs, 26 to 27 November.")
    d.add_heading("8.1 Fixes that came from review and from failures", 2)
    para(d, "The table below collects the changes that an independent review or a failed run forced. I list them as a group because each one would have weakened a later result if it had gone unnoticed.", align="j")
    table(d, ["Problem", "How it was found", "Fix", "Effect"], [
        ["Half-span clock model chosen after seeing a result", "Independent reviewer recomputed the bound", "Reverted; drift-based model frozen in code before the window", "Bound moved from 4 ms to 2 ms because the method changed, not the clocks"],
        ["Collector latency charged as clock error (full-span)", "Owner and reviewer questioned what the span measures", "Rejected; kept as a comparison row", "Avoided a 7 to 16 ms bound that no clock produced"],
        ["onnxruntime-gpu 1.31.1 has no kernel for this GPU", "First Slice node failed with cudaErrorNoKernelImageForDevice", "Pinned 1.32.0 by wheel hash in a separate environment", "CUDA profile became possible and reproducible"],
        ["Strict range check rejected -2^-24 probabilities", "Pi Tiny on two images", "Epsilon clip within 2^-23, both boards, approved by the owner", "Valid detections on the affected images"],
        ["Hung SSH job aborted a load trial", "210 s limit on trial b1 at 8/s", "Hard SSH timeouts in the driver; trial repeated and both attempts kept", "Sweep completed with 21 of 21 trials"],
        ["Weaknesses in Week 2 retry and channel design; pre-admission pixel check", "Independent review of the plan", "Fixed in the plan before any code was written", "Week 2 starts from a reviewed design"],
    ], [4.2, 3.6, 4.6, 4.0], "Review-driven and failure-driven fixes. [[MEASURED]] where a number appears; the review items are process records and not measurements.")
    d.add_heading("8.2 A multi-agent workflow built around usage limits", 2)
    para(d, "I used five distinct agent roles: an Orchestrator, a Planner, a Reviewer, an Implementer and a QA agent. The Planner and Reviewer ran on the stronger model and the others on the cheaper one. The rules came from usage limits as much as from quality. Contexts stay small, each delegate gets one bounded task and returns a summary with file paths, an agent is reused across related steps so the provider's cache stays warm, and a fresh agent starts when the task changes or its context nears half the window. Handoffs pass the producing agent's own output to the next role unchanged, with only a short addendum for new owner decisions. Authorship, review and QA are kept separate, and long outputs are saved under `runs/` instead of being pasted into context. The cost is a lot of coordination text. The benefit is that review is genuinely independent, because the Reviewer is never the author.", align="j")
    para(d, "Git was kept simple on purpose: small changes go straight to the main branch, and a branch is used only for a larger work stream, merged with an explicit non-fast-forward merge and then deleted. Commits are small Conventional Commits.", align="j")
    d.add_heading("8.3 Lessons", 2)
    item(d, "1.", "**Independent review caught real issues.** The Reviewer found the weakness in the half-span clock model, problems in the Week 2 retry and channel behaviour, and a flaw in the pre-admission pixel check. Each was fixed before use. I would not have seen the clock one myself, because I had just picked the model.")
    item(d, "2.", "**Fix the method before the data.** The clock episode shows that a number from a method chosen after the result is not evidence. Disclosing and reversing the choice cost a day and made the final 2 ms trustworthy.")
    item(d, "3.", "**Failures are data.** The 1.31.1 CUDA failure, four aborted warm-profile launches, a setup check that rejected a harmless display form of the bound address, and several management-link drops are all kept, because they explain why the final runs look the way they do.")
    item(d, "4.", "**The accelerator, not the network, changes the answer.** CPU-only borrowing gave no advantage, and the CUDA helper changed the picture. The host path then dominates, which is why I do not over-read the remote latency until the load pilot separates the parts.")
    item(d, "5.", "**Admission matters more than routing.** In the simulator, protection of the helper came from bounded, informed admission and not from picking the fastest route. This is a hypothesis for Weeks 3 and 4, not a result.")

    # ---------- 10 ----------
    d.add_heading("9. Limitations and Defensible Responses", 1)
    para(d, "Attribution key: [M] a limit of the measurements, [S] a limit of the simulation, [I] my interpretation. Each limit is followed by what I would do about it, which is a proposal and not a result.", align="j")
    for t in [
        "**[M] Two boards, one model family.** Week 1 numbers describe one Pi 5 and one Orin Nano at 25 W. They say nothing about other hardware, models or power modes, and MAXN_SUPER was not tried. I would repeat the CUDA profile at MAXN_SUPER as a separately approved, labelled run.",
        "**[M] Draft settings and a helper that ran alone.** The load pilot found where the helper stops accepting work, but without a foreground stream. It says nothing about interference, and the paired trials are still to run. I would not quote a capacity figure as the capacity under sharing.",
        "**[M] Mixed software versions.** The CPU baselines used ONNX Runtime 1.22.0 and the CUDA runs 1.32.0, so part of the CPU-to-CUDA gap could be a version effect. A factor of about four is large enough that I doubt it explains the result, but a CPU profile on 1.32.0 would settle it.",
        "**[M] Cross-provider agreement tested on two images.** The 1e-3 tolerance has comfortable margin on the pinned smoke images, but the full COCO subset has not been compared. I would run the 64-image subset through both providers before freezing the tolerance.",
        "**[M] Clock claims are relative.** The 2 ms bound supports relative alignment between two chrony-linked boards, not absolute time, and was qualified on an unshaped link. The pilot's 1 to 3 ms bounds agree with it, but a shaped-link run needs its own qualification.",
        "**[M] A profile with the link idle.** The Jetson CUDA profile measures helper compute and not the borrowed-request path. The pilot's latency trend (Section 5.6) suggests that warm-profile numbers understate the variation under load.",
        "**[M] Single-site, single-session evidence.** All runs happened over two calendar days under one network layout, with several management dropouts whose effects I checked. A repeat on another day would be stronger.",
        "**[S] The simulation is only as good as its assumptions.** Three inputs are measured and most parameters are assumed. The shared-FIFO contention model probably exaggerates foreground harm for aggressive policies, B3 is untuned, Nano fallback counts as fully useful with no accuracy penalty, and three seeds give no confidence intervals. I would replace the contention assumption with a measured cross-process GPU contention curve before drawing any quantitative conclusion.",
        "**[I] Workstation checks are not board evidence.** I label them separately, and nothing tagged MEASURED comes from a workstation.",
    ]:
        para(d, t, align="j", after=4)

    # ---------- 10 ----------
    d.add_heading("10. What Remains: Design Intent and Roadmap (PLANNED)", 1)
    callout(d, "PLANNED, not implemented", ["Nothing in this section has been built, run or measured, and none of it should be read as evidence."], fill="EDEDED", edge="7F7F7F")
    para(d, "The remaining work has three steps, each with exit evidence in the reviewed specification [S1]. Week 2 builds runtime correctness: deadline, bounded admission, expiry, one budget-gated retry, duplicate handling, fallback and telemetry, starting with a spike on gRPC reset behaviour and then eight tasks landing one at a time on the CUDA helper. Week 3 implements B0 to B5, sweeps and freezes B3 on calibration data, and gets owner approval for the settings used in held-out comparisons. Week 4 runs controlled and failure comparisons with paired helper-only controls, recomputes timely useful inference and foreground deltas from retained traces, and delivers the final numbers, the presentation and a live or recorded demo. Several settings are still open for owner approval at the first task, among them the test profile, the safety margin, the number of repeats and the late-reply test delay.", align="j")
    para(d, "**Future work.** Beyond the plan, in order of how much I expect each to change the conclusions: repeat the comparison over Wi-Fi under matched conditions, test TensorRT on the Jetson, evaluate a more careful helper reservation than B3, add stricter all-class COCO scoring, and measure cross-process GPU contention to replace the simulator's shared-FIFO assumption. If a simple policy such as B0 or B2 turns out to be as good as the tuned ones under controlled conditions, that is the result I will report.", align="j")

    # ---------- 11 ----------
    d.add_heading("11. Discussion and Conclusion", 1)
    para(d, "The most useful thing the measurements did was remove an assumption. Before profiling, it was natural to expect that a second board would help simply by adding compute. It does not: the Jetson CPU ties the Pi, and only the accelerator changes the answer, by about a factor of four. After that, the load pilot shows a helper that behaves well when it is overloaded, refusing quickly instead of building a queue, which is exactly the behaviour the admission rule depends on. The clock episode is a smaller lesson with the same shape. A bound is only evidence if the method was fixed before the data, so I reported the half-span choice and its reversal.", align="j")
    para(d, "The simulation suggests that protecting the helper with informed admission costs little timeliness in rush-hour conditions, and that a two-board testbed will need deliberate loading to show it. I hold that as a hypothesis, since it rests on assumed contention. What I do not have is any policy result from the boards. The next evaluation should therefore be concrete: with the helper carrying its own foreground task at 8 requests/s of borrowed load, how much does its deadline-miss rate change, and does a simple admission rule keep that change small? I would answer that before claiming that any scheduling policy helps.", align="j")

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
    d.add_heading("Appendix A. Reproducibility", 1)
    para(d, "Commands are shown as run from the implementation repository root (`fleetmesh/`) in PowerShell 5.1 unless noted. Board passwords are read only from the environment variable `FM_SUDO_PW` and are never stored. Raw run directories are local evidence and are not committed to the public repository.", align="j")
    table(d, ["Item", "Run ID", "Command or note"], [
        ["Warm CPU profiling", ids["cpu"], "`powershell -File runs/week1-cpu-warm-driver/run-b1.ps1`; seed 20261127, 64 images, 10 warm-ups, 10 repetitions"],
        ["Jetson CUDA profile", ids["cuda"] + " (profile-20261126T213339Z)", "`driver/run-profile.ps1` in the run; ORT 1.32.0 wheel sha256 44c13542...530f2"],
        ["Clock qualification", ids["clock"], "`python src/clock_qualification.py collect` then `bound`, drift-based model; 12 minute window, 5 s cadence"],
        ["Cross-provider smoke", ids["xprov"], "`smoke-board.sh`; see `max-diff.txt`"],
        ["Remote load pilot", ids["load"], "`pilot.ps1 -Mode ramp`, then `-ResumeDir runs/" + ids["load"] + " -Mode sweep -Arms normal,constrained`"],
        ["Direct link", ids["direct"], "`RUNBOOK.md`; ICMP result in week1-clock-20261126T201632Z"],
        ["Simulation", "S-* (seeds 1, 2, 3)", "`python -m fleetmesh_sim run all --seeds 1,2,3` in `sim/`; `python -m unittest discover -s tests`"],
        ["This report", "report/data.json", "`python build.py --refresh` then `python build.py` using the venv with matplotlib, python-docx and pywin32"],
    ], [3.4, 5.6, 7.4], "Reproducibility index. Run IDs match directories under `fleetmesh/runs/`; simulation commands run from the simulator folder.")
    para(d, f"Runtime revision on the boards: `c0c22b3` (installed archive sha256 7614bbfd...). Dataset manifest sha256 for the 64-image calibration subset is recorded in R-CPU, as are the Tiny and Nano manifest digests. The Pi and Jetson run on a seeded replay, so a rerun uses the same images and release schedules.", align="j")
    d.add_heading("Appendix B. Simulation results for all scenarios", 1)
    rows = []
    for sc in ["city-rush-hour", "helper-failure-t60", "link-degradation", "lab-pair"]:
        for p, v in S[sc]["comparison"].items():
            rows.append([sc if p == "B0" else "", p, pc(v["timely_useful_rate_mean"]), f'{v["fg_miss_change_pp_mean"]:.1f}', f'{v["helper_utilization_mean"] * 100:.0f}%'])
    table(d, ["Scenario", "Policy", "Timely useful (%)", "Foreground change (pp)", "Helper util."], rows, [4.0, 1.6, 3.4, 4.0, 2.6],
          "All scenarios, mean over seeds 1 to 3. [[SIMULATED]] S-city-rush-hour, S-helper-failure-t60, S-link-degradation, S-lab-pair. Not measurements.", align=["l", "l", "r", "r", "r"])

    q = para(d, "*Report scope: the measured numbers come from my own runs on two physical boards and are saved under the run IDs above. The simulation numbers are not measurements. The Week 2 to 4 runtime and the policy comparison on the boards have not been built or run, and the demo is a prototype.*", size=9.5)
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
