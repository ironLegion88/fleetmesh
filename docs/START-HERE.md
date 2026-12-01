# Start here

Read this page first. It is enough to start work on FleetMesh without a briefing: what the project is, where it stands, what may and may not change, and how work is done here. Details live in the linked documents; read [the repository map](repository-map.md) before searching the tree.

## What FleetMesh is

FleetMesh measures when offloading pretrained object detection from a constrained requester (a Raspberry Pi 5) to a more capable helper (a Jetson Orin Nano) pays off, and what that costs the helper's own periodic, deadline-bound foreground inference. The Pi replays COCO 2017 images and chooses local or remote YOLOX-Tiny inference under a deadline; the Jetson decides on its own whether to admit each borrowed request. The project is the ML Systems final project (Checkpoint 1): a two-board testbed, a unary gRPC runtime with a strict contract, six placement policies (B0 to B5) and two fallback variants, and a pre-registered, paired evaluation whose every number is recomputed from retained traces.

## Current state by block

The work is organised in blocks ([master plan](master-plan.md)); the older Week 1 to Week 4 labels map onto them ([label mapping](label-mapping.md)).

| Block | State |
| --- | --- |
| A Foundations and measurement | Done. Testbed, clocks, artifacts, CPU and CUDA profiles, load pilot, constrained link, paired foreground trials. |
| B Runtime | Done. Contract, helper admission, requester state machine, fault tools, trace checker; 31 of 31 acceptance scenarios on the boards. |
| C Policies and evaluation method | Done. B0 to B5, variants, guards, harness, split, scoring, analysis rules, reproduction tool. |
| D Policy evaluation | D1 calibration and D2 held-out baseline done ([results](week3-heldout-results.md), [diagnosis](week3-findings-diagnosis.md)); D2 carries a cold-start caveat. Next: D0 instrumentation, D3 warm-started baseline, D4 breadth and stress experiments, D5 failure points and mitigations ([design outline](experiments/breadth-experiments-design.md)). |
| E Models, quality and workload realism | Planned. |
| F Single-pair extensions | Planned: Wi-Fi (access point), AP-less link (peer-to-peer, later), TensorRT, MAXN, stricter COCO scoring, thermal correlation. |
| G Evidence, reproducibility, documentation | In progress; the complete name refactor is the very last item. |
| H Deliverables | Parked: the report and deck are folded only on request; the monitoring view is on hold until everything else is done. |
| I Beyond Checkpoint 1 | Recorded, not scheduled. |

Headline so far (MEASURED, one hardware pair, 8 offers/s, 250 ms deadline, wired link): local-only B0 had the highest timely-useful rate; every borrowing policy cost the foreground tail and slack; the foreground never missed a job; foreground-informed B4 kept the tail close to B0 by borrowing little. Where borrowing starts to pay, and where lending starts to cause real misses, has not been found yet: that is the purpose of D3 to D5.

## Direction

Next on the boards is the warm-started baseline (D3), after the instrumentation it needs (D0). Then the breadth and stress experiments (D4): vary offered load, requester deadline down to about 40 ms, network condition (shaped links, Wi-Fi; AP-less peer links come later as F.6) and foreground intensity, find where each policy starts to hurt the requester or the lender, how and by how much, and test in D5 whether it can be avoided, including a borrower without a fallback. Quality comes first; there is no deadline. Do not start a board run, a report or deck fold, or the monitoring view without explicit approval.

## Frozen, and what needs approval

**Frozen** (change nothing; a change after the first arm of a frozen design is post hoc and kept apart): the held-out design rev 3 and its digests ([freeze](week3-heldout-freeze.md) section 14), the scoring rule, the calibration and held-out split, the runtime profile bytes, the policy files, the clock model and acceptance criteria, the cross-provider tolerance and provider pins, and every recorded result, exclusion and verdict. The two B5 retry-gate cells (`e4-una-B5`, `e4-tmo-B5`) stay excluded (decision of 2026-11-30); no third attempt of them runs.

**Needs the maintainer's explicit approval before it happens:** every board session; every sudo action; any setting derived from profiling before it is frozen; every new frozen design (D3, each D4 phase, D5) and any change to one; any third attempt of an arm; any checker, expectation or contract change; new artifacts, packages or datasets; merging into `main`, force-pushing, deleting remote branches, or anything else hard to undo; the report and deck fold; starting the monitoring view; renames. Ask one question at a time, with a recommendation, its tradeoff, an alternative and the evidence; silence is not approval.

## Conventions

### Git and pull requests

- Track each feature or fix as a GitHub issue first (`gh issue create`) unless it is trivial. `gh issue view` needs `--json` in this repository.
- This repository has no `develop` branch. Branch off `main`: `feat/<issue#>-<topic>`, `fix/<issue#>-<topic>`, `docs/...`, `chore/...`.
- Never commit to `main` directly and never merge locally into it. Push the branch and open a pull request into `main` with `gh pr create`; reference the issue with `Closes #N`.
- Merge on GitHub with a merge commit only (`gh pr merge --merge --delete-branch`), never squash or rebase, and only after explicit approval.
- History is never rewritten.

### Commits, pull requests and issues

- Conventional Commits: `type(scope): subject` (for example `feat(policy): ...`, `fix(checker): ...`, `docs: ...`), subject at most 50 characters.
- One blank line, then a body only if it adds something the subject does not: a bulleted list, one unwrapped line per bullet, no prose paragraphs.
- Fine-grained commits: split by component or concern, and by hunk within a file when it splits cleanly. Each commit is coherent and passes the tests on its own.
- **Voice.** Commits, merge commits, pull requests and issues are written as the project's maintainer would write them: what changed and why, from the project's and the code's point of view. Never narrate who asked, who reviewed, which agent or session produced the work, or how it was produced. No AI attribution trailers or "generated with" lines.
- Documentation follows the same voice: it describes the system, the evidence and the plan; decisions are recorded as decisions with their date and rationale.

### Working conventions

Further working conventions (how work is divided, how deliverables are checked and handed on, how contexts and outputs are kept small) are in [AGENTS.md](../AGENTS.md). The rules in this page take precedence where the two differ.

### Boards

- Management access uses the permanent ssh aliases `fm-jetson` (USB-C route to the Jetson) and `fm-pi` (through the Jetson over the direct link). The `-wifi` fallback aliases are used only after the maintainer is told, and the alias used is recorded. Never create, remove or overwrite an alias; record the `~/.ssh/config` digest before and after a session.
- On the Windows workstation, use the Windows OpenSSH client (PowerShell); the Git Bash ssh client does not hold the key.
- **Sudo.** Privileged commands on the boards are run only by the maintainer or with the maintainer's explicit approval, are logged, and are never run by sub-processes. Each one is for an approved action or a documented runbook step, and each is appended to the private log `runs/sudo-actions-log.md` (UTC time, board, command without any password, reason, outcome).
- **Clocks.** Pre-steps check clocks and never change them: the Jetson has no battery clock, the Pi follows the Jetson through chrony, and the Pi to Jetson wall offset must be under 1 s. The direct link does not come up by itself after a reboot, and neither does the date: after a reboot, setting the date and running `chronyc makestep` are privileged recovery steps, permitted only with the maintainer's approval and logged in the sudo log; the preflight is repeated afterwards.
- **Passwords are never written to any file.** Board addresses, user names and keys never appear in tracked files, commit messages, issues or pull requests; they live only in the private deployment records under `runs/` and in ignored local environment files.

### Evidence labels

| Label | Meaning |
| --- | --- |
| MEASURED | From the physical boards, with a run ID |
| SIMULATED | From the fleet simulation; never a measurement |
| IMPLEMENTED | Built and tested, not a board result |
| PLANNED | Not done yet |
| DERIVED, ESTIMATE, HYPOTHESIS | Computed from MEASURED values; a cross-host comparison within the clock bound; a plausible, untested cause |
| PROTOTYPE | The simplified demo, not the tested runtime |
| OWNER, MEASURED-before-freeze, PRE-DECLARED, OPEN | Freeze labels (see the freeze document, section 1) |
| post hoc | Chosen after seeing the data; never replaces the pre-declared analysis |

Workstation runs with the fake-service model are "harness exercised, not a result". Every claim points to a run ID; failed attempts are kept; each attempt gets a new run directory.

### Frozen means frozen

A frozen design folder is never overwritten (a changed answer makes a new folder; reproduce in a `-repro-` copy made in a flat copy outside `runs/`: `run_layout flatview`, see [evidence layout](evidence-layout.md)). Analysis choices made after seeing data are labelled post hoc and never replace the frozen analysis. Exclusions never depend on a performance metric.

## Keeping the plan current

- Update a stale document in the same pull request as the change that made it stale.
- When a block or an experiment closes, run the freshness checklist: [repository map](repository-map.md), the status table in the [master plan](master-plan.md), the current state on this page, the rules in [AGENTS.md](../AGENTS.md), the [label mapping](label-mapping.md), the [archive guide](archive/README.md), the [evidence layout](evidence-layout.md) with `runs/INDEX.md` regenerated and `python -m fleetmesh.run_layout lint` clean, and the workspace map.
- Stamp each of them "last verified" with the date and the head revision.
- Open an issue for any stale statement that cannot be fixed at once.
- Never leave "not run" or "planned" text standing after the work has run.

Last verified: 2026-11-30 against `main` at `3855223`.

## Running the tests and tools

```sh
python -m pip install -r requirements-cpu.txt   # Python 3.10 to 3.13
python -m pip install -e .                      # also builds the gRPC stubs from src/inference.proto
python -m unittest discover tests               # workstation unit tests
python -m fleetmesh.acceptance workstation      # runtime acceptance on loopback (writes runs/runtime/workstation/)
python -m fleetmesh.policy_runs workstation     # policy harness on loopback, fake service (writes runs/policies/harness/)
python -m fleetmesh.reproduce                   # recompute Block A and B headline numbers from runs/ (writes runs/reproduction/)
python -m fleetmesh.heldout_report --help       # read-only held-out analysis
python -m fleetmesh.policy_check --help         # trace invariants
```

Quote a test count only from a fresh run. Before changing `profiling.py` or `profile_summary.py`, run `reproduce` against the evidence: both read Week 1 traces from helper revision `c0c22b3`, and the reproduction depends on them.

## Where evidence lives

- `runs/` (ignored by Git, private): one directory per run ID, never edited after the fact, grouped by purpose (`foundations/`, `runtime/`, `policies/`, `reproduction/`, ...; see [evidence layout](evidence-layout.md)). Frozen design folders, plans, deployments, analysis outputs, run notes and logs are there too; `runs/INDEX.md` lists every entry and where it is cited. A fresh clone cannot rebuild the frozen design from the repository alone.
- Public documents cite run IDs; the [evidence families and what they prove](label-mapping.md#run-id-prefixes) are listed in the label mapping.
- Run IDs are immutable; only their group folder may change, through a recorded layout migration. Find a run with `python -m fleetmesh.run_layout locate <run ID>`. New runs use block names and are placed in their group by the drivers.
- Model weights and dataset images stay outside Git; pinned manifests and checksums are in `manifests/`.

## Parked and on hold

The report and deck fold (only on request; they live on the unmerged `feat/presentation` branch, which predates the board results); the monitoring view of the real runtime (after everything else); Block I directions (including peer-to-peer topologies without access points; the single-pair AP-less link is F.6, later than the Wi-Fi level); the complete name refactor (last).

## Reading order

1. This page, then [the master plan](master-plan.md).
2. [Specification](checkpoint-1/specification.md), then [architecture and contracts](checkpoint-1/architecture-and-contracts.md) for the system.
3. [Held-out freeze](week3-heldout-freeze.md), [held-out results](week3-heldout-results.md) and [diagnosis](week3-findings-diagnosis.md) for the current evidence.
4. [Decisions and talking points](decisions-and-talking-points.md) for why things are as they are.
5. [Breadth and stress design outline](experiments/breadth-experiments-design.md) for what comes next.
6. [Label mapping](label-mapping.md), [the archive guide](archive/README.md) and [evidence layout](evidence-layout.md) when a week-prefixed name or an old `runs/` path needs decoding.
