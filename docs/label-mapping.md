# Label mapping: weeks, experiments and names to blocks

The project's planning structure changed on 2026-11-30 from four weeks to the blocks of the [master plan](master-plan.md). This page maps every old label to a block and says which names may never change. Run IDs are immutable evidence identifiers: they keep their week prefixes for good. New runs use block names.

**How to read a week prefix.** Every "week" ran between 26 and 29 Nov 2026. A `week1-`, `week2-` or `week3-` prefix names the tool or milestone family that produced a run, not the calendar week. For example, `week2-workstation-*-20261129T*` are runtime acceptance reruns made on 29 Nov during policy work, and `week3-workstation-*-20261127T*` ran before any policy board stage. Read the timestamp for when, and the prefix for which tool.

## Milestones to blocks

| Old label | Block | Notes |
| --- | --- | --- |
| Week 1 · Setup and profiling | A Foundations and measurement | Testbed, clocks, artifacts, warm CPU and CUDA profiles, load pilot and sweep, constrained link, paired foreground trials |
| Week 2 · Runtime | B Runtime | Contract, admission, requester state machine, telemetry, checker, fault tools, acceptance on the boards |
| Week 3 · Policies and calibration (implementation) | C Policies and evaluation method | Policies, guards, foreground process, variants, harness, split, scoring, analysis rules |
| Week 3 calibration board run | D1 calibration | `week3-board-885595b-20261129T041620Z` |
| Week 3 held-out and fault runs (the plan's Week 4 evaluation) | D2 held-out baseline | `week3-board-458fa0f-20261129T125002Z`; "Week 4" was never used as a label for work done |
| Week 4 · Evaluation and delivery | D3 to D5, G, H | Evaluation continues in D; reproduction and evidence in G; report, deck, demo and monitoring view in H |
| "E3b warm-started baseline" (planning notes) | D3 | |
| Time-permitting extensions | F, and D5 for policy variants | Wi-Fi F.1 (with the D4 Wi-Fi level), AP-less peer link F.6 (after F.1; later level of the D4 link factor), TensorRT F.2, stricter COCO F.4; more sophisticated reservation and queue-depth polling are D5 mitigation candidates |
| Checkpoints 2 to 4 (private archive) | I | Directions beyond Checkpoint 1 |
| Peer-to-peer topologies without infrastructure access points (decision of 2026-11-30) | F.6 (single pair); I (many nodes; archive document 11, section 5) | Not a Week label; new on 2026-11-30 |

## Checkpoint 1 experiments to blocks

| Experiment (plan) | Where it was run | Where it continues |
| --- | --- | --- |
| Experiment E1, feasibility and cost | A | D4 Phase 0 (capacity per condition), F.1 (Wi-Fi), F.6 (AP-less link, later) |
| Experiment E2, foreground interference | A (paired trials); every D1 and D2 arm has its own helper-only control | D3 to D5 (controls in every comparison) |
| Experiment E3, policy comparison | D1, D2 (load, deadline and network not varied) | D3, D4 |
| Experiment E4, fault and stress | B (31 scenarios), D2 (policy-level fault arms, contract cases) | D5 |

## Documents

| Document | Block | Rename at the final refactor (G.9)? |
| --- | --- | --- |
| `docs/testbed-setup.md`, `docs/performance-profiling.md` | A | No (topic names). `performance-profiling.md` is named inside `src/reproduce.py`; keep the path |
| `docs/runtime-acceptance.md` (title "Runtime acceptance (Week 2)") | B | Title only |
| `docs/policy-evaluation.md` (title "Policy evaluation (Week 3)") | C | Title only |
| `docs/reproducibility.md` | C, G | No |
| `docs/evidence-layout.md` | G | No |
| `docs/week3-board-runbook.md` | D1, executed runbook | Indexed in the archive; may move at G.9 if no frozen record cites the path |
| `docs/week3-board-results.md` | D1 | Possible, with link updates |
| `docs/week3-heldout-freeze.md` | D2, frozen | **Never move.** Its path is written into the frozen design folders (README, derivation, and the `manifest-*.json` files, all part of the digest set) |
| `docs/week3-heldout-implementer-tasks.md` | D2, executed task list | **Never move.** Its path is written into the frozen rev 3 design README. Indexed in the archive by pointer |
| `docs/week3-heldout-runbook.md` | D2, executed runbook | Indexed in the archive; template for later runbooks |
| `docs/week3-heldout-results.md`, `docs/week3-findings-diagnosis.md` | D2 | Possible, with link updates |
| `docs/decisions-and-talking-points.md` (headings "Week 2 (27 Nov)", "Week 3 talking points" and others) | all | Headings only; the file name is in `src/reproduce.py` |
| `docs/checkpoint-1/*` | specification and plan of record | No. The plan's milestone table is replaced by a pointer to the master plan; the original is copied into the archive |
| `docs/checkpoint-1/architecture-and-contracts.md` heading "Week 3 policy details" | C | Heading at G.9, after checking inbound anchor links |

## Configuration and fixtures

| Name | Block | Rule |
| --- | --- | --- |
| `configs/week2-test-profile.template.json` | B | Loaded by path in `tests/test_runtime_config.py`; rename only at G.9 together with the test |
| `configs/week3-policy.template.json` | C | Loaded by `tests/test_policy_config.py`; as above |
| `configs/week3-board-plan.template.json` | C, D | Loaded by `tests/test_policy_boards.py`; private plans are named `week3-board-plan.json` and are never renamed |
| `tests/fixtures/week3-annotations.json` | C | Used by `tests/test_evaluation.py`; as above |
| Runtime profile label `test-provisional` | B, D2 | Never changed: the held-out design froze the profile bytes (OQ11) |

## Run ID prefixes

All prefixes below are permanent. Counts are of entries under `runs/` on 2026-11-30. Since 2026-11-30 each family lives in a group folder of `runs/` ([evidence layout](evidence-layout.md)); the run IDs did not change.

| Prefix family | Block | Group under `runs/` | What it holds |
| --- | --- | --- | --- |
| `board-bootstrap-*`, `board-rounding-*`, `workstation-layout-*`, `workstation-profile-*`, `workstation-rounding-*`, `profile-*`, `upstream-asset-verification` | A | `foundations/bringup/` | Bring-up, rounding diagnostic, provenance |
| `workstation-qa-*`, `workstation-smoke-*` | A | `foundations/qa/` | Early independent QA and smoke runs |
| `week1-tenda-*`, `week1-direct-*`, `week1-preflight-*` | A | `foundations/link/` | Matched smoke (S1), direct-link commissioning |
| `week1-clock-*` | A | `foundations/clock/` | Clock qualification |
| `week1-cpu-warm-*`, `week1-jetson-accel-*`, `week1-smoke-xprov-*` | A | `foundations/profiles/` | Warm CPU and CUDA profiles, cross-provider smoke |
| `week1-load-*`, `week1-constrained-*`, `week1-paired-*` | A | `foundations/load/` | Load pilot and sweep, constrained link, paired foreground trials (their shared README text saying nothing touched a board is stale; see the private errata index) |
| `week2-s0-*`, `week2-t0b-package`, `week2-p3-*` | B | `runtime/method/` | Spike, package record, review mutants |
| `week2-plan-draft`, `week2-t*-unittest.txt` | B | `designs/`, `logs/` | Plan record, unit-test logs |
| `week2-workstation-*` (25) | B | `runtime/workstation/` | Loopback acceptance runs, including reruns made on 29 Nov |
| `week2-standin-*` | B | `runtime/standin/` | Stand-ins |
| `week2-board-*`, `week2-direct-*` | B | `runtime/boards/` | Early and failed board attempts, the passing board acceptance runs |
| `week3-workstation-*` (10) | C | `policies/harness/` | Harness exercised, not results |
| `week3-standin-placeho-*` | C | `policies/calibration/` | Stand-ins of the calibration plan; not results |
| `week3-standin-sssssss-*` | C | `policies/heldout/` | Stand-ins of the frozen held-out design; not results |
| `week3-plan-draft` | C | `designs/` | Plan record |
| `week3-board-plan-*`, `week3-calibration-split-*`, `week3-board-deploy-*` | C, D1 | `policies/calibration/` | Plan, split, deployment |
| `week3-board-885595b-*` | D1 | `policies/calibration/` | Calibration session, aborted and invalid attempts kept |
| `week3-par-rule-check-*` | D1, D2 | `policies/calibration/` | Read-only rule validation |
| `week3-heldout-design-*` (rev 1 to 3 and a `-repro-` copy) | D2 | `policies/heldout/` | Frozen design folders |
| `week3-heldout-data-*`, `week3-heldout-plan-*`, `week3-heldout-deploy-*`, `week3-heldout-standin-*` | D2 | `policies/heldout/` | Held-out preparation and gates |
| `week3-heldout-manifest-draft` | C | `designs/` | Draft manifest, never approved |
| `week3-board-458fa0f-20261129T125002Z` | D2 | `policies/heldout/` | The held-out and fault session (its README status "failed (exit 1)" means two fault arms failed twice; every experiment-E3 pair is complete) |
| `week3-heldout-analysis-*` | D2 | `policies/heldout/` | Read-only analysis |
| `reproduce-*` | C, G | `reproduction/` | Reproduction outputs (all predate D1 and D2) |
| `sudo-actions-log.md` | process | root | Private sudo log |
| Run notes, consoles and logs | process | `notes/`, `logs/` | Private records |
| `venv-*` | process | replaced by `_env/venv-main` | Environments, not evidence |

**New runs** use block names: `<item>-<layer>-<revision>-<UTC>` for sessions (for example `d3-board-<rev>-<UTC>`, `d4p1-board-<rev>-<UTC>`, `d4p0-standin-<rev>-<UTC>`), and `<item>-design-<UTC>`, `<item>-plan-<UTC>`, `<item>-deploy-<rev>-<UTC>`, `<item>-analysis-<UTC>` for the rest. Inside a ladder session, arm names carry the ladder and level, for example `load-r16-b2-B5`, `rdl-100-b1-B1`, `fgdl-60-b3-B4`, `link-20m-b1-B2-ctl2`. The drivers get a run-name prefix option (D0.12) for this; their current defaults stay unchanged because the tests rely on them. A new run is placed in the group that `runs/_layout.json` gives for its prefix, for example `d3-` in `policies/heldout-repeats/` and `d4p1-` in `policies/breadth/phase1/`; see [evidence layout](evidence-layout.md).

## Names that must not be renamed

| Name | Where | Why |
| --- | --- | --- |
| Every run directory name | `runs/` | Cited by about 180 run-ID references in the docs, written into `run_start` records inside traces, hard-coded in `src/reproduce.py` (`IDS`, 14 IDs), recorded in frozen design digests, in merged pull requests and in the presentation data. Renaming would orphan the evidence. Grouping changes only the parent folder, through a recorded layout migration; `fleetmesh.run_layout` finds a run by its ID. |
| Wire run IDs | traces | Derived from run names and recorded by both nodes |
| `week2_contract_cases` key | the frozen `e4-design.json` (sha256 `524f10e3...`), `src/heldout_plan.py`, `tests/heldout_fixture.py` | Part of the frozen design; `heldout_plan check` compares the plan with it |
| `"split": "week3-calibration"`, `"split": "week3-heldout"` | `src/evaluation.py`, `src/heldout_dataset.py`, recorded manifests | Inside recorded manifests whose digests the runs hold (held-out manifest `9f8c661d...`) |
| `"split": "week1-smoke"` and seed string `fleetmesh-week1-smoke-v1` | `manifests/coco-val2017-smoke.json` | Part of the pinned smoke manifest and its digest, which the boards recorded |
| Run-directory prefixes written by the drivers: `week2-workstation`, `week2-standin`, `week2-direct` (`acceptance.py`), `week3-standin`, `week3-board` (`policy_boards.py`), `week3-workstation` (`policy_runs.py`) | src | Tests glob these prefixes and runbooks show them; new runs get block names through a prefix option, not by changing the defaults |
| `reproduce.py` lookups: `IDS`, `startswith("week1-paired")`, the `week2` report section | `src/reproduce.py`, `tests/test_reproduce.py` | They locate the evidence; the section name is part of `reproduction.json` |
| Doc paths named in code: `docs/performance-profiling.md`, `docs/decisions-and-talking-points.md` | `src/reproduce.py` | Quoted figures are attributed to these paths |
| `docs/week3-heldout-freeze.md`, `docs/week3-heldout-implementer-tasks.md` | paths | Written into the frozen private design folders; the files stay at these paths for good. The frozen design folders cite `docs/week3-heldout-implementer-tasks.md` by path (rev 3 README), so it can never move |
| `make-design.py` (and `derive.py`) inside each `runs/week3-heldout-design-*` folder | frozen design folders | Part of the digest set (rev 3 `make-design.py` sha256 `38739685...`); never edited, renamed or rerun in place: reproduce in a `-repro-` copy |
| Commit subjects with week labels | history | History is not rewritten |
| Heading anchors with inbound links (for example `performance-profiling.md#clock-bound-options-and-decision`) | docs | Check inbound links before renaming any heading |

## Safe to reword now, or at the final refactor

Module docstrings and comments that say "Week 1", "Week 2" or "Week 3" (about 35 modules), CLI help strings (`--policy-config` "Week 3 policy settings JSON", `--config` "Week 2 runtime profile"), document titles and headings. Rewording a docstring or help string changes no behaviour; batch these into the final refactor (G.9) unless a stale statement is wrong, in which case fix it now (see the stale-statement list).

## Name collisions to watch

Block letters reuse letters that already mean other things. Write "Block X" in prose and use the forms below.

| Written as | Means | Not to be confused with |
| --- | --- | --- |
| B0 to B5 | Policies | Block B; calibration stages B-0 to B-4 (hyphen); B01 (Week 2 regression scenario) |
| B-0 to B-4 | Calibration and held-out driver stages: B-0 preflight and the Week 2 regression scenario `B01`; **B-2 guard check** (the B4 and B0 arms, each with its control, and the B4 stale arm, to confirm the foreground guard behaves as derived); B-2S the labelled B4 sensitivity pair (ONNX-only foreground estimate); B-3 the B3 allowance sweep; B-1 the smoke arms of every policy and variant; B-4 the reversed repeat of B-2 and B-3. Defined in the [calibration runbook](week3-board-runbook.md) | Policies |
| A100, A200, A400 (B3-A200) | B3 allowance arms | Block A |
| C1, C2, C4 | Calibration steps (allowance grid, guard check, quality table) | Block C |
| D0 to D5 | Block D items | Defects D1 to D5 in `week3-heldout-implementer-tasks.md`; DIAG class D (deadline-boundary race); numbered decisions in working notes |
| experiment E1 to E4 | The Checkpoint 1 plan's experiments | Block E items E.1 to E.3; the B3 and B4 borrowed-service estimates written "E3" and "E4" in the freeze (57 ms) |
| E.1 to E.3 | Block E items | as above |
| F0 to F22 | Week 2 acceptance scenarios | Block F items F.1 to F.6 |
| G0 to G7 | Held-out session gates | Block G items G.1 to G.9 |
| H-M1, H-H1 | Held-out stage names (held-out MAIN and HEAVY blocks) | Block H; the HEAVY condition |
| OD1 to OD5, OQ1 to OQ11 | Design decisions and open questions of the held-out design | |
| P0 to P5, VS, VP1 to VP3 | Workstation policy scenarios | Phase 0 to Phase 3 of D4 (always written "Phase 1") |
| S1 to S10 | Specification requirements | |
| T0 to T12 | Held-out implementer tasks | |
