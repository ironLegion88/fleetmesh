# Archive: superseded planning material

This folder keeps the planning material of the week-based structure that the [master plan](../master-plan.md) replaced on 2026-11-30. Nothing here is current guidance: read it to understand how a piece of evidence came about, not to decide what to do next. Evidence never moves here and is never deleted; run directories keep their original names under `runs/`, grouped by purpose since 2026-11-30 (see [Where old runs live now](#where-old-runs-live-now)).

## What is here, and what is only pointed to

| Item | Form | Block | Why it is superseded | Current source |
| --- | --- | --- | --- | --- |
| [Checkpoint 1 weekly milestones](checkpoint-1-weekly-milestones.md) | Copy of the "Ownership and milestones" section of the Checkpoint 1 plan as at `ec2a6eb`; the plan keeps a pointer in its place | all | The four-week structure is replaced by blocks; the work it lists is done or continues in D to H | [Master plan](../master-plan.md) |
| [Calibration board runbook](../week3-board-runbook.md) | Pointer (stays in place) | D1 | Executed on 29 Nov; its "nothing is frozen (OD4 is open)" was true at the time | [Board results](../week3-board-results.md) |
| [Held-out implementer tasks](../week3-heldout-implementer-tasks.md) | Pointer (stays in place for good: the frozen design folder cites its path) | D2 | Executed; tasks T0 to T12 and gates G0 to G7 are done. Its defect IDs D1 to D5 are not the Block D items | [Held-out results](../week3-heldout-results.md) |
| [Held-out session runbook](../week3-heldout-runbook.md) | Pointer (stays in place) | D2 | Executed; the template for the D3 to D5 runbooks | Per-phase runbooks under D |
| Board stage and "not run" sections of [policy evaluation](../policy-evaluation.md) | Pointer | C | Written before the board runs; corrected in place | [Board results](../week3-board-results.md), [held-out results](../week3-heldout-results.md) |
| [Week 2 plan draft](week2-plan-draft.md) and [Week 3 plan draft](week3-plan-draft.md) | Copies of `runs/designs/week2-plan-draft/plan.md` and `runs/designs/week3-plan-draft/plan.md` as at `ec2a6eb`, checked to hold no access details | B, C | Working plans in the drafting voice; their decisions are recorded in the architecture runtime details, policy evaluation, the freeze and the decision log | Those documents |
| Frozen held-out design folders, rev 1 to 3 | Private pointer: `runs/policies/heldout/week3-heldout-design-*` | D2 | Not superseded: frozen evidence, listed here because their file names carry the week prefix | [Freeze](../week3-heldout-freeze.md) section 14 |

Rules for this folder:

- A copied document starts with a header naming its source path and commit and the document that supersedes it; its body is not edited.
- A document that frozen records cite by path (the held-out freeze and the held-out implementer tasks) never moves. Executed runbooks stay at their paths too; links from current documents point to the current source.
- Private material is copied only after a check that it holds no board addresses, user names, keys or passwords; anything else is referenced by path and stays out of the repository.

## Reading week-prefixed names

- A `week1-`, `week2-` or `week3-` prefix on a run ID, document or configuration template names the tool or milestone family that produced it. All four "weeks" ran between 26 and 29 Nov 2026; the UTC timestamp in a run ID says when.
- Week 1 is Block A, Week 2 is Block B, the Week 3 implementation is Block C, the Week 3 calibration run is D1, and the Week 3 held-out and fault runs are D2. "Week 4" was a planned label and was never used for work that ran.
- Run IDs, recorded split strings, the `week2_contract_cases` key of the frozen fault design and the driver prefixes are permanent; the [label mapping](../label-mapping.md) lists every one and why.
- Inside `week3-heldout-implementer-tasks.md`, D1 to D5 are defects found while planning, not Block D items; inside `week3-findings-diagnosis.md`, "class D" is the deadline-boundary race.

## Where old runs live now

On 2026-11-30 the flat `runs/` folder was grouped by purpose ([evidence layout](../evidence-layout.md)). Run IDs did not change: only the parent folder did. A path written as `runs/<run ID>/...` in an older document, commit, pull request, report or recorded file means `runs/<group>/<run ID>/...` with the group below.

| Old flat entries (prefix or name) | Block | Now under `runs/` | Entries |
| --- | --- | --- | --- |
| `board-bootstrap-*`, `board-rounding-*`, `upstream-asset-verification`, `profile-draft`, `profile-remediation`, `workstation-layout-*`, `workstation-profile-*`, `workstation-rounding-*` | A | `foundations/bringup/` | 11 |
| `workstation-qa-*`, `workstation-smoke-*` | A | `foundations/qa/` | 12 |
| `week1-tenda-*` (including `week1-tenda-qa-*`), `week1-direct-*`, `week1-preflight-*` | A | `foundations/link/` | 9 |
| `week1-clock-*` | A | `foundations/clock/` | 2 |
| `week1-cpu-warm-*` (including `-prep` and `-driver`), `week1-jetson-accel-*`, `week1-smoke-xprov-*` | A | `foundations/profiles/` | 10 |
| `week1-load-*` (including `week1-load-driver`), `week1-constrained-*`, `week1-paired-*` | A | `foundations/load/` | 7 |
| `week2-s0-*`, `week2-t0b-package`, `week2-p3-mutants` | B | `runtime/method/` | 3 |
| `week2-workstation-*` | B | `runtime/workstation/` | 25 |
| `week2-standin-*` and the stand-in deployment they used | B | `runtime/standin/` | 3 |
| `week2-board-*`, `week2-direct-*` | B | `runtime/boards/` | 9 |
| `week3-workstation-*` | C | `policies/harness/` | 10 |
| `week3-board-plan-*`, `week3-calibration-split-*`, `week3-board-deploy-*`, `week3-board-885595b-*`, `week3-par-rule-check-*`, `week3-standin-placeho-*` | C, D1 | `policies/calibration/` | 14 |
| `week3-heldout-design-*` (rev 1 to 3 and the `-repro-` copy), `week3-heldout-data-*`, `week3-heldout-plan-*`, `week3-heldout-deploy-*`, `week3-heldout-standin-*`, `week3-heldout-analysis-*`, `week3-board-458fa0f-*`, `week3-standin-sssssss-*` | D2 | `policies/heldout/` | 17 |
| `week2-plan-draft`, `week3-plan-draft`, `week3-heldout-manifest-draft`, and the private plan and document drafts | plan | `designs/` | 6 |
| `reproduce-*` | C, G | `reproduction/` | 4 |
| Console, unit-test, gate and environment logs (`*-console*.txt`, `*.log`, `week2-t*-unittest.txt`) | process | `logs/` | 27 |
| Hand-written run notes | process | `notes/` | 2 |
| `sudo-actions-log.md` | process | stays at the root | 1 |
| `venv-board-prep`, `venv-heldout-prep` | tooling | not moved; replaced by `_env/venv-main` and deleted | 2 |

Finding any old reference:

- `python -m fleetmesh.run_layout locate <run ID>` prints the current path, and `runs/INDEX.md` lists every entry with the files that cite it.
- The tools map an old flat path given on the command line and print the mapping. Paths recorded inside evidence (clock windows, `state.json`, deployment files) are mapped when they are read, and never edited.
- The migration's manifest and journal are in `runs/_migrations/<UTC>-layout/`.
