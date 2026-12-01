"""Build report/FleetMesh-Report.docx and .pdf.

    python build.py              # figures + docx + pdf (Word COM) from data.json and data-heldout.json
    python build.py --refresh    # first re-read run directories, reproduction output and simulator output
    python build.py --no-pdf     # skip the Word/PDF step

Use the venv at ..\\..\\FleetMesh-Presentation\\.venv (matplotlib, python-docx, pywin32).
data.json comes from refresh_data.py (characterisation, runtime, simulation); data-heldout.json comes from
refresh_heldout.py (held-out comparison and fault runs). Tables and figures read those files; the narrative quotes the same numbers.
"""
import json, sys
from pathlib import Path
from docx_helpers import *  # noqa
import docx_helpers as H

HERE = Path(__file__).resolve().parent
FIG = HERE / "figures"
OUT_DOCX, OUT_PDF = HERE / "FleetMesh-Report.docx", HERE / "FleetMesh-Report.pdf"
ARMS = ["B0", "B1", "B2", "B3-A100", "B3-A200", "B3-A400", "B4", "B4-onnx", "B5"]
ARMNAME = {"B3-A100": "B3, 100 ms", "B3-A200": "B3, 200 ms", "B3-A400": "B3, 400 ms", "B4-onnx": "B4-onnx"}


def f1(x):
    return f"{x:.1f}"


def f2(x):
    return f"{x:.2f}"


def rng(m, fmt=f1):
    z = lambda v: fmt(v).replace("-0.00", "0.00").replace("-0.0", "0.0") if fmt(v) in ("-0.0", "-0.00") else fmt(v)
    return f"{z(m['mean'])} ({z(m['min'])} to {z(m['max'])})"


def build_doc(D, HD):
    d = new_document()
    P = lambda t, **k: para(d, t, align="j", **k)
    ids = D["ids"]
    header_footer(d, "FLEETMESH  /  WHEN IS A NEIGHBOUR'S GPU WORTH BORROWING?", "ML SYSTEMS  -  RESEARCH REPORT    |")
    S = D["sim"]
    crh = S["city-rush-hour"]["comparison"]
    A = HD["arms"]
    pc = lambda x: f"{x * 100:.1f}"

    # ================= cover block =================
    d.add_paragraph("FleetMesh: When Is a Neighbour's GPU Worth Borrowing?", style="Title")
    para(d, "*A deadline-aware offloading runtime, and what measuring it on a Raspberry Pi 5 and a Jetson Orin Nano taught me about lending and borrowing inference*", after=6, size=11)
    for k, v in [("ML Systems research report | December 2026", ""), ("Author", "Sarthak Rathi"), ("Institution", "Ashoka University"),
                 ("Nature of the work", "An original systems implementation and experimental study. Every measurement comes from two physical boards and is traceable to retained runs.")]:
        q = d.add_paragraph(); q.paragraph_format.space_after = Pt(1)
        if not v:
            H._run(q, k, bold=True, color=H.BLUE, font=H.HEAD, size=10)
        else:
            H._run(q, k + ": ", bold=True, color=H.BLUE, font=H.HEAD, size=10); H._run(q, v, size=10, font=H.HEAD)

    # ================= abstract =================
    d.add_heading("Abstract", 1)
    P("A small device often sits next to a stronger one that is only partly busy. Borrowing the stronger device's GPU should help, but a borrowed request adds transfer and queueing delay, may be refused or lost, and competes with the lender's own deadline-bound work. FleetMesh is my attempt to measure when that trade is worth making. I built a deadline-aware runtime in which a Raspberry Pi 5 requester decides where each request runs and a Jetson Orin Nano helper decides what it will admit, and I evaluated it on the two boards with YOLOX object detection, a strict request contract and a pre-declared, paired experimental design.")
    P(f"Five results carry the study. **The accelerator is the whole case for borrowing:** the Jetson CUDA path serves a detection in 24.8 ms against 103.7 ms on the Pi, 4.1 times faster than the Jetson's own CPU, and the helper serves every request up to about 16 per second. **The lender pays in margin, not in missed deadlines:** across all 108 arms its foreground never missed a job, but simple policies raised its p99 latency by 6 to 14 ms and cut its smallest slack from 47 ms to 32 to 38 ms. **Protection needs the lender's own schedule:** a foreground-informed admission guard (B4) added 0.35 ms to the foreground p99 in the jittered regime where the other policies added 6 to 14 ms, and its behaviour depends on how borrowed bursts line up with the foreground schedule. **Offloading is a capacity question before it is a speed question:** at a 250 ms deadline the Pi finishes locally in time, so no policy beat local-only execution (93.75 percent timely useful). **Failure behaviour is set by the fallback:** racing a local Nano against the remote call kept the requester at 93 percent under unavailability, blackholes and expiry, where sequential fallback fell to 47 percent and a borrower with no fallback lost every request.")
    P("The runtime passed 31 of 31 acceptance scenarios on the boards under fault injection, its tests were themselves checked by mutation testing, and every reported number is recomputed from retained traces by a reproduction tool. The study also exposed three measurement effects that shape how the numbers should be read: a helper start-up transient, a deadline-boundary race, and phase alignment between borrowed bursts and the lender's schedule.")
    P("**Keywords:** edge inference; deadline-aware offloading; admission control; fallback design; tail latency; ONNX Runtime; Jetson Orin Nano; fault injection; reproducibility.", after=4)

    # ================= 1 introduction =================
    d.add_heading("1. Introduction", 1)
    P("A delivery robot runs a perception model that benefits from acceleration, alongside a localisation and planning loop that is lighter but has to finish on time, every time. Next to it, another robot has a GPU that is idle between frames. Sharing inference over the local network sounds like an easy win: the first robot gets a faster answer and the second puts spare capacity to use.")
    P("It is not automatically a win, and the reasons are what make the problem interesting. A remote request pays for serialisation, the network, a queue and the return trip, and an answer that arrives after its deadline is worth nothing. A fast accelerator does not help if most of the request path is spent elsewhere. The lender's low utilisation is not capacity it can safely give away, because its own demand can change after it accepts a request. And when something fails, the borrower still owes its caller an answer. Offloading is therefore a three-way trade between the requester's timeliness, the lender's own deadlines and the way the system behaves when parts of it fail.")
    P("I set out to study that trade on a system small enough to check completely: one Raspberry Pi 5 as the requester, one Jetson Orin Nano as the helper, a pretrained YOLOX detector on both, and a deterministic replay of COCO images. Two rules stayed fixed throughout. Every request has a hard deadline, and the lender decides what it admits, so a requester can propose placement but never impose it. The study is organised around four questions.")
    item(d, "RQ1", "What does a borrowed accelerator buy, and where does the cost move as load and link quality change? (Sections 5 and 7.2)")
    item(d, "RQ2", "What does lending cost the lender's own deadline-bound work, and can the lender protect itself without knowing anything about the requester? (Sections 5.4, 7.4 to 7.6)")
    item(d, "RQ3", "Which placement and admission policies make borrowing worth it for the requester? (Section 7)")
    item(d, "RQ4", "How should a borrower fail? What do different fallback strategies buy, and does the runtime keep its guarantees under faults? (Sections 6 and 8)")
    P("The work has five contributions.", after=3)
    item(d, "1.", "**A runtime with an executable contract.** A unary gRPC service with request identity, helper-side admission, deduplication, a single retry rule, and a requester that commits exactly one outcome per request strictly before its cutoff. A trace checker verifies the contract on every recorded run (Sections 3 and 6).")
    item(d, "2.", "**A characterisation of the board pair.** CPU against CUDA service time, the load knee, a constrained link, and paired trials of what borrowing does to a periodic foreground task (Section 5).")
    item(d, "3.", "**A pre-declared, paired policy study.** Six placement policies and their variants compared over 108 arms, two foreground regimes and three blocks of held-out images, plus 22 policy-level fault arms (Sections 7 and 8).")
    item(d, "4.", "**Mechanistic findings the numbers alone would not show.** The cost of lending is margin proportional to the borrowed share; foreground-aware admission protects the lender and depends on schedule phase; the fallback design decides failure outcomes; and start-up and deadline-boundary effects can masquerade as policy effects (Sections 7 and 8).")
    item(d, "5.", "**A reproducible evidence pipeline.** Every number is recomputed from retained traces, and a fleet simulator built beforehand was used to generate hypotheses that the boards then confirmed in part and corrected in part (Sections 6 and 9).")
    P("**How to read the evidence.** Numbers marked MEASURED come from the physical boards and are saved under run directories cited by short labels (R-CPU, R-LOAD, R-HELD and so on, listed in Appendix A; the directory names carry a series prefix that is not a schedule). SIMULATED numbers come from the fleet simulator, and PROTOTYPE marks the live demonstration. Where a comparison is paired, I report within-block differences, and I call two arms separated only when all three blocks agree in sign; with three blocks that rule is a screen for leads, not a significance test.")

    # ================= 2 related work =================
    d.add_heading("2. Where FleetMesh Fits", 1)
    P("**Offloading and partitioning.** MAUI decides at run time which parts of a mobile application to run remotely, using measured connection conditions to save energy and time [2]. Neurosurgeon splits a neural network between a mobile device and a datacentre at a layer boundary and shows that the best split depends on the network and the model [3]. What I take from both is the habit of measuring each device's cost before choosing a placement. FleetMesh keeps the model whole and asks a different question: not where to cut the network, but whether to send the request at all, and what that does to the machine that receives it.")
    P("**Cooperative perception.** The closest recent work I read is Dong et al. on vehicular cooperative perception, which allocates sensing, communication and computation with a learned policy and evaluates in simulation [1]. FleetMesh differs in scale and in what it treats as a first-class constraint: the lender's own deadline-bound workload is something to protect, and the policies are simple and inspectable so that their behaviour can be explained from traces.")
    P("**Tail latency and redundancy.** Dean and Barroso describe why tails dominate at scale and how hedged requests trade extra load for lower tail latency [4]. The parallel fallback I measure in Section 8, where a local Nano races the remote call, is a small instance of that trade, and the measurement puts a number on its price: discarded helper work.")
    P("**Components and lessons.** The detector is YOLOX [5] run through ONNX Runtime [6] on COCO validation images [7], with gRPC and Protocol Buffers for the wire [8] and chrony for clock alignment [9]. A lesson from my midsem study of PagedAttention [10] carries over directly: the fastest isolated component need not give the best system, so each choice has to be judged on the whole request path.")

    # ================= 3 system design =================
    d.add_heading("3. System Design", 1)
    P("The design follows from one principle: **a report is not a promise.** The requester cannot assume the helper's spare capacity will still be there when the request arrives, so placement (the requester's choice) and admission (the helper's choice) are separate decisions, and the contract makes every outcome explicit and checkable.")
    figure(d, FIG / "fig-architecture.png", 13.8, "System architecture. The Pi replays observations and chooses a route. The Jetson runs an independent periodic foreground stream and decides whether it can admit each borrowed request.")
    d.add_heading("3.1 Roles and the wire contract", 2)
    P("The requester (Raspberry Pi 5, 8 GB) replays recorded COCO images at scheduled release times, estimates the cost of each route and commits at most one valid result per observation. The helper (Jetson Orin Nano, 8 GB) serves an allowlisted model over a unary gRPC call, runs its own periodic YOLOX-Tiny foreground stream in a separate process, and owns admission. Every attempt carries an identity (run, request and attempt numbers, the SHA-256 of the original JPEG and of the model manifest). The helper checks the image digest on every submission, including retries, rejects conflicting identities, and bounds message sizes, image dimensions and detection counts. Refusals, timeouts and expiries use structured status codes with reason details, so the traces can tell them apart.")
    d.add_heading("3.2 Deadlines and the commit point", 2)
    P("For an observation released at time R on the Pi's monotonic clock, the application deadline and the freshness cutoff are both derived from R, and everything is judged against the effective cutoff C, the earlier of the two. The Pi commits a result only if final validation completes strictly before C, inside one atomic commit with a final clock read; a correct result at or after C is late and worth nothing. Each observation ends in exactly one terminal outcome. Elapsed time is always measured on one host's monotonic clock: the Jetson never subtracts a Pi timestamp, but receives the remaining validity and the RPC time remaining and samples its own clock on entry.")
    d.add_heading("3.3 Fallback, retry and admission", 2)
    figure(d, FIG / "fig-h-budget.png", 15.5, "Time budget of one observation under sequential fallback, with the settings of the held-out comparison. The remote caller may wait only until C minus a reserve that keeps a local result feasible. IMPLEMENTED.")
    P("Where a policy allows sequential fallback, the requester reserves the profiled time for one local attempt plus a small hand-off estimate (25 ms) and caps the remote wait at C minus that reserve. With a 250 ms cutoff and a 121 ms local estimate this leaves the remote call 102.8 ms, which matters later: it puts the remote timeout close to the tail of the helper's service time. After a remote failure the requester checks whether a local attempt still fits. One remote retry is allowed, only after a gRPC UNAVAILABLE and only if the estimate still fits; it reuses the request identity, increments the attempt number and shrinks the RPC deadline, but never moves C. Timeouts, refusals and malformed calls never trigger a retry, because a transport failure does not prove that inference stopped.")
    P("The retry rule was settled by experiment. On loopback, every gRPC failure surfaced as UNAVAILABLE, and a retry on the same channel reached the helper reliably only if it waited for the connection to be ready: 2 of 20 times without waiting, 20 of 20 with it. I re-checked the behaviour on the Linux boards, where both a refused connect and a reset after admission produced UNAVAILABLE and the second attempt reached the helper.")
    P("On the helper, both nodes use bounded FIFO queues with explicit worker counts. The helper reserves a queue slot, any policy allowance and a deduplication entry atomically before enqueueing. Work that expires in the queue leaves without running the model, and non-preemptible GPU work is charged until it physically completes. A matching retry attaches to active work before its expiry or replays a retained result, and after expiry nothing is replayed or redispatched; a small tombstone keeps the same key from dispatching twice. This is exactly-once-style behaviour: one committed outcome per observation and at most one borrowed dispatch per key, while wasted work remains possible and is recorded.")
    d.add_heading("3.4 The policies and the metrics", 2)
    table(d, ["Policy", "Placement rule", "Helper-side admission", "After a remote failure"], [
        ["B0", "Always local", "No borrowed work", "None"],
        ["B1", "Always remote, one budget-gated retry", "Common checks", "None (no fallback)"],
        ["B2", "Estimated fastest eligible route", "Common checks", "Local Tiny if it still fits"],
        ["B3", "Fastest route that passes its screen", "Fixed allowance of borrowed service time per 1000 ms (100, 200 or 400 ms)", "Local Tiny if it still fits"],
        ["B4", "Same rule as B3", "Foreground-informed: backlog, slack and next release of the helper's own stream", "Local Tiny if it still fits"],
        ["B5", "Remote first, local if remote is ineligible", "Common checks", "Local Tiny if it still fits"],
    ], [1.3, 4.6, 6.2, 4.3], "The six placement policies. B4-onnx is a labelled sensitivity variant of B4 with a different foreground-cost estimate. Two further fallback variants are studied under faults: sequential Nano fallback (try remote, then the local Nano) and parallel Nano (start the local Nano and the remote call together, first valid result wins).")
    P("Two outcomes matter. **Timely useful rate** is the fraction of all offered observations for which the Pi committed one valid result before C that also passes the person-detection criterion. Refusals, expiries and wrong detections stay in the denominator, so a policy cannot look good by dropping work. **Foreground interference** is the change in the Jetson foreground's deadline-miss rate, in percentage points, against a matched helper-only run; because misses can stay at zero, I also report the foreground's p99 latency and its smallest slack, the margin between completion and deadline.")
    d.add_heading("3.5 Key design decisions", 2)
    table(d, ["Decision", "Alternative", "Why"], [
        ["Placement and admission are separate", "Trust the helper's reported spare capacity", "A report is not a promise; the lender's own demand can change after it accepts"],
        ["Fast explicit refusal when full, bounded FIFO", "A deep queue", "A queue turns overload into missed deadlines; a refusal leaves time to run locally"],
        ["Cutoff C is the earlier of deadline and freshness; atomic commit strictly before C", "Commit any correct result", "A late result is worth nothing"],
        ["Monotonic clocks per host; no cross-host timestamp subtraction", "Wall-clock deadlines", "Wall-clock agreement is needed only to start paired runs together"],
        ["One retry, only after UNAVAILABLE, same identity", "Retry on timeout or refusal", "Failures do not prove inference stopped; duplicates are suppressed by identity"],
        ["Fallback reserve includes a hand-off estimate", "Remote wait up to the full cutoff", "A full-timeout wait left no time for the local run"],
        ["Pinned onnxruntime-gpu 1.32.0 without TensorRT", "1.31.1; TensorRT", "1.31.1 has no kernel image for this GPU; TensorRT adds 2.4 GB for a gain capped by the host path"],
        ["Unary gRPC with bounded, allowlisted messages", "Streaming", "The simplest contract to check completely on two boards"],
    ], [5.8, 4.0, 6.6], "Design decisions and the reasons for them. The reasons come from the design record and from measurements made along the way.")

    # ================= 4 testbed and method =================
    d.add_heading("4. Testbed and Method", 1)
    d.add_heading("4.1 The testbed", 2)
    P("The requester is a Raspberry Pi 5 (8 GB, 64-bit Raspberry Pi OS Lite). The helper is a Jetson Orin Nano 8 GB developer kit running JetPack 7.2.2 from NVMe in the 25 W power mode. The data link is a direct Pi-to-Jetson Ethernet cable with static addresses and no gateway, while a separate Wi-Fi path carries only management traffic. The Pi is a CPU-only requester and the Orin Nano is the smallest board with a real GPU, so the CPU-versus-accelerator question sits inside the testbed.")
    P("Inputs are original JPEG bytes from deterministic COCO 2017 validation subsets. Both boards use the same pinned YOLOX-Tiny ONNX file, preprocessing and label map; the downloaded weights matched the official release digests byte for byte. Service time is measured per image on each board's monotonic clock and split into decode, preprocessing, ONNX and postprocessing. Warm profiling uses 10 warm-ups and 64 images at 10 repetitions (640 samples per configuration), with p50, p95 and p99 reported.")
    d.add_heading("4.2 Experimental discipline", 2)
    P("Four habits shaped every experiment. **Pair and balance.** Load sweeps use balanced, shuffled blocks; interference is measured with paired arms that share a foreground schedule, a helper-only control against the borrowing run, with alternating order. **Fix the method before the data.** For the held-out comparison I fixed every setting, the split, the scoring rule, the arm order and the analysis before the held-out images were first used, and I recorded predictions for the foreground-aware guard's behaviour in advance. **Keep every attempt.** Failed and repeated attempts are retained with their raw data, and every repeat or exclusion is diagnosed from the traces. **Recompute everything.** Each reported number is recomputed from retained traces, never copied from a log summary.")
    d.add_heading("4.3 Clocks: why the method came before the number", 2)
    P("Paired runs need the two boards' wall clocks aligned well enough to start together and to check coverage, although no deadline uses wall time. An external NTP source could not qualify (the best observed root delay was about 164 ms against a 5 ms budget), so the Jetson became the Pi's only reference over the direct link. The harder question was how the sampling error of the diagnostic should enter the bound.")
    table(d, ["Error model", "Reported bound (ms)", "Verdict"], [
        ["Fixed 10 ppm drift (comparison only)", "1", "Reported beside the result"],
        ["Drift-based: rate times (worst source age plus sample span)", "2", "Adopted; frozen in code before the qualifying window"],
        ["Half-span of the collector call", "4", "Rejected: chosen after seeing a first result"],
        ["Full span of the collector call", "7 to 16", "Rejected: measures the tool, not the clocks"],
    ], [8.0, 3.2, 5.2], "The clock bound under each sampling-error model. MEASURED, R-CLK and R-CLK0. Only the drift-based model qualifies, and the bound changed from 4 ms to 2 ms because the method changed, not the clocks.")
    P("Under the drift-based model a 12-minute window gave a 2 ms bound (145 samples per board; a worst source age of 47.7 s at a combined drift of 37.6 ppm). Every later trial, shaped link and paired arm qualified again at 1 to 3 ms, against a smallest cross-host timing margin of 2.18 s. The held-out arms all met a 5 ms rule. The bound supports relative alignment only, which is all the experiments need.")

    # ================= 5 characterisation =================
    d.add_heading("5. What Borrowing Costs and Buys: Characterising the Pair", 1)
    P("Before comparing policies I measured the two boards and the link between them, because a policy can only be judged against what the hardware makes possible. All results in this section are MEASURED at one runtime revision, at 25 W, with the clock qualified for every trial.")
    d.add_heading("5.1 CPU versus CUDA: only the accelerator makes borrowing pay", 2)
    table(d, ["Board and model", "Provider", "Threads", "p50", "p95", "p99", "ONNX p50"], [
        ["Pi Tiny", "CPU (ORT 1.22.0)", "1", "273.7", "275.8", "278.3", "265.8"],
        ["Pi Tiny", "CPU (ORT 1.22.0)", "4", "103.7", "107.0", "120.6", "95.1"],
        ["Pi Nano", "CPU (ORT 1.22.0)", "4", "50.9", "53.1", "54.7", "42.4"],
        ["Jetson Tiny", "CPU (ORT 1.22.0)", "1", "419.6", "423.3", "427.1", "407.6"],
        ["Jetson Tiny", "CPU (ORT 1.22.0)", "6", "100.7", "107.6", "129.0", "87.9"],
        ["Jetson Tiny", "CUDA (ORT 1.32.0)", "1", "24.8", "27.5", "30.4", "12.6"],
        ["Jetson Tiny", "CUDA (ORT 1.32.0)", "6", "25.0", "27.7", "30.9", "13.0"],
    ], [3.2, 3.8, 1.8, 1.8, 1.8, 1.8, 2.2], "Warm service time per image in milliseconds. MEASURED, R-CPU and R-CUDA, 640 samples per row.", align=["l", "l", "r", "r", "r", "r", "r"])
    figure(d, FIG / "fig-profiles.png", 13.0, "Warm service p50 with p95 whiskers. MEASURED, R-CPU and R-CUDA. The CPU rows used ONNX Runtime 1.22.0 and the CUDA rows 1.32.0.")
    P("On CPU the two boards tie: the Jetson's six cores need 100.7 ms against 103.7 ms for the Pi's four, so CPU-only borrowing gives no advantage on this hardware. The accelerator changes that. With onnxruntime-gpu 1.32.0 the whole graph runs on CUDA (2178 profiled node events per probe, none on CPU, so there is no silent fallback), and the warm service time is 24.8 ms: **4.1 times faster than the Jetson's six CPU threads** and 4.2 times faster than the Pi's best Tiny result. Once the model is that fast, decode, preprocessing and postprocessing make up about half the service time, so by Amdahl's law the host path, not the model, sets what is left to gain. That is also why I left TensorRT out: its runtime adds 2.4 GB, and its gain is capped by the host half of the request.")
    P("Three practical findings came with the profile. First, onnxruntime-gpu 1.31.1 lists the CUDA provider but fails on its first Slice node, because its wheel carries no kernel image for this GPU; 1.32.0 works, so I pinned it by wheel hash. Second, the first inference in a process takes about 0.7 s for CUDA and cuDNN initialisation, so a helper has to warm up before it reports ready, a point that returns in Section 7.3. Third, CUDA output is not bit-identical to CPU output because TF32 is on by default; on the pinned smoke images Pi CPU and Jetson CUDA agreed one to one with a maximum confidence difference of 3.4e-4 and coordinate difference of 1.2e-4, well inside the 1e-3 tolerance I set for cross-provider comparisons. The CPU and CUDA profiles used different ONNX Runtime versions, so part of the gap could be a version effect, but the ONNX stage alone is about seven times faster, which makes that unlikely to explain it.")
    d.add_heading("5.2 Load: where the helper's knee is and how it fails", 2)
    figure(d, FIG / "fig-load.png", 13.0, "Successful responses per second against offered rate (ramp, 12 rates from 1 to 62.5 per second). MEASURED, R-LOAD. Hollow squares are the completed sweep trials.")
    P("I offered Pi-origin requests to the CUDA helper (one worker, no foreground stream) in a 12-step ramp and a 21-trial sweep in three shuffled blocks. Up to about 16 requests per second every request was served: the 16.1/s cell reached 99.9 percent, the 20/s cell 97.3 percent, 23.8/s 85.8 percent and 32.3/s 50.3 percent, so the knee lies between 16 and 20 per second. Every failure was a fast, explicit helper-side RESOURCE_EXHAUSTED refusal; there were no timeouts, no expiries and no client-side overflow. That is the intended shape. A fast refusal is backpressure that leaves the requester time to run locally, whereas a queue would turn overload into missed deadlines.")
    P("Latency has a surprising shape. Across the served range the successful-response p50 falls from 52 ms at 4 per second to 39 ms at 20 per second, and the helper's worker time falls from 47 to 31 ms. The GPU clock was seen moving between 306 MHz when idle and 918 MHz under load, which is consistent with the trend, although I did not isolate the cause. The consequence is a rule for estimators: a helper has no single service time, and a busy-state figure will mislead for sparse requests. End to end, an idle helper answers in about 52 ms against 103.7 ms for the Pi alone, so borrowing roughly halves the time to an answer when the path is clear.")
    d.add_heading("5.3 A constrained link: the bottleneck moves to the network", 2)
    figure(d, FIG / "fig-constrained.png", 13.0, "Completed responses per second and response-time p50, direct link against 10 Mbit/s with +20 ms. MEASURED, R-CONS and R-LOAD.")
    P("To see where the bottleneck goes when the link is poor, I shaped the Pi's egress to 10 Mbit/s with 20 ms of added delay and replayed the same schedules at 4, 8, 12.8 and 16 per second. Completions saturated near 3.9 per second from an offered 8 per second, which the direct link completes in full, and p50 grew from about 52 ms to 510 ms. The helper's trace showed only OK attempts and an unchanged worker time of about 47 ms: requests were not reaching the helper faster than it could serve them. The bottleneck had moved from the helper to the network, and the failures were no longer helper admission. A mean request is 154 KB, so a 10 Mbit/s uplink carries at most about 8 requests per second by arithmetic, and the measured ceiling is about half that; I quote 3.9 per second as the ceiling of this one shaped configuration. The lesson for placement is that a route-cost estimate has to include the network, not only the helper's compute speed.")
    d.add_heading("5.4 What does lending cost the lender?", 2)
    P("The Jetson runs its own periodic YOLOX-Tiny foreground stream in a separate process and ONNX session: a 100 ms period and deadline, an in-flight cap of two and 300 scheduled jobs per arm, in a steady and a seeded variable regime. For each regime the same foreground schedule runs helper-only and shared, with the same borrowed schedule, and three balanced repeats. A miss is a completion at or after the deadline, an in-flight overflow or an execution failure, counted over all scheduled jobs. I borrowed at 8 per second, inside the fully served range, and at 16 per second at the knee, and then halved the foreground period to 50 ms so that the foreground alone used about half the GPU.")
    figure(d, FIG / "fig-paired.png", 15.5, "Foreground p95 response, helper-only against shared, and the share of borrowed executions that overlapped a foreground execution. MEASURED, R-PAIR and R-PAIRH.")
    P("At the 100 ms foreground the result is clean: **0 misses in 300 jobs in every arm** at both borrowed rates and both regimes, so the shared-minus-helper-only change is 0.0 percentage points, and all 7200 foreground offers returned OK. The contention was real. Between 36 and 44 percent of borrowed GPU executions overlapped a foreground execution, and the GPU absorbed the overlap inside the deadline. Borrowing showed up only in the tail: foreground p95 rose from about 51 ms to 57 to 60 ms at 8 per second, and to 52 to 53 ms at 16 per second. With the foreground at a 50 ms period, 61 to 68 percent of borrowed executions overlapped foreground ones and the steady regime still showed no misses. The variable regime showed 23 misses helper-only against 24 shared out of 900, all in-flight-cap overflows at about 2.6 percent in both arms: a jittered arrival burst finds both slots busy at a 50 ms mean period, so these misses come from the foreground's own schedule rather than from borrowing.")
    P("The pattern that organises the rest of the study is already visible here. **Lending costs the lender its margin first.** The tail moves long before any deadline is missed, and the GPU's ability to absorb concurrent work is what keeps the cost invisible to a miss counter. That is why I report p99 and slack alongside misses in the policy comparison.")

    # ================= 6 runtime correctness =================
    d.add_heading("6. A Runtime Whose Failure Behaviour Holds on the Boards", 1)
    P("A policy study is only as good as the runtime beneath it, and a runtime that has not been tested under failure only looks correct. I verified the contract of Section 3 against a catalogue of 31 scenarios, each with an executable expectation, on the boards and under fault injection.")
    d.add_heading("6.1 Method: scenarios, fault injection and a trace checker", 2)
    P("Fault injection uses a userspace TCP proxy on the Pi (modes pass, refuse, refuse-window, reset-after, blackhole and delay), hooks behind a flag that is off unless requested, and a dedup probe that sends timed, crafted attempts. A trace checker reads the Pi, Jetson and proxy traces and verifies them against the contract: one terminal outcome per observation, commit strictly before C, no dispatch after expiry, retry only on UNAVAILABLE and within budget, queue and dedup bounds, and refused work never reaching a worker. A scenario passes only if the checker reports zero violations and every expectation is met. A board driver deploys an exact revision over SSH without root, runs a preflight (revision, CUDA provider, power mode, firewall, a 100-connect reconnect probe, a 50-timeout hand-off probe and five served probe requests), runs the catalogue, fetches the traces and cleans up.")
    d.add_heading("6.2 Results", 2)
    P("All 31 scenarios passed on the boards with zero checker violations, and the 43-run repeat schedule (F2 to F4, F11, F14 and F21 three times each) completed. Timing was stable to a few milliseconds, and the traces show the failure semantics doing what they were designed to do.")
    figure(d, FIG / "fig-rt.png", 14.0, "Elapsed time inside three observations on the boards: reset after admission with attach (F11), replay (F14) and late result (F21). MEASURED, R-RT; ranges across repeat runs.")
    item(d, "F11", "A reset after admission: attempt 1 failed UNAVAILABLE in 37.7 to 38.6 ms, and attempt 2 attached to the running work (disposition ATTACHED) in 369 to 377 ms, committing 1085 to 1090 ms before C. The retry did not dispatch the work again.")
    item(d, "F14", "A retry after the result finished: attempt 2 was REPLAYED in 4.8 to 5.2 ms without touching the GPU, and a retry after expiry returned DEADLINE_EXCEEDED in 4.1 to 4.3 ms.")
    item(d, "F21", "A late result: attempt 1 returned DEADLINE_EXCEEDED after 602 to 603 ms against a 600 ms deadline and the terminal outcome was REMOTE_FAILED, so a result that arrives after the cutoff is never committed.")
    P("The preflight measurements bound the two allowances in the fallback reserve: reconnect p99 of 2.23 ms against a 10 ms allowance, and hand-off overshoot p99 of 3.19 ms against the 25 ms estimate. Three per-value checks were nominally breached because of how three scenarios are constructed (F12a waits out its deadline and so commits close to C by design; F10a's second attempt includes a padded helper service; the F8 scenarios pad local service to build a queue); I kept the checks unchanged and list them in Appendix D.")
    d.add_heading("6.3 Testing the tests and recomputing the numbers", 2)
    P("A green suite says little until it fails when the logic is wrong, so I measured the tests too. I inserted deliberate bugs (mutants) into copies of the code and checked that the tests failed. The first helper tests killed 5 of 16 mutants and the requester core 17 of 20, which showed how little a green summary meant. After the first round of fixes 53 of 56 were killed, and after the board-driver work 84 of 86, with the two survivors an equivalent mutant (unobservable by construction) and one that cannot be exercised on Windows. Independent review of the first board evidence found defects that would have weakened later results: the helper recorded the wrong entry time and could admit expired work, a call with no gRPC deadline was admitted, the board driver would have bypassed the fault proxy, and the preflight service time rested on one sample rather than five. Each was fixed and re-verified before the numbers that depend on it were used (Appendix D).")
    P("A reproduction tool, `python -m fleetmesh.reproduce`, recomputes the headline numbers from raw traces and per-run summaries, offline and read-only, in about ten seconds, reusing the project's own trace and clock validators. Its first run made 300 checks, of which 295 passed and 5 flagged documentation figures that I had understated or rounded; I corrected the documents, not the data, and the recomputation now passes 299 checks with the saved evidence unchanged (verified by hashing every run directory before and after).")

    # ================= 7 held-out comparison =================
    d.add_heading("7. The Held-Out Policy Comparison", 1)
    P("The characterisation says what the hardware allows; the policy comparison asks what a requester and a lender should do with it. I compared the six policies and their variants on the boards at one operating point, chosen to sit inside the helper's fully served range: **8 offers per second arriving as bursts of two 10 ms apart every 250 ms, a 250 ms deadline, 240 offers per 30 s arm, over the direct wired link.**")
    d.add_heading("7.1 Design", 2)
    P("The comparison has two foreground regimes. **MAIN** is the jittered 100 ms-period stream of Section 5.4 (100 ms deadline, 40 ms jitter, 303 jobs per arm). **HEAVY** is a steady 50 ms-period stream with the same deadline and about half the GPU's capacity (600 jobs per arm), the regime in which borrowing has the least room. For each regime and block, nine arms run: B0, B1, B2, B3 at allowances of 100, 200 and 400 ms per 1000 ms, B4, the B4-onnx sensitivity variant, and B5. Each is paired with its own helper-only control that runs the same helper guard, policy file and foreground schedule without a requester. Three blocks per regime give 108 arms (54 pairs). The 300 held-out images were drawn with a different seed from the calibration images and were never used for tuning; blocks of 240 images overlap by 180, so they are not independent replicates of an image-level effect, and per-image outcomes are deterministic.")
    P("Scoring is a person detector criterion: a present image is useful when a person detection scoring at least 0.35 has IoU at least 0.5 with a non-crowd annotation, and an absent image is useful when no such detection remains after ignoring crowd regions. Because both nodes run the same Tiny model, a policy can lose useful requests but cannot gain accuracy over B0, which completed 240 of 240 offers; every useful-rate difference from B0 therefore equals the number of requests a policy failed to deliver in time. Alongside the useful rate I report the foreground miss change, the p99 added to the foreground against its own control, and the foreground's smallest slack.")
    d.add_heading("7.2 Headline: local-only is hard to beat at this operating point", 2)
    figure(d, FIG / "fig-h-tradeoff.png", 16.0, "Timely useful rate against the foreground p99 added by borrowing, per arm, for both foreground regimes. MEASURED, R-HELD; points are means of three blocks with min-to-max bars, p99 measured against each arm's own helper-only control.")
    P(f"No borrowing policy raised the requester's useful rate above local-only B0, which reached {A['MAIN']['B0']['timely_useful_rate_pp']['mean']:.2f} percent in both regimes. B1 sat about 2.5 points lower, B2 and B5 about 1.2 to 1.4 points lower and the B3 variants about 0.4 to 0.8 points lower, while every arm that borrowed moved the foreground's p99 up. The left-hand edge of Figure 8 is the story: points at the left are cheap for the lender, points at the top are good for the requester, and only B0 and B4 are both.")
    P("The reason is structural rather than an accident of tuning. A 250 ms deadline gives the Pi's local detector, at 100 to 140 ms, ample time to finish, so remote execution adds queueing and transfer without a rate gain, and the foreground missed no job anywhere, so there was no foreground cost to buy back. Where borrowing pays is where local execution cannot keep up. I saw the other side of that boundary in the live demonstration (Appendix G, PROTOTYPE): at 12 requests per second the Pi alone fell behind, with a 1.44 s median and 1 of 60 requests on time, because 12 per second times 0.103 s is a utilisation above one, while the remote path stayed near 48 ms. Offloading is a capacity and deadline question before it is a speed question, and the held-out comparison sits on the side of that boundary where the answer is to stay home.")
    d.add_heading("7.3 Reading the useful rate: a start-up transient", 2)
    figure(d, FIG / "fig-h-cold.png", 15.5, "Where requests were lost. Left: requests not committed in time, by offer index within an arm, summed over the 54 borrowing arms. Right: B1 response time by offer index. MEASURED, R-HELD.")
    P("The small useful-rate deficits of the borrowing arms are not a steady-state cost. Each borrowing arm starts a new helper process, and the helper's first inference takes 748 to 808 ms (the CUDA and cuDNN initialisation of Section 5.1), during which its single worker is busy and the first offers queue past their deadline. Of the 128 requests not committed in time across the 54 treatment arms, 114 fell on the first six offers of an arm and 125 on the first seventeen; B1's 2.5-point gap is exactly offers 0 to 5 of every arm. Once the helper is warm, borrowing arms completed their offers like B0. The foreground tail and slack results are not affected, because the foreground process warms up independently.")
    P("I take this as a finding about measurement as much as about policy. A helper must finish a warm-up inference before it advertises readiness, and a start-up transient of 0.75 s is large enough to look like a policy effect in any short arm. It also sharpens Section 7.2: the useful-rate ceiling at this operating point is B0's, and the borrowing arms are within start-up noise of it.")
    d.add_heading("7.4 The lender pays in margin, in proportion to what it lends", 2)
    figure(d, FIG / "fig-h-slack.png", 15.5, "Smallest foreground slack before its 100 ms deadline, by arm, for both regimes (mean of three blocks, min to max). MEASURED, R-HELD. The dashed line is B0's own slack.")
    P(f"Across all 108 arms the foreground missed no job: the miss change is 0.00 percentage points in every arm, block and regime. The cost of borrowing appears instead in the tail and the slack. Simple policies (B1, B2, B5) raised the foreground p99 by 13.5 to 13.9 ms in MAIN and 7.3 to 8.3 ms in HEAVY, and cut the smallest slack from about 47 ms to 32 to 34 ms (MAIN) and 40 to 43 ms (HEAVY). B0's p99 against its own control is the noise floor (-0.11 to +0.05 ms in MAIN) and shows no visible order effect between control and treatment. The foreground's 100 ms deadline is four times its 25 ms service time, so a 15 ms loss of margin is the visible shadow of a real contention (36 to 44 percent of borrowed executions overlapped the foreground), absorbed by the GPU.")
    d.add_heading("7.5 The B3 allowance is a rate limiter", 2)
    figure(d, FIG / "fig-h-allowance.png", 16.0, "B3 as the allowance grows. Left: share of helper admission decisions accepted. Middle: borrowed GPU service per second. Right: foreground p99 added. MEASURED, R-HELD; mean of three blocks.")
    P("B3 gives the helper a fixed allowance of borrowed service time per 1000 ms window. Raising it from 100 to 200 to 400 ms increased the share of admission decisions accepted from about 20 to about 42 to about 77 to 83 percent, and the borrowed service rose in proportion (about 72, 145 and 290 ms per second). The useful rate did not move (within about 0.4 points, one image, below B0's), so the allowance behaves as a rate limiter and not as a quality knob. The cost grows with the allowance and then saturates: the mean p99 added was 6.3, 11.1 and 11.9 ms in MAIN and 6.2, 9.9 and 11.7 ms in HEAVY, so most of the tail cost is paid by 200 ms, and the 100 ms allowance carries about half of it. I report the sweep as a set of operating points; a fixed allowance cannot choose a good one, because it knows nothing about when the foreground needs the GPU.")
    d.add_heading("7.6 Foreground-aware admission, and a phase-lock surprise", 2)
    figure(d, FIG / "fig-h-b4admit.png", 16.0, "Left: B4 and B4-onnx admission as predicted by replay (an upper bound recorded before the held-out data) against the boards. Right: why HEAVY B4 admitted nothing, drawn from the measured schedule alignment. MEASURED, R-HELD.")
    P("B4 lets the helper consult its own foreground's backlog, slack and next release before admitting a borrowed request. In MAIN it kept the foreground tail within +0.14 to +0.47 ms of B0 (mean 0.35 ms) while the simple policies added 6 to 14 ms, and its smallest slack was 48.0 ms against B0's 47.4 ms. It did this by borrowing little: 36 percent of helper admission decisions, 26 percent of the 240 offers. Within each block B4 was separated from B2, B3 and B5 on both tail and slack, and not separated on the miss change, which was 0.00 everywhere. The B4-onnx variant, which prices the foreground by its ONNX stage alone (30 ms in place of 54), admitted about half the offers and paid the same tail cost as the simple policies, which says the guard is only as protective as its estimate of the foreground's cost.")
    P("HEAVY produced the more instructive result. Replaying the guard over a uniform grid of admission instants predicted that B4 would admit about 11 percent of requests in HEAVY. On the boards it admitted none, in each of the three blocks (363 of 363 decisions refused). The cause is phase. The 250 ms burst period is a multiple of the foreground's 50 ms period and both start from one anchor, so each borrowed pair arrives 2 to 16 ms after a foreground release, exactly when the foreground is busy, and the guard sees a busy foreground every time. In MAIN the jitter breaks that alignment, and measured admission (36 percent) came close to the replay's 38 percent. Where bursts matter more, for B4-onnx, the boards admitted 54 percent against the replay's 87, because the second request of a burst pair finds the first already committed. **A guard that reads the lender's schedule is only as good as the schedule's relationship to the arrivals**; that is a property of timing alignment, not of load or hardware, and it is a design consideration for any admission rule that predicts the lender's near future.")
    P("In HEAVY, B4 therefore ran as B0 with a small cost: it lost one offer per block to FALLBACK_INFEASIBLE (one image, 0.42 points) and its minimum slack rose above B0's by 3.7 ms. The protective evidence for borrowing-while-protected thus comes from MAIN, where B4 borrowed a quarter of the offers at essentially no tail cost.")

    # ================= 8 failure behaviour =================
    d.add_heading("8. Failure Behaviour: What the Fallback Buys", 1)
    P("The second half of the held-out session injected faults at the policy level, using only the fault tools of Section 6: helper overload (a worker capacity of zero), unavailability (the Pi-side proxy refuses connections), disconnect (reset after admission), timeout (a blackhole) and expiry (the helper delays its reply by 250 ms). Each arm replayed block 1 of the held-out images with the MAIN foreground, one arm per cell. Each accepted arm produced its pre-declared evidence that the fault occurred, and the foreground missed no job in any fault arm (0 of 303 jobs, minimum slack 31.9 to 47.2 ms).")
    figure(d, FIG / "fig-h-faults.png", 15.0, "Timely useful rate (percent of 240 offers) by policy and fault. MEASURED, R-HELD, one arm per cell. B1 and B5 have no no-fault baseline of their own; the two B5 cells marked excluded are described in Section 8.3.")
    d.add_heading("8.1 Parallel fallback keeps the requester useful, at a price", 2)
    P("Racing the local Nano against the remote call kept the requester at about 93 percent under unavailability, blackhole and expiry. Sequential fallback fell to about 47 percent in the same cases: it lost half the offers, those with no time left for the Nano once the remote attempt and its single retry (which waits for the connection to be ready) had run their course. In the disconnect case the reset fails fast and both strategies fell back at once (93 percent). Under overload both recovered: the second request of every burst pair was refused by the helper, the sequential variant fell back on it (92.5 percent) and the parallel one answered locally (92.9 percent).")
    P("The price of the parallel strategy is discarded work. With no fault, the Pi ran the Nano for all 240 offers, 102 of those local results lost to the remote one, and 109 of the 240 remote attempts were cancelled after the local result won; the helper did work for 133 requests whose results were then discarded, against 1 in the sequential arm. Under unavailability and timeout the helper did no work at all, so nothing was wasted there. The comparison puts a number on the hedged-request trade-off of Dean and Barroso [4]: it buys reliability under failure and spends lender capacity to do so.")
    d.add_heading("8.2 A borrower with no fallback loses every request", 2)
    P("B1 sends everything remote with no local fallback, and the fault matrix shows what that means: under unavailability, disconnect, timeout and expiry it delivered nothing (0 percent useful), and under overload 45 percent. B5, which tries remote first and falls back to the local Tiny, recovered 94 percent under overload, 90 percent after a disconnect and 46 percent under expiry, where the delayed second request of each burst pair had no time left for a fallback. B1 and B5 differ in a single design decision, whether a safe local fallback exists, and the decision accounts for most of the difference between a system that degrades and one that stops.")
    d.add_heading("8.3 A deadline-boundary race, and a recording gap", 2)
    figure(d, FIG / "fig-h-race.png", 15.0, "How a first attempt of B2 or B5 can end unobserved. The helper's reply is written within a millisecond of the Pi's client deadline and the Pi gives up first. MEASURED, R-HELD, three requests.")
    P("Three first attempts failed the trace checker with a single unobserved send, in MAIN B2 and B5 (one per block); each repeat passed, and no HEAVY arm showed one. The three traces share a pattern. The policy placed the request remote first with the tightest remote timeout of any arm (102.8 ms); the helper queued it behind the other half of its burst pair (46 to 55 ms of waiting) and served it in 45 to 53 ms; the helper's send check passed 0.08 to 1.18 ms before its waiter deadline, and the send was logged from 0.13 ms before to 0.72 ms after it; and the Pi's client deadline fired at about the same moment, so it never saw the reply and the local Tiny committed 38.6 to 40.3 ms before C. The pattern is consistent with a race at the deadline boundary. Across all MAIN B2 and B5 attempts, 17 helper replies were sent within 2 ms of their deadline and 3 were not observed: about 1.4 per 1000 offers (exact 95 percent interval 0.3 to 4.1). Recorded hardware state and service times were flat over the session, so this is an operating point, remote timeouts that sit on the helper's service-time tail, and not a hardware limit.")
    P("The second finding concerns the retry gate. In B5's unavailable and timeout fault arms, the retry rule failed the checker on one or two requests of 240: the requester gates its retry on a fixed 100 ms attempt estimate, while the logged retry placement carries the policy view's 101 ms (100 ms plus a 1 ms validation allowance), and B5's 147 ms reserve leaves retry waits of 100.04 to 102.35 ms, so five of 958 retries fell inside the 1 ms band between the two numbers. All five logged waits are above 100 ms, so the gate admitted them legitimately; no retry ran past its budget, the foreground and terminal outcomes were unaffected, and under these faults a remote retry cannot succeed anyway. This is a recording-precision gap, not a safety defect, and it is why the two B5 cells in Figure 13 are marked excluded. Both findings point to the same improvement, which I note in Section 11: record the gate's own time and value.")

    # ================= 9 simulation =================
    d.add_heading("9. A Fleet Simulator: What Scale Adds, and What the Boards Corrected", 1)
    P("Two boards cannot show how a fleet behaves, so before the held-out runs I built a seeded, stdlib-only discrete-event simulator of vehicles, Jetson-like helpers with bounded queues and a periodic foreground task, and lossy links with failures. It implements B0 to B5 with a Nano fallback where the design allows. Its inputs are a few measured quantities (Pi and Jetson service-time quantiles, the wired round trip) and many assumed ones, and everything it produces is SIMULATED. I used it to ask which policies and which experiments deserved board time.")
    figure(d, FIG / "fig-sim-tradeoff.png", 10.5, "Timely useful rate against simulated foreground damage, city rush hour (40 vehicles, 5 helpers, load ramping to 1.5 times). SIMULATED, three seeds. The simulated foreground change rests on the assumption that foreground and borrowed work share one FIFO worker.")
    P(f"In the busiest scenario the simulator said what intuition suggests: remote-only B1 saturates the helpers ({pc(crh['B1']['timely_useful_rate_mean'])} percent timely), always-borrow policies B2 and B5 reach {pc(crh['B2']['timely_useful_rate_mean'])} and {pc(crh['B5']['timely_useful_rate_mean'])} percent with large simulated foreground damage, and admission-aware B3 and B4 reach {pc(crh['B3']['timely_useful_rate_mean'])} and {pc(crh['B4']['timely_useful_rate_mean'])} percent while keeping the damage to {crh['B3']['fg_miss_change_pp_mean']:.1f} and {crh['B4']['fg_miss_change_pp_mean']:.1f} points. Its single-pair scenario, which mirrors the testbed, put every remote policy at about 100 percent with no foreground change.")
    P("The boards then did two things to this picture. They **confirmed** the mechanism the simulator was built to show: admission that knows about the lender's own work protects it (B4's 0.35 ms against 6 to 14 ms for the simple policies). They also **corrected** it twice. The simulator's single-pair scenario, which mirrors the testbed, favoured remote execution on useful rate (local-only 87 percent against about 100), whereas on the boards at 8 offers per second and a 250 ms deadline local-only was best; the scenario's 10 Hz load and 140 ms deadline put the Pi over its capacity, which is the capacity boundary of Section 7.2, and the held-out comparison sampled it from the other side. And the simulator's foreground damage for always-borrow policies was too large: it rests on a shared-FIFO assumption, and the measured pairs show a GPU that absorbs concurrent foreground and borrowed work inside the deadline, with the cost visible as margin. I therefore read the simulation as a map of mechanisms and a generator of hypotheses, not as a source of numbers, and I did not use it to rank policies.")

    # ================= 10 discussion =================
    d.add_heading("10. What the Findings Mean", 1)
    P("Taken together, the measurements point to five lessons, each stated with the evidence behind it.")
    item(d, "1.", "**Borrowing is a capacity-and-deadline decision.** The accelerator is 4.1 times faster than the Jetson's CPU and about twice as fast end to end as the Pi, yet at a 250 ms deadline and 8 offers per second no policy beat local-only execution, because the Pi finishes in time. The demonstration at 12 per second shows the other side, where local execution queues and the helper is essential. The rule of thumb is to borrow when the local path cannot meet the deadline, not because the remote path is faster.")
    item(d, "2.", "**The lender's cost is margin, proportional to the borrowed share.** Across 108 arms the foreground never missed a deadline, but its p99 rose and its slack fell in proportion to the borrowed service (the B3 sweep makes the proportionality explicit). A miss counter would have reported nothing; the tail and slack show the cost.")
    item(d, "3.", "**Protection needs the lender's own schedule, and the schedule's phase matters.** The foreground-informed guard bought a 14 ms tail reduction relative to simple admission by borrowing little, and its behaviour in HEAVY shows that predictions of the lender's future can be defeated by schedule alignment. Guard designs should be tested against the arrival process they will meet, not only a uniform grid.")
    item(d, "4.", "**The fallback decides the failure outcome.** One design decision, a safe local fallback, separates 0 percent from 94 percent under faults, and racing the local fallback against the remote call is the strategy that keeps the requester useful when the remote path is silent. Its price is wasted lender work, which a reliability-minded fleet may accept and a capacity-constrained one may not.")
    item(d, "5.", "**Measure the start-up and the boundary.** A helper's first inference takes 0.75 s and a reply that lands within a millisecond of its deadline can be unobserved; both are invisible in averages and decisive in short arms and tight reserves. Warm-up before readiness and recording the gate's own value are cheap measures that remove most of the ambiguity.")
    table(d, ["If the situation is", "The measurements suggest"], [
        ["The deadline leaves the local detector ample time (250 ms against about 104 ms)", "Stay local; borrowing adds queueing and transfer and costs the lender margin"],
        ["Local execution cannot keep up (utilisation above one) or must hit a deadline below its service time", "Borrow, with a fast-refusing helper so the borrower keeps time to fall back"],
        ["The lender has its own deadline-bound foreground", "Admit with a guard informed by the lender's schedule; a fixed allowance only limits the rate"],
        ["The link is constrained", "Include the network in the route-cost estimate; the helper is no longer the bottleneck"],
        ["The remote path may fail or go silent", "Keep a local fallback; race it against the remote call if reliability matters more than lender capacity"],
    ], [7.4, 9.0], "A decision guide drawn from the measurements of Sections 5 to 8. It applies to this board pair, link and operating range.")

    # ================= 11 limitations and future work =================
    d.add_heading("11. Limitations and Future Work", 1)
    P("**Scope.** The study covers one pair of boards, one detector family, a wired link and one helper. The held-out comparison used a single operating point (8 offers per second in bursts, a 250 ms deadline) with three blocks per regime, one repeat per arm and a separation rule that screens for leads rather than testing significance; 1- to 2-image useful-rate differences are within what chance produces, while the tail and slack effects are many times the B0 noise. The foreground never missed a job, so I do not claim to have located the point at which lending causes real misses, only the margin it costs on the way there. The fault study used one arm per cell, scored the local Nano with the Tiny model's 0.35 threshold, and two B5 cells were excluded after a recording gap (Section 8.3). The simulator's magnitudes rest on assumptions the measurements only partly test, and the demonstration is a prototype rather than the tested runtime.")
    P("**What I would do next, in rough order of expected value.** (1) Warm-start every helper and repeat the held-out baseline, which would remove the start-up transient and settle how close the borrowing arms are to B0. (2) Push the stress axes the study held fixed: offered load toward the knee, requester deadlines down to about 40 ms (where the 100 ms remote-attempt floor changes the policies' behaviour), foreground period, jitter and burstiness, to find where each policy starts to hurt the requester or the lender and whether a guard or a deadline-aware allowance avoids it. (3) Record the retry gate's own time and value and the helper's send path, to turn the boundary race from a pattern consistent with a race into a measured rate. (4) Vary the link: shaped rates and delays, then Wi-Fi with an isolated access point and later peer-to-peer links without one. (5) Vary the models: a worse-but-fast requester model against a better helper model, with stricter COCO scoring, and TensorRT on the helper. (6) Broaden the workload: realistic arrival processes, a borrower with no fallback under a guarded helper, and requests only the helper can serve. Further out, broadcasting to several helpers, negotiated guarantees between helper and requester, and peer-to-peer topologies are natural extensions of the same contract.")

    # ================= 12 conclusion =================
    d.add_heading("12. Conclusion", 1)
    P("FleetMesh set out to find when borrowing a neighbour's GPU is worth it, and what it costs the neighbour. On a Raspberry Pi 5 and a Jetson Orin Nano, the accelerator is what makes a borrowed request attractive, but whether it pays depends on capacity and deadline: at a 250 ms deadline the Pi was better off at home, and the lender's price for every borrowed request was margin rather than missed deadlines. A guard that reads the lender's own schedule protected that margin, and its behaviour showed how timing alignment can defeat a prediction. A safe fallback decided how the system failed, and racing it against the remote call kept the requester useful when the remote path went silent. Underneath these results is a runtime whose contract holds on hardware under fault injection and whose numbers can be recomputed from the traces, which is what let me find three subtle effects, a start-up transient, a boundary race and a phase lock, and explain each rather than average over it.")
    P("What I take from the project is that offloading has to be treated as a systems question across the whole request path and both machines, and that the useful measurements are the ones that explain a mechanism: not which policy won, but why the lender's margin moves, when the guard sees a busy GPU, and what the fallback does when the network goes quiet.")
    P("**Acknowledgement.** I developed the implementation, review passes and documentation with AI coding assistants; the research design, the experimental protocol, the interpretation and the conclusions are my own.", after=4)

    # ================= references =================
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
        "[11] FleetMesh repository: specification, architecture and contracts, evidence layout and documentation. https://github.com/ironLegion88/fleetmesh",
    ]
    for r in refs:
        q = para(d, r, size=9.5, after=3); q.paragraph_format.left_indent = Cm(0.8); q.paragraph_format.first_line_indent = Cm(-0.8)

    # ================= appendices =================
    d.add_heading("Appendix A. Evidence Key and Reproducibility", 1)
    P("Run IDs are directories under `fleetmesh/runs/`, kept as recorded; the `week1-`, `week2-` and `week3-` prefixes name run series and are not a schedule. Raw run directories are retained locally and are not committed. Board addresses, credentials and held-out images are never part of the repository.")
    table(d, ["Label", "Run ID or source", "What it holds"], [
        ["R-CPU", ids["cpu"], "Warm host-local CPU profiles, Pi and Jetson"],
        ["R-CUDA", ids["cuda"], "Jetson CUDA installation, provider proof, warm profile"],
        ["R-XP", ids["xprov"], "Pi CPU against Jetson CUDA cross-provider smoke"],
        ["R-CLK, R-CLK0", ids["clock"] + "; week1-clock-20261126T201632Z", "Qualifying 12-minute clock window; first clock record and direct-link bring-up"],
        ["R-LOAD", ids["load"], "Remote load pilot: 12-step ramp and 21-trial sweep"],
        ["R-CONS", ids["constrained"], "Constrained link (10 Mbit/s, +20 ms): 12 trials against the normal sweep"],
        ["R-PAIR, R-PAIRH", ids["paired8"] + "; " + ids["paired16"] + "; " + ids["pairedh"], "Paired foreground trials: 100 ms period at 8 and 16/s (24 arms) and 50 ms period at 8/s"],
        ["R-RT", "; ".join(ids["rt"]), "Runtime acceptance on the boards: 31 scenarios, 43-run schedule"],
        ["R-CAL", "week3-board-885595b-20261129T041620Z", "Calibration session: guard check, B3 allowance sweep, smoke arms, reversed repeat"],
        ["R-HELD", "week3-board-458fa0f-20261129T125002Z (analysis week3-heldout-analysis-20261129T172922Z)", "Held-out comparison (108 arms), policy-level fault runs (22 arms) and six contract cases"],
        ["R-REPRO", ids["repro"], "Reproduction tool output: 299 checks recomputed from raw traces"],
        ["S-*", "FleetMesh-Presentation/sim/out/<scenario>/summary.json", "Simulation summaries: city-rush-hour, helper-failure-t60, link-degradation, lab-pair"],
        ["DEMO", "demo recordings (not under runs/)", "Live demonstration recordings; not controlled evidence"],
    ], [2.6, 7.4, 6.4], "Evidence key. Short labels used in the text and captions, with the runs that hold the raw data.", font_size=8)
    P("Runtime revisions on the boards: `c0c22b3` for the profiling, load, constrained and paired runs, `ef30efa` for the acceptance runs, and `458fa0f` for the held-out session. To recompute: `python -m fleetmesh.reproduce` recomputes the characterisation and runtime numbers from raw traces; `python -m fleetmesh.heldout_report` recomputes the held-out tables read-only from the retained traces; this report's tables and figures are rebuilt by `python refresh_data.py`, `python refresh_heldout.py` and `python build.py` in `report/`.")

    d.add_heading("Appendix B. Held-Out Comparison: Full Tables", 1)
    for cond, ttl in (("MAIN", "MAIN foreground (100 ms period, 40 ms jitter, 303 jobs per arm)"), ("HEAVY", "HEAVY foreground (50 ms period, steady, 600 jobs per arm)")):
        rows = []
        for a in ARMS:
            m = A[cond][a]
            adm = "n/a" if a == "B0" else f"{m['admission_pct']:.1f}"
            rows.append([ARMNAME.get(a, a), rng(m["timely_useful_rate_pp"], f2), rng(m["p99_delta_ms"]), rng(m["min_slack_treatment_ms"]),
                         adm, f"{m['borrowed_ms_per_s']:.0f}", f"{m['fallback_pct']:.1f}"])
        table(d, ["Arm", "Timely useful (pp)", "Foreground p99 added (ms)", "Min slack (ms)", "Helper-admitted (%)", "Borrowed (ms/s)", "Fallback (%)"], rows,
              [2.2, 3.1, 3.3, 3.0, 1.9, 1.5, 1.4], f"{ttl}. MEASURED, R-HELD; mean (min to max) of three blocks. The foreground miss change is 0.00 pp in every arm. Helper-admitted is the share of helper admission decisions accepted.",
              align=["l", "r", "r", "r", "r", "r", "r"], font_size=7.5)

    d.add_heading("Appendix C. Policy-Level Fault Runs", 1)
    cases = ["NOM", "OVL", "UNA", "DIS", "TMO", "EXP"]
    rows = []
    for c in cases:
        for r in [x for x in HD["e4"] if x["case"] == c]:
            rows.append([c, r["policy"].replace("-wr", ""), f"{r['useful_pct']:.1f}", f"{r['valid_pct']:.1f}", f"{r['fallback_pct']:.1f}", str(r["cancellations"]), f"{r['fg_missed']}", f"{r['fg_min_slack_ms']:.1f}"])
    table(d, ["Case", "Policy", "Useful (%)", "Valid (%)", "Fallback (%)", "Cancels", "Fg misses", "Fg min slack (ms)"], rows, [1.4, 2.8, 2.0, 2.0, 2.2, 1.6, 1.8, 2.6],
          "Per-arm results of the policy-level fault runs, MEASURED, R-HELD, one arm per cell, 240 offers each. Rates are over all offers. Parallel Nano arms are the prospective-withdrawal variant (a helper reply to an attempt the requester had withdrawn after a local win is an explained, not unobserved, send). B5 under unavailability and timeout is absent (Section 8.3).",
          align=["l", "l", "r", "r", "r", "r", "r", "r"], font_size=8)

    d.add_heading("Appendix D. Runtime Verification Records", 1)
    table(d, ["Scenarios", "Behaviour exercised"], [
        ["F0a to F0c", "Matched smoke: Pi local, remote and remote with fallback; cross-provider comparison"],
        ["F1, F5, F7a to F7c, F8a, F8b, F9a, F9b", "Queue, ingress, overflow and bounds"],
        ["F10a to F10c, F11, F12a, F12b, F16", "UNAVAILABLE, reset, non-retryable and execution failures"],
        ["F2 to F4, F11, F13 to F16, F18, F21, F22", "Attach, expiry, replay, identity conflict, restart, cross-clock late result"],
        ["F6a, F6b", "Cutoff and freshness: commit strictly before C"],
        ["F19", "Bad input: zero dispatch"],
        ["F17, F20", "Workstation evidence only"],
    ], [6.0, 10.4], "Scenario coverage of the acceptance catalogue (31 scenarios). MEASURED on the boards, R-RT, except F17 and F20, which ran on the workstation only.", font_size=8.5)
    table(d, ["Check", "Evidence", "Result"], [
        ["Preflight reconnect p99 at most 10 ms; hand-off overshoot p99 at most 25 ms", "p99 2.23 ms (n = 100); p99 3.19 ms (n = 50)", "Met"],
        ["Non-late terminals commit at least 100 ms before C", "F0 1309 to 1458; F8 702 to 1095; F10a 1204; F10b 593; F12b 1382; F12a 39.4 to 40.4", "Met except F12a, which waits out its deadline and falls back by construction"],
        ["Pi local work_end p99 at most 121 ms, maximum at most 146 ms", "F0a 103.5; F10b 104.9; F12 103.6; F8a and F8b 401 to 405", "Met except F8, which pads local service to about 400 ms to build a queue"],
        ["Retry attempt 2 rpc at most 100 ms", "F10a attempt 2 293.7 ms", "Attempt 2 includes the padded helper service of that scenario"],
        ["Validation p99 at most 1 ms with the local lane busy", "Maximum 0.233 ms", "Met"],
        ["F12a fallback placement minus library deadline at most 25 ms", "3.4 ms (4 placements); maximum 59.8 ms (n = 6)", "Met (0 violations)"],
    ], [6.2, 5.6, 4.6], "Per-value checks of the test profile against the board evidence. MEASURED, R-RT. The three nominal breaches are properties of scenario design; no check was changed.", font_size=8)
    table(d, ["Problem", "How it was found", "Fix and effect"], [
        ["Half-span clock model chosen after seeing a result", "Independent recomputation of the bound", "Drift-based model frozen before the window; the bound moved from 4 to 2 ms because the method changed"],
        ["onnxruntime-gpu 1.31.1 has no kernel for this GPU", "First Slice node failed with cudaErrorNoKernelImageForDevice", "Pinned 1.32.0 by wheel hash in a separate environment"],
        ["Helper recorded the wrong entry time and admitted expired work", "Review against the contract", "Fixed and re-reviewed before hardware"],
        ["A call with no gRPC deadline was admitted; refusals skipped the end-of-wait event", "Review against the contract", "Fixed and re-reviewed before hardware"],
        ["The board driver would have bypassed the fault proxy; preflight could never pass", "Review against the contract", "Fixed before the first board run"],
        ["Preflight service time was one sample, not five", "Review read the raw traces", "Probe timeout lowered; preflight fails on any refusal; service p50 49.1 to 47.6 ms, results unchanged"],
        ["A 64-key dedup fixture cap silently limited sweep points", "Review of the harness", "Sweep reports every refusal reason per point; cap sized from offers"],
        ["The foreground stream's script mode published idle heartbeats", "Review of the harness", "Fixed so the stale-signal and recheck scenarios can be produced"],
        ["The reproduction tool wrote a file into saved evidence", "Review of the tool", "Fixed, with a test that hashes every run directory before and after"],
        ["A semantic merge conflict between the runtime test and three new policy fields", "Test of the merged tree", "Merged tree tested; failing test fixed"],
    ], [5.4, 4.6, 6.4], "Defects found by review and by failures, and their fixes. These are process records, not measurements.", font_size=8)

    d.add_heading("Appendix E. Commissioning Log", 1)
    table(d, ["Step", "What happened", "Outcome and what it changed"], [
        ["Matched smoke, 100 Mb/s switch", "Pi-local and Pi-origin Jetson gRPC on two COCO images", "16 and 0 detections on both paths, one-to-one match at zero tolerance; first end-to-end check of the contract (R-TENDA)"],
        ["Direct link", "Cable swapped for CAT6A; 1000 Mb/s negotiated; four bound ICMP probes", "RTT 0.230 / 0.288 / 0.414 ms (min / mean / max); earlier runs labelled old-cable (R-CLK0)"],
        ["Clock reference", "Cloudflare NTP against a local reference", "Best root delay about 164 ms against 5 ms; the Jetson became the Pi's only reference"],
        ["Numerical edge case", "Pi Tiny produced raw probabilities of exactly -2^-24 on two images", "Values within 2^-23 of [0, 1] accepted with clipping on both boards"],
        ["Warm CPU profile", "Four launches aborted before the profile completed", "Final profile: p50 spread 0.18 to 0.90 ms; throttle register 0x0 in all 306 samples (R-CPU)"],
        ["Jetson CUDA", "onnxruntime-gpu 1.31.1 loads but fails on the first Slice node", "Pinned 1.32.0 with a wheel hash and 19 packages; first inference about 0.7 s (R-CUDA)"],
        ["Cross-provider smoke", "Pi CPU against Jetson CUDA on the two pinned images", "One-to-one agreement within 1e-3 (R-XP)"],
        ["Clock qualification", "Two sampling-error models rejected, a third frozen before the window", "2 ms bound over 12 minutes (R-CLK)"],
        ["Load pilot", "A dry run, then a 12-step ramp and a 21-trial sweep", "Capacity about 16/s, knee between 16 and 20; one hung SSH job kept and repeated (R-LOAD)"],
    ], [3.4, 6.2, 6.8], "Bring-up steps in the order they happened, including those that failed, because several changed later choices.", font_size=8)

    d.add_heading("Appendix F. Simulation Calibration and Results", 1)
    table(d, ["Input", "Value", "Basis"], [
        ["Pi Tiny service, 4 threads (local)", "101.3 / 103.7 / 107.0 / 120.6 / 141.4 ms (min, p50, p95, p99, max)", "Measured (R-CPU)"],
        ["Pi Nano service, 4 threads (fallback)", "48.6 / 50.9 / 53.1 / 54.7 / 72.1 ms", "Measured (R-CPU)"],
        ["Jetson Tiny service, CUDA", "21.2 / 24.8 / 27.5 / 30.4 / 31.0 ms", "Measured (R-CUDA)"],
        ["Direct wired link round trip", "0.29 ms mean", "Measured (R-CLK0)"],
        ["Wireless link", "4 ms one-way base, 0.5 ms/km, lognormal jitter 0.3, 100 Mb/s, 1% loss with 50 ms retransmit", "Assumed"],
        ["Workload and queues", "160 KB request, 2 KB response; periods 80 to 200 ms, deadline 140 ms; foreground period 100 ms, deadline 60 ms; helper borrowed queue 4; B3 depth allowance 2", "Assumed"],
        ["Contention model", "Foreground and borrowed work share one FIFO worker", "Assumed (not supported by the paired measurements)"],
    ], [4.8, 8.0, 3.6], "Simulator inputs. Everything marked Assumed has no measurement behind it; the full list is in `sim/CALIBRATION.md`.", font_size=8)
    rows = []
    for sc in ["city-rush-hour", "helper-failure-t60", "link-degradation", "lab-pair"]:
        for p, v in S[sc]["comparison"].items():
            rows.append([sc if p == "B0" else "", p, pc(v["timely_useful_rate_mean"]), f'{v["fg_miss_change_pp_mean"]:.1f}', f'{v["helper_utilization_mean"] * 100:.0f}%'])
    table(d, ["Scenario", "Policy", "Timely useful (%)", "Foreground change (pp, simulated)", "Helper util."], rows, [4.0, 1.6, 3.4, 4.6, 2.6],
          "All simulated scenarios, mean over seeds 1 to 3. SIMULATED, S-*. The foreground change rests on the shared-FIFO assumption; B3 and B4 settings are not tuned.", align=["l", "l", "r", "r", "r"], font_size=8)
    figure(d, FIG / "fig-sim-fg.png", 13.0, "Simulated change in foreground deadline-miss rate by policy and scenario. SIMULATED. B0 never borrows, so its change is zero by construction.")

    d.add_heading("Appendix G. The Live Demonstration Prototype", 1)
    P("I built a small demonstration because a deadline-bound request that moves to the local path when the helper dies is easier to see than to describe. The requester has three modes (LOCAL, REMOTE and FALLBACK), a laptop dashboard shows telemetry from both boards, and a control kills and restarts the helper on stage. It is a simplification of the budget rule of Section 3.3, without retry, deduplication or a bounded-queue contract, and I do not cite it as evidence for the runtime. On the boards, with a 200 ms deadline at 6 requests per second, local Tiny took 103 ms median and the Jetson CUDA remote path 52 ms median, end to end. Killing the helper moved FALLBACK to the local path with every deadline met (worst request 172 ms), and the first remote request returned about 5 s after the restarted helper reported ready. At 12 requests per second local alone collapsed (1.44 s median, 1 of 60 on time), consistent with a utilisation of 12 times 0.103 s, about 1.24, while the remote path held 48 ms. Only 6 and 12 requests per second were recorded, so I treat these as an illustration of the boundary discussed in Section 7.2, not as a measurement of it.")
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
    import figures, figures_heldout
    figures.all_figs(); figures_heldout.all_figs()
    D = json.loads((HERE / "data.json").read_text(encoding="utf-8"))
    HD = json.loads((HERE / "data-heldout.json").read_text(encoding="utf-8"))
    d = build_doc(D, HD)
    d.save(OUT_DOCX)
    print("wrote", OUT_DOCX)
    if "--no-pdf" not in sys.argv:
        print("pages:", to_pdf(OUT_DOCX, OUT_PDF)); print("wrote", OUT_PDF)


if __name__ == "__main__":
    main()
