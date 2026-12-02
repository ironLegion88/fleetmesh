# FleetMesh

**When does borrowing inference from a nearby device pay off, and what does it cost the lender?**

FleetMesh is an experimental systems study of deadline-aware inference offloading on heterogeneous edge devices. A Raspberry Pi 5 (the requester) replays camera-like detection requests and decides, for each one, whether to run YOLOX object detection locally or borrow a Jetson Orin Nano (the helper) over wired Ethernet. The helper runs its own periodic, deadline-bound foreground inference and decides independently whether to admit each borrowed request. Every request has a deadline and a safe local fallback.

The project measures both sides of the trade: the requester's timely-result rate and response time, and the damage borrowing does to the helper's own foreground tail latency and slack.

![Trade-off between requester benefit and helper cost across policies](report/figures/fig-h-tradeoff.png)

## Key findings

All numbers are MEASURED on one hardware pair over a wired link (8 offers/s, 250 ms deadline, YOLOX-Tiny, 54 treatment arms with matched controls) unless marked otherwise.

- **The helper GPU is much faster, but end-to-end gains are modest.** CUDA inference is 4.1x faster than the Jetson's CPU and 4.2x faster than the Pi, yet a remote response is only about 2x faster than local once the network, validation and queueing are included.
- **Offloading cut requester latency but did not raise the timely-useful rate.** Median committed-result latency fell from about 137 ms (local only) to about 72 ms with remote-leaning policies (B1, B2, B5), with 0 to 7 local inferences instead of 240. Local-only execution still had the highest timely-useful rate.
- **Borrowing costs the lender its tail.** Simple borrowing policies added 6 to 14 ms to the foreground p99 latency. A foreground-aware admission policy (B4) added 0.35 ms by borrowing little, and borrowed nothing when the foreground ran at a 50 ms period. No foreground job missed its deadline in any arm.
- **The fallback design matters under faults.** Under helper unavailability, blackholed links and expiry, a parallel local fallback kept about 93% of requests timely versus about 47% for a sequential one.
- **Start-up dominates the losses.** 129 of 12,960 offers were not committed in time, concentrated in the first offers to a freshly started helper (first inference 748 to 808 ms), not in steady state.

Limits are stated in the report: one device pair, one wired link, a small set of model and workload settings, and several open questions (listed in the report's Limitations and Future Work).

## Architecture

![FleetMesh architecture: requester, helper, foreground stream and policies](report/figures/fig-architecture.png)

- **Requester (Pi 5).** Releases a request schedule, chooses a placement under a deadline and a freshness cutoff, commits exactly one result, and falls back locally when the remote path cannot finish in time.
- **Helper (Orin Nano).** A unary gRPC service with strict request validation and its own admission decision; runs a separate foreground inference stream whose state can inform admission.
- **Policies.** B0 local only; B1 always remote with one budget-gated retry; B2 the faster estimated route; B3 the same rule with a fixed helper service-time allowance; B4 the same rule with foreground-aware helper admission; B5 prefers remote. Two fallback variants (sequential and parallel Nano) are compared separately.
- **Evaluation.** A pre-registered, paired design: every treatment arm has a matched helper-only control, and every reported number is recomputed from retained traces.

## Repository layout

| Path | Contents |
| --- | --- |
| `src/` | The `fleetmesh` package: runtime, policies, guards, foreground stream, trace checker, analysis and reproduction tools |
| `tests/` | Workstation unit tests |
| `configs/`, `manifests/` | Run templates and pinned model and dataset manifests |
| `docs/` | Specification, architecture and contracts, results, plan and conventions |
| `report/` | The final report ([PDF](report/FleetMesh-Report.pdf), [Word](report/FleetMesh-Report.docx)), figure and table sources and the data they read |
| `presentation/` | The slide deck, live dashboard, demo backend and fleet simulation (simulated results are labelled as such) |

Raw evidence (run traces) lives under `runs/`, which is not tracked in Git; model weights and datasets are fetched separately.

## Getting started

Python 3.10 to 3.13.

```sh
python -m pip install -r requirements-cpu.txt
python -m pip install -e .            # builds the gRPC stubs from src/inference.proto
python -m unittest discover tests     # workstation tests
```

Running the two-board experiments needs the hardware testbed described in [testbed setup](docs/testbed-setup.md); the runbooks are in [docs](docs/). Recomputing the headline numbers from retained traces:

```sh
python -m fleetmesh.reproduce
```

See [reproducibility](docs/reproducibility.md) for what the reproduction tool covers and what it does not.

## Where to read next

- [Final report (PDF)](report/FleetMesh-Report.pdf): the full study, with figures, tables and appendices.
- [Start here](docs/START-HERE.md): current state, direction and conventions.
- [Held-out results](docs/week3-heldout-results.md) and the [findings diagnosis](docs/week3-findings-diagnosis.md).
- [Architecture and wire contracts](docs/checkpoint-1/architecture-and-contracts.md) and the [specification](docs/checkpoint-1/specification.md).
- [Master plan](docs/master-plan.md) and the [repository map](docs/repository-map.md).

## Status

The course-project phase (report and deck) is complete and is now continuing as an independent research project. Next work: a warm-started baseline, breadth and stress experiments (offered load, tighter deadlines, shaped links, Wi-Fi, foreground intensity) and an investigation of where borrowing starts to pay and where lending starts to cause misses. See the [master plan](docs/master-plan.md).

## Licence

No licence has been chosen yet; all rights are reserved until one is added.
