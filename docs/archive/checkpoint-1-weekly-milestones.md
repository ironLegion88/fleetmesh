# Checkpoint 1 weekly milestones (archived)

Copied from `docs/checkpoint-1/implementation-and-evaluation-plan.md` at `ec2a6eb`; superseded on 2026-11-30 by [the master plan](../master-plan.md); the work is unchanged. Week labels map to blocks in the [label mapping](../label-mapping.md).

## Ownership and milestones

The Implementer owns board setup, runtime and policy implementation. The Planner owns benchmark design, run configuration and analysis. The Reviewer evaluates implementation and evidence independently. QA verifies milestone exits and reruns the acceptance checks. The Orchestrator coordinates handoffs and tracks dependencies. The project owner approves profiling-derived settings before freeze and approves final release.

| Stage | Work and dependency | Owner | Exit evidence |
| --- | --- | --- | --- |
| Week 1 · Setup and profiling | Bring up the Pi, Jetson and isolated Ethernet. Verify model and COCO provenance, ONNX Runtime providers and matched Tiny results. Profile warmed Tiny on both boards and Nano on the Pi, then profile the full remote path and characterize the foreground workload. | Implementer for board/model runs, Planner for profiles, QA for exit | Reproducible setup commands and board manifests, pinned model/data manifests, provider evidence, matched results, raw profile traces, saturation curves and prioritized configuration proposals. The owner approves each profiling-derived setting before freeze for its milestone. |
| Week 2 · Runtime | Implement the approved versioned contract after physical interoperability and profiling evidence are available. Add bounds, deadlines, status details, deduplication, retry, fallback and telemetry. | Implementer, with independent Reviewer and QA | Generated client/server compatibility, two-board success and failure traces, exact cutoff and payload checks, bounded overload, retry/dedup tests and one-outcome assertions. |
| Week 3 · Policies and calibration | Use the runtime and repeatable traces to implement B0–B5, the Jetson foreground stream and both separate fallback variants. Tune the estimator, B3, B4 and quality rule using calibration data. | Implementer for policies, Planner for comparison design, Reviewer and QA for parity and replay | Matched foreground releases and baseline traces, policy branch tests, B3 sweep, B4 guard evidence, approved and frozen policy/analysis configurations, and a held-out run manifest ready for execution. |
| Week 4 · Evaluation and delivery | Run frozen held-out comparisons, matched helper-only controls and fault replays after the previous exits. Assemble monitoring, figures, report and live or recorded demo. | Planner for evaluation, Implementer for demo/runtime, QA for reproduction, Orchestrator for handoff | Raw and derived evidence, scripts that reproduce tables and figures from saved runs, compact monitoring view, QA reproduction, review, report/presentation evidence and owner approval for release. |

For each milestone retain commands, configurations, revision, results, test outcomes and findings as they are produced. Record deviations and recovery attempts. Link the report and presentation back to the evidence run IDs.
