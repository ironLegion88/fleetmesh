# Held-out (E3) and fault (E4) runs: implementer tasks

Ordered work for the Implementer to turn the [frozen design](week3-heldout-freeze.md) into a board session. The design values, arm order, offered traces and per-arm policy digests are in the private folder `runs/week3-heldout-design-20261129T093033Z/` (rev 2, applied reviewer findings, before any held-out data; the rev 1 folder is kept unchanged); the tasks build tools around them and never change them. Sizes: S (under 2 hours), M (half a day), L (a day or more), for one Implementer with tests.

## 0. Rules

- Branch `feat/3-heldout-and-fault-runs` only. Fine-grained Conventional Commits (`type(scope): subject`, at most 50 characters, a bullet body without hard wrapping, no co-author or AI trailer), pushed to `origin`. Never commit to `main`, never open or merge a pull request without an instruction.
- No frozen value, policy rule, guard, trace rule or expectation changes. The only checker change is T7, exactly as defined in section 11.4 of the freeze doc. If something in the design cannot be built as written, stop at gate G6.
- Workstation only until gates G1 to G3 pass. Board addresses, users, keys and passwords stay in private files under `runs/`.
- Each new module or doc updates `docs/repository-map.md` in the same commit. After each task: `python -m unittest discover tests`.
- **G0 hold.** The T2 held-out image fetch and the T3 plan step wait for the Orchestrator's explicit "G0 open", so no design decision is made after held-out images exist on disk. Any change after the first held-out arm is labelled post hoc.
- Never rerun `make-design.py` inside the frozen design folder. To reproduce it, copy the folder to a new `runs/week3-heldout-design-repro-<UTC>/` and compare `digests.txt` there.

## 1. Defects and limitations found while planning (recorded, not fixed)

| ID | Where | Finding | Fixed by |
| --- | --- | --- | --- |
| D1 | `acceptance.schedule_bytes` | Keeps only observations with ID at most 3 (falling back to all only if none) and cycles `i mod len`. With the probe images present every requester schedule uses images 1 to 3, so a held-out image would never be offered; with 300 images and 240 offers the last 60 would never be used either. | T1 |
| D2 | `evaluation.build_manifest` | Fixed `POLICIES` B0 to B5: no B3 allowance arms or B4-onnx arm; the output is labelled draft even with a complete design. | T10 |
| D3 | `policy_runs.run_arm`, `policy_boards.assemble` | `summarize_requester` is called without scoring, so no arm reports timely useful; `assemble` builds rows only for B-3 sweep pairs. | T9 |
| D4 | `policy_boards` | One plan-level `policy` section: no per-condition policy (HEAVY FG_E 47) and no per-condition B4-onnx override; STALE4 and idle notes use the plan-level values only. | T3 |
| D5 | `policy_runs.ArmRun` | `--allow-fault-injection` reaches the helper only with the fake detector; policy arms cannot use the Pi fault proxy, helper fault plans, or helper and requester runtime overrides from a plan (`build_arm` writes empty overrides). The Week 2 acceptance driver has all of these. | T8 |
| D6 | `evaluation.pair` | `PAIR_FIELDS` compares `helper.link_condition`, but the helper `run_start` has no such field, so the check is vacuous (both sides `None`). | Note only (no design dependency) |
| D7 | `runs/venv-board-prep` | Editable install of the deleted worktree `fleetmesh-wt-policy-board`: `import fleetmesh` fails, so the calibration and held-out derivation scripts cannot rerun in it. | T0 |
| D8 | Calibration `derivation.md` (private) | Says 36 helper-only arms; there are 18 (n = 5377 is right). Values unchanged. | Recorded in the design folder |
| D9 | `policy_check.main` | Has no `--proxy` input, so proxy traces in policy arms would not be checked by the Week 2 rules. | T8 |

## 2. Tasks, in order

**T0 · Environment (S).** Reinstall `runs/venv-board-prep` (or a new venv) as an editable install of this branch, including the generated stubs. Copy the design folder to `runs/week3-heldout-design-repro-<UTC>/`, rerun `derive.py` and `make-design.py` there, and confirm every output digest equals the frozen `digests.txt`.

**T1 · Requester dataset separate from the probe and foreground dataset (M).** Add a deployment key `requester_dataset` (the held-out manifest path on the Pi, its SHA-256 and the count 300) beside the existing `dataset` (IDs 1 to 3: probes, warmup, foreground, the B01 regression). `schedule_bytes` takes an explicit observation sequence. The requester schedule of an arm is the block's `offers-block-<k>.json` sequence, with `jpeg_sha256` taken from the verified held-out manifest and `dataset_sha256` that manifest's digest. The foreground schedule keeps the calibration images 1 to 3 in the calibration cycle. Preflight: the Pi's held-out manifest digest equals the recorded digest, 300 entries, annotation digest `e8c7f790...`. The requester's `--dataset` is `requester_dataset` (the held-out manifest, not the probe manifest that `src/policy_runs.py` currently gives it); the probe manifest stays for the foreground, warmup and B01. After T2 and before B-0, record the sha256 of each block's schedule file (the three requester schedules). Tests: schedule contents, digest mismatch refused, foreground unchanged, the requester command line carries `requester_dataset`.

**T2 · Held-out fetch and deployment (M).** A tested workstation command (for example `evaluation heldout-dataset --ids heldout-ids.json --annotations <instances_val2017.json> --root <dir> --out <manifest>`) that reads only the 300 IDs, fetches each JPEG from the COCO 2017 validation source into a new `runs/week3-heldout-data-<UTC>/`, and refuses (does not drop) any image that fails the JPEG marker, the runtime profile's 2 MiB limit, the 4194304-pixel limit or the decoded width and height of its annotation. It writes a COCO-format manifest that `artifacts.observations` accepts (IDs, `val2017/<file_name>` paths, SHA-256, the annotation entry with its archive, as in `manifests/coco-val2017-smoke.json`) and records its digest. Deploy the images, the annotation file and the manifest to the Pi root and verify every digest there (`sha256sum`), with the logs kept in the data folder. The images are never opened by anything else before the run (no detector, no viewer, no scoring). T2 does not start until "G0 open".

**T3 · Conditions, held-out blocks and the plan (L).** Plan schema additions: `conditions` (MAIN and HEAVY, each with its foreground regime and policy overrides), an arm table (B3 allowances, B4-onnx with a per-condition override and its label), and a stage kind `heldout-block` with `condition` and `block`. Expansion follows `run-order.json` (pair order, control first in blocks 1 and 3), names arms `<cond>-b<k>-<arm>[-control]`, and writes `expect` with `offers` 240 and `foreground_jobs` 303 (MAIN) or 600 (HEAVY). `validate_plan` checks STALE4 against each condition's minimum gap, refuses unknown keys, and the idle-admission notes list each condition and B4 arm. T3 does not start until "G0 open". Write the plan with a generator in a new `runs/week3-heldout-plan-<UTC>/` and a `check-plan.py` that asserts, before any board run: every arm's policy bytes (the `ArmRun.stage` rule) hash to the `arm-policies.json` digest; the order equals `run-order.json`; every requester sequence equals its `offers-block-<k>.json`; the foreground offsets digest equals `heldout-design.json`; runtime profile `cd10adb8...`; scoring `18ee5ecc...`; plan `status` approved. Tests for expansion, names, overrides and the checks.

**T4 · One resumable session over the whole stage list (S).** Stage order B-0, H-M1, H-H1, H-M2, H-H2, E4, H-M3, H-H3. No deadline, cut-off or time-based skip: pass a `--budget-min` above the planning total (484 min), and resume any `paused-budget` or interrupted session where it stopped. `state.json` and the README record stage boundaries and, per block, whether every pair has an accepted outcome or an exclusion after its repeat.

**T5 · OD3 disruption checks per arm (M).** After each arm, the Pi `run_start` dataset digest and schedule digest and the Pi `offer` `observation_id` sequence must equal `offers-block-k` and the recorded schedule digest, or the arm is excluded. E4 arms compare `run_start` `runtime_config_sha256` with the case value in `e4-design.json` (`expected_runtime_config_sha256`: OVL and UNA differ from the frozen profile digest because their overrides change `config.json`), not with `cd10adb8...` alone. Read the Jetson power mode and both boot IDs before and after each arm; treat a change, any trace `run_end` outcome other than `completed`, a drain error, a control with borrowed activity or a checker failure as a failed or rejected attempt that repeats once as `-a1`. Reject an arm whose `run_start` policy, runtime, schedule or dataset digest differs from the frozen value. Reject an E3 arm whose helper or requester `run_start` has a `fault_plan_sha256`, whose foreground `limits.fault_injection_allowed` is not 0, or whose requester targets anything but the helper address. Tests.

**T6 · Regression stages (S).** B-0 runs `acceptance boards --only B01` as in calibration. E4-W uses the same regression mechanism with `--only F2,F3,F4,F13,F14,F22` (14 runs with the Week 2 board repeats). Confirm in a dry run that the deployment's runtime profile does not stop these scenarios; if it does, stop at G6.

**T7 · The par-nano withdrawal rule (M).** Implement `unobserved_send_rule: "withdrawn_after_local_win"` in `src/policy_check.py` exactly as in section 11.4 of the freeze doc (sets U and W, pass iff U is a subset of W, the `par_withdrawal` block in `check.json`, the not-applicable violation for any policy other than par-nano, refusal to combine with `unobserved_send` or `unobserved_send_max`), with the 16 unit tests listed there (the three added in rev 2: par-nano without the key still fails on the default 0, a withdrawn attempt-2 key, and a passing rule with an unrelated violation still failing the arm), plus the optional diagnostic of the time from the helper's send to the Pi's cancel per explained key. The driver writes the key only for the E4 arms named `*-par-nano-wr` and refuses at preflight a rule name the checker does not know. Commit and push before the deployment revision is cut (G1). Then run the read-only check over the four retained attempts (explained 33, 30, 20, 41; unexplained 0) into a new `runs/week3-par-rule-check-<UTC>/`, label it "rule validation, attempts stay excluded", and change nothing in the calibration run directory.

**T8 · E4 support in the policy driver (L).** Port from the Week 2 acceptance driver: the Pi fault proxy for a policy arm (`fleetmesh.fault_proxy` on the Pi with the case script, source bound to the Pi address, upstream the helper; the requester targets the proxy; the proxy trace fetched and checked, adding `--proxy` to `policy_check`), helper runtime overrides (`max_pending` 0), requester runtime overrides (`connect_timeout_ms` 100) and helper fault plans (`after_inference_delay` 250 ms on every offer, request IDs from `deterministic_request_id(wire run ID, schedule index)`, generated per attempt) with `--allow-fault-injection` only in the arms that need it. A stage kind `fault` that runs `e4-design.json`'s arms in order and merges each case's `expect_require` into `expect.json`. Workstation loopback scenarios for every case first (fake model). Tests.

**T9 · Scoring, summaries and figures (L).** A read-only analysis command (for example `evaluation heldout-report`) over the run directory, writing to a new `runs/week3-heldout-analysis-<UTC>/`: score each accepted arm with `scoring.json` and the pinned annotation file; summarize with scoring; pair every policy arm with its own control; per-block tables, then mean, min-max and n per (condition, arm); the figures and tables of section 10 of the freeze doc (key plot, p99 plot, slack chart, B3 sweep table, the within-block difference tables for items 4 and 5 with mean and min-max, never an absolute-range overlap and never the word "matches", the "offloading" table, exclusions, predicted against measured B4 admission); the E4 tables of section 11.6. Per-block provenance: every analysed arm carries the dataset, schedule and `offer` sequence match against `offers-block-k` (T5). Tests with fixture traces, including the denominator rules and an excluded pair.

**T10 · Manifest tool (S).** `build_manifest` takes an optional arm list from the design file (default B0 to B5) and labels the output approved when the design has no pending marker and `status: approved`. A test reproduces `run-order.json` exactly from the frozen design values.

**T11 · Workstation verification (M).** Unit tests; `python -m fleetmesh.acceptance workstation`; `python -m fleetmesh.policy_runs workstation`; a loopback stand-in of the whole stage list with the fake model and a short window, including the E4 proxy and fault-plan cases; `policy_runs boards --dry-run` on the real plan listing 130 policy-driver arms plus the regression stages and the idle notes for both conditions; `check-plan.py` passing.

**T12 · Runbook (S).** `docs/week3-heldout-runbook.md`: pre-steps (section 4 below), deployment, start and resume commands, what to expect, cleanup, and links to the freeze doc. Update `docs/repository-map.md` and point `docs/policy-evaluation.md` at the new docs.

**T13 · Board session (after G1 to G3).** S0 deployment and dataset verification, then the stages in order, then cleanup as in the calibration runbook (temporary rule and aliases removed, nothing left running, power mode and boot IDs checked). Then T9 and a QA reproduction.

## 3. Checks before the boards

1. `python -m unittest discover tests` passes at the deployment revision.
2. The T0 reproduction matches the frozen digests.
3. `check-plan.py` passes on the generated plan; the plan and deployment digests are recorded.
4. The stand-in of the full stage list passes; the board dry run lists the expected arms and notes.
5. The T7 rule and tests are on `origin`, and the deployment revision contains them.
6. The held-out manifest digest from T2 is recorded, and the Pi's copy verifies image by image.
7. The Reviewer has read the T1 to T12 diff (gate G1).

## 4. Board pre-steps

- **Clock check only, never a change.** The Jetson has no battery clock, so after a power cycle its wall clock can be far off; the Pi follows the Jetson through chrony. Read `chronyc tracking` on both boards (the Jetson reports the local reference `7F7F0101`, the Pi's reference names the Jetson), read both wall clocks back to back (`date +%s.%N`) and confirm the Pi minus Jetson offset is under 1 s and the Jetson date is plausible. If anything fails, stop at G2. Do not set, step or slew a clock, restart chrony or change NTP or firewall rules for NTP without the owner.
- Everything else follows the calibration procedure already used: both boards reachable, the direct link profile active (if it is down, stop at G2), the revision deployed with its stamp, the runtime profile and base policy staged byte-exact, the temporary helper-port rule and ssh aliases created with backups and removed afterwards, 25 W.

## 5. Gates where the Orchestrator must be asked

| Gate | When | What |
| --- | --- | --- |
| G0 | Before T2 fetches any held-out image and before T3 writes the plan; the Orchestrator's explicit "G0 open" is required | Confirm open questions OQ1 to OQ11 (freeze doc section 12) or change them; a change produces a new design folder |
| G1 | Before the deployment revision is cut | T0 to T12 done, tests and stand-in pass, `check-plan.py` passes, the par rule is pushed, the Reviewer has read the diff |
| G2 | Board pre-steps | Any clock check failure, link down, board unreachable, or anything that would need a clock, NTP or network change |
| G3 | Before B-0 | Held-out fetch anomalies (an image failing a check, a count other than 300) and the recorded dataset digest; deployment verification |
| G4 | Any stage | A preflight failure (exit 3) |
| G5 | During the session | An infrastructure halt (freeze doc section 9): unreachable board, boot ID or power mode change, a repeat that fails the clock rule again, wall offset of 1 s or more |
| G6 | Any time | Any deviation from the frozen design (a value, arm, order, case, rule or expectation), a third attempt of any arm, or a checker change beyond T7: owner decision |
| G7 | After the session | Before any result is written up: QA reproduction and the Reviewer; no pull request is opened or merged and nothing is merged into `main` without the owner |
