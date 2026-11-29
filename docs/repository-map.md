# Repository map

A quick orientation for people and agents. Read this before searching the tree. Update it in the same commit that moves or adds a module, command, or guide.

## Layout

| Path | Purpose |
| --- | --- |
| `src/` | Implementation, installed as the `fleetmesh` package (`package-dir` in `pyproject.toml`). |
| `manifests/` | Pinned JSON for models, labels and the COCO smoke subset. Packaged as `fleetmesh.manifests`. |
| `tests/` | Workstation unit tests (`python -m unittest discover tests`). |
| `configs/` | Run configuration templates. `week2-test-profile.template.json`, `week3-policy.template.json` and `week3-board-plan.template.json` are all nulls until the owner approves a profile. |
| `docs/` | Public guides and the Checkpoint 1 documents. |
| `runs/` | Local evidence, one directory per run ID. Ignored by Git. |
| `artifacts/` | Downloaded model and dataset files. Ignored by Git. |
| `build/`, `*.egg-info/`, `__pycache__/` | Build output. Ignored by Git. |

Generated and ignored: `src/inference_pb2.py` and `src/inference_pb2_grpc.py` come from `src/inference.proto` during `pip install` (`setup.py`). Edit the `.proto`, never the stubs.

## Source modules (`src/`)

| Module | Role |
| --- | --- |
| `__main__.py` | CLI entry (`python -m fleetmesh`). Subcommands: `fetch`, `local`, `provider-probe`, `helper` (Week 2: `--config`, `--run-id`, `--closed-runs-file`, optional fault plan; Week 3: `--guard`, `--policy-config`), `requester` (Week 2 `--mode`, or Week 3 `--policy` with `--policy-config` and `--start-at-unix-ns`), `remote`, `compare`. |
| `detector.py` | Shared YOLOX ONNX Runtime path: JPEG decode, preprocessing, inference, score bounds and clipping, NMS. Used by requester and helper. |
| `rpc.py` | Unary gRPC transport: identity, response validation, the helper `InferenceService` (entry pipeline, ingress counter, worker threads, waiters, drain) around the coordinator, `serve`, and the client `call_attempt`. |
| `requester_core.py` | Week 2 Pi requester state machine (Week 3 adds the policy call, parallel branches, withdraw and the lane drain): `Observation` (R, D, F, C, single commit), `LocalLane`, reserve, retry gate, fallback, fixed `RoutePolicy`, terminal reasons. Injected clock, transport, validator and local executor. |
| `requester.py` | Week 2 requester runtime: run channel `RpcTransport`, in-flight pool, local worker threads, schedule release, trace (`python -m fleetmesh requester`). |
| `policy.py` | Week 3 Pi policy engine: `ReplyTimingTracker`, `RouteCostEstimator`, `RouteView`/`Placement`, policies B0 to B5 and the separate `seq-nano` and `par-nano` variants. |
| `policy_config.py` | Week 3 strict loader for the policy settings file (`configs/week3-policy.template.json`, all nulls). Placeholders only, nothing frozen. |
| `guards.py` | Week 3 helper guards: `TrackingGuard`, B3 `FixedAllowanceGuard`, B4 `ForegroundGuard` and the `ForegroundStateReceiver` (loopback UDP). Run under the coordinator lock. |
| `foreground.py` | Week 3 Jetson foreground stream (`python -m fleetmesh.foreground`): pure core (schedule, admission, Week 1 miss rule, snapshots) plus the threaded runtime, state publisher and CLI. Separate process, schema-v1 `foreground_*` events. |
| `fake_device.py` | Week 3 workstation fake-service model (`python -m fleetmesh.fake_device`): a shared FIFO device so fake borrowed and foreground work contend. Test-only, never a result. |
| `fake_detector.py` | Deterministic weight-free detector for workstation loopback tests (`helper --detector fake`, needs `--allow-fault-injection`). Week 3 adds a Nano manifest identity, deterministic per-JPEG jitter and a shared fake device. |
| `policy_scenarios.py` | Week 3 workstation scenario catalog as data: fixture runtime and policy profiles, fake service times, schedules, P0 to P5, VS, VP1 to VP3, the C1 allowance grid and the C2 guard-check pairs. Test-only values, never settings. |
| `arm_verify.py` | Held-out and fault runs: per-arm verification after each attempt (policy, runtime, dataset, schedule and offered-sequence digests, inert fault injection, `run_end` outcomes, boot ID and power mode, control activity, checker findings). Reads no performance metric. |
| `policy_check.py` | Week 3 trace invariants (`python -m fleetmesh.policy_check`): runs the Week 2 `trace_check` and adds policy, guard, parallel and foreground rules, the optional `--proxy` input the prospective par-nano `withdrawn_after_local_win` rule and the disconnect `tied_to_proxy_reset` rule for unobserved sends. |
| `evaluation.py` | Week 3 evaluation harness (`python -m fleetmesh.evaluation`): `score`, `summarize`, `foreground`, `pair`, `sweep`, `split`, `manifest`, `quality` (C4: Tiny detector on the CPU over the calibration images of an approved split). `split` leaves out crowd-only images and keeps profiling images out of held-out. Rates over all offered, paired foreground deltas, no selection. |
| `heldout_dataset.py` | Verified fetch of the approved held-out JPEGs (`evaluation heldout-dataset`): JPEG marker, size, pixel and annotated-dimension checks that refuse and never drop, a COCO-format manifest and its digest record. |
| `heldout_report.py` | Read-only analysis of a held-out and fault run directory from retained traces (`python -m fleetmesh.heldout_report`): frozen scoring, paired deltas, mean and min-max with n, block-paired within-block differences, exclusions, predicted against measured B4 admission, SVG figures and E4 rows. |
| `heldout_plan.py` | Held-out and fault plan generator and checker: `build_plan` copies the frozen design folder (conditions, arm table, run order, offered sequences, E4 arms) into a driver plan, `check_plan` asserts the plan equals the design (policy digests, order, sequences, foreground digests, runtime and scoring digests, E4 expected runtime digests). |
| `policy_boards.py` | Week 3 resumable board driver behind `policy_runs boards`: plan and deployment handling, steady or variable foreground regime per stage, a labelled B4 sensitivity stage, preflight (exit 3), per-arm clock rules, budget gate (exit 4), resume with `-a1` repeats, and a loopback stand-in. Written, not run on the boards. |
| `policy_runs.py` | Week 3 workstation driver (`python -m fleetmesh.policy_runs workstation`): per-arm processes (fake device, helper, foreground, requester), checker, C1 sweep and C2 guard check, labelled harness exercised. |
| `reproduce.py` | Evidence reproduction (`python -m fleetmesh.reproduce`): recomputes every headline claim from the raw traces in `runs/`, compares it with the quoted numbers (PASS or MISMATCH), writes `reproduction.json` and `.md`, exits non-zero on a mismatch or missing evidence. See `docs/reproducibility.md`. |
| `inference.proto` | Wire contract. Matches `docs/checkpoint-1/architecture-and-contracts.md`. |
| `artifacts.py` | Manifest loading, SHA-256 checks, download and materialize of models and COCO inputs. |
| `profiling.py` | Week 1 profiling CLI (`python -m fleetmesh.profiling`). Subcommands: `select`, `schedule`, `model`, `foreground`, `remote`, `summarize`, `pair`. A Week 1 tool: it needs the Week 1 helper revision (`c0c22b3`), not the Week 2 helper. |
| `profile_summary.py` | Trace parsing, percentiles, replay and helper-lifecycle checks, remote summaries, paired foreground comparison. A Week 1 tool that reads Week 1 helper traces, so it needs the Week 1 helper revision (`c0c22b3`). |
| `clock_domain.py` | Host and boot identity recorded with monotonic timestamps. |
| `clock_qualification.py` | Stdlib-only chrony diagnostics. `collect` samples tracking, sources and sourcestats with wall and monotonic anchors. `bound` computes `CLOCK_UNCERTAINTY_MS` and continuity checks. |
| `wire_status.py` | Week 2 failure reason to gRPC status map, `abort_with`, and client `AttemptOutcome` classification. |
| `telemetry.py` | Week 2 schema-v1 JSONL `TraceWriter` with field validation. |
| `runtime_config.py` | Week 2 strict JSON config loader producing frozen objects (ms in files, ns in objects). |
| `faults.py` | Gated fault-plan loader and hook queries (`allow=True` required). |
| `fault_proxy.py` | Week 2 test-only userspace TCP proxy (`python -m fleetmesh.fault_proxy`): per-connection modes `pass`, `refuse`, `refuse_window`, `reset_after`, `blackhole`, `delay`; emits `fault` events. |
| `dedup_probe.py` | Week 2 test-only timed probe of crafted helper attempts (`python -m fleetmesh.dedup_probe`): identity and payload mutations, cancel-after; emits `rpc_*` events. |
| `trace_check.py` | Week 2 trace checker (`python -m fleetmesh.trace_check --pi --jetson [--proxy] --expect`): verifies Pi, helper and proxy traces against the contract, counts `unobserved_send`, writes `check.json`. |
| `acceptance.py` | Week 2 drivers (`python -m fleetmesh.acceptance`): `workstation` (build check, unit tests, loopback scenarios, checker) and `boards` (ssh suite with a live-helper preflight and a default CORE set; run on both boards, 31 of 31 scenarios passed), plus the `reconnect-probe` and `overshoot-probe` preflight probes. |
| `acceptance_scenarios.py` | Week 2 scenario catalog as data: config overrides, fault plans, proxy and probe scripts, schedules, expectations, board IDs and repeats. |
| `helper_admission.py` | Week 2 pure helper state machine: run gate, dedup ledger, result cache, bounded FIFO, admission, worker step, waiter send check, guard hooks. Driven by an injected clock and detector. Public transitions run under one lock. Week 3 guards get the in-lock time, `on_dispatch` and `guard` trace events. |

## Documents

| Document | Use it for |
| --- | --- |
| `docs/runtime-acceptance.md` | Running and reading the Week 2 trace checker, fault tools and the workstation and board acceptance drivers. |
| `docs/policy-evaluation.md` | Running and reading the Week 3 policy harness, the sweep and guard check, the metrics and what is not run. |
| `docs/week3-board-runbook.md` | The exact Week 3 board-stage steps: stage order and board minutes, owner pre-steps, the start and resume commands. |
| `docs/week3-heldout-freeze.md` | The frozen held-out design (E3) and the E4 fault-run design: settings with sources, conditions, arms and order, held-out data handling, analysis rules, the par-nano withdrawal rule and the open questions. |
| `docs/week3-heldout-implementer-tasks.md` | Ordered implementer tasks, the defects found while planning, the checks before the boards, the clock-check-only pre-steps and the Orchestrator gates for the held-out and fault runs. |
| `docs/week3-heldout-runbook.md` | The held-out and fault session runbook: the board-prep venv install, deployment, start and resume commands, what to expect and cleanup. |
| `docs/week3-heldout-results.md` | The measured held-out results: E3 block-paired tables, the B3 sweep, B4 against B4-onnx with predicted against measured admission, the E4 fault arms, exclusions and repeats, the two checker findings, risks and talking points. |
| `docs/week3-findings-diagnosis.md` | Diagnosis of every repeat, exclusion and checker failure of the Week 3 calibration and held-out board runs (classes A to E), the start-of-arm and schedule effects behind notable accepted arms, and the findings worded for the report. |
| `docs/testbed-setup.md` | Board preparation, static Ethernet, helper restriction, artifact checks, matched smoke, provider proof. |
| `docs/performance-profiling.md` | Deployment record, clock alignment, input pinning, warm service profiling, remote load replay, paired foreground trials. |
| `docs/checkpoint-1/specification.md` | Scope, requirements, acceptance evidence. |
| `docs/checkpoint-1/architecture-and-contracts.md` | Wire format, clocks, queues, admission, failure behavior. Its Version 1 runtime details section specifies the Week 2 status mapping, state tables, trace fields and configuration. |
| `docs/checkpoint-1/implementation-and-evaluation-plan.md` | Milestones, policies, controls, and the testbed commissioning record with pending decisions. |

## Common commands

```sh
python -m pip install -r requirements-cpu.txt   # CPU environment
python -m pip install -e .                      # builds gRPC stubs
python -m unittest discover tests               # workstation tests
python -m fleetmesh.acceptance workstation      # Week 2 workstation acceptance run (writes runs/)
python -m fleetmesh.policy_runs workstation     # Week 3 policy harness run (fake-service model, writes runs/)
python -m fleetmesh --help
python -m fleetmesh.profiling --help
```

## Conventions

- Run IDs name directories under `runs/`, for example `week1-direct-<revision>-<UTC timestamp>`. Docs and reports cite them. Keep a new directory per attempt, including failed ones.
- Each run directory should carry the commands, revision, input digests, raw output and a short README or runbook. Board access details stay in `runs/`, not in public docs.
- Pin the exact revision on the boards before a run. Record workstation and board runs separately.
- Commit small changes directly to `main`. Use one branch per larger work stream, merge it with `git merge --no-ff` and a Conventional merge commit, then delete it.
