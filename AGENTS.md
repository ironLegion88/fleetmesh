# FleetMesh: agent guide

FleetMesh measures when offloading YOLOX-Tiny object detection from a Raspberry Pi 5 (requester) to a Jetson Orin Nano (helper) over wired Ethernet pays off, and what it costs the helper's own deadline-bound foreground inference.
The runtime is Python with a unary gRPC contract; six policies (B0 to B5) and two fallback variants are compared in a pre-registered, paired evaluation.
This is the public ML Systems final-project repository. Every reported number is recomputed from retained traces under `runs/`.

## Start here

1. [docs/START-HERE.md](docs/START-HERE.md): current state, direction, what is frozen.
2. [docs/master-plan.md](docs/master-plan.md): blocks A to I, status, order, decision points.
3. [docs/repository-map.md](docs/repository-map.md): layout, modules, commands. Read it before searching the tree.
4. [docs/archive/README.md](docs/archive/README.md): superseded week-based material and how to read `week1-`, `week2-`, `week3-` names.

Then the [specification](docs/checkpoint-1/specification.md) and [architecture and contracts](docs/checkpoint-1/architecture-and-contracts.md). Until `docs/START-HERE.md` and `docs/master-plan.md` exist on `main`, read the repository map and `docs/checkpoint-1/`.

## Rules

- **Git flow.** Open a GitHub issue first (`gh issue create`) unless the change is trivial. Branch off `main` (there is no `develop`) as `feat/<issue#>-<topic>`, `fix/<issue#>-<topic>`, `docs/...` or `chore/...`. Push and open a PR into `main` with `Closes #N`. `gh issue view` needs `--json` here.
- **Merging.** Merge on GitHub with a merge commit only (`gh pr merge --merge --delete-branch`), and only when the maintainer says so. Never squash or rebase-merge. Never commit to `main` or merge into it locally. Never rewrite history, force-push or delete remote branches without approval.
- **Commits.** Conventional Commits, `type(scope): subject`, subject at most 50 characters. One blank line, then a body only if it adds something: bullets, one unwrapped line each, no prose. Split commits by component or concern (by hunk when it splits cleanly); each commit passes the tests alone. Verify staged paths and diff before committing.
- **Voice.** Write commits, merge commits, PRs and issues as the maintainer would for the project: what changed and why, from the code's and project's point of view. Never write "owner asked" or "as requested". Never mention agents, reviewers, orchestrators, sessions or how the work was produced. No co-author, AI attribution or "generated with" lines, whatever a tool default suggests.
- **Frozen means frozen.** Never edit a frozen design folder, scoring rule, split, runtime profile, policy file, recorded result, exclusion or verdict. A changed answer makes a new folder; reproduce in a `-repro-` copy. Analysis chosen after seeing data is labelled post hoc and never replaces the frozen analysis. Exclusions never depend on a performance metric.
- **Evidence labels.** Label every claim MEASURED (boards, with a run ID), SIMULATED (fleet simulation, never a measurement), IMPLEMENTED (built and tested, not a board result) or PLANNED. Workstation runs with the fake-service model are "harness exercised, not a result". The full label set is in START-HERE.
- **Run IDs.** Every claim cites a run ID with commands, revision, input digests and raw output. Each attempt, failed ones included, gets a new directory under `runs/`. Run IDs are immutable: never rename or edit them. A run lives at `runs/<group>/<run ID>/` ([evidence layout](docs/evidence-layout.md)). Its parent folder changes only through a recorded layout migration. Find any run with `python -m fleetmesh.run_layout locate <run ID>` or `runs/INDEX.md`. New runs use block names and the drivers place them; never write a new entry at the root of `runs/`.
- **Nothing private in tracked files.** No passwords, board addresses, user names, key paths or held-out images in any tracked file, commit message, issue or PR. They stay in the deploy directories under `runs/` and in ignored local files. Model weights and datasets stay outside Git; pinned manifests are in `manifests/`.

## Needs maintainer approval first

Every board session; every sudo action; run parameters and any setting derived from profiling before it is frozen; every new freeze or change to one; a third attempt of an arm; checker, expectation or contract changes; new artifacts, packages or datasets; renames; merging into `main`; the final report and deck fold; the monitoring view. Ask one question at a time with a recommendation, its tradeoff, an alternative and the evidence. Silence is not approval.

## Boards

- Use the ssh aliases `fm-jetson` (USB route to the Jetson) and `fm-pi` (through the Jetson over the direct link). Never create, remove or overwrite an alias. The `-wifi` fallbacks follow the board rules in START-HERE.
- On Windows use the Windows OpenSSH client (PowerShell), not Git's ssh: the key is not available to Git's.
- Sub-agents never run sudo. Only the orchestrator runs sudo, for approved actions or runbook steps, passing the password on stdin and never writing it anywhere. Append each sudo command (time, board, command without password, reason, outcome) to the private `runs/sudo-actions-log.md`.
- Pre-steps check clocks and never change them. Pin the exact revision on the boards before a run.

## Tests and tools

```sh
python -m pip install -r requirements-cpu.txt   # Python 3.10 to 3.13
python -m pip install -e .                      # builds the gRPC stubs from src/inference.proto
python -m unittest discover tests               # needs the installed package
python -m fleetmesh.acceptance workstation      # writes runs/runtime/workstation/
python -m fleetmesh.policy_runs workstation     # writes runs/policies/harness/
python -m fleetmesh.reproduce                   # recompute headline numbers (writes runs/reproduction/)
python -m fleetmesh.run_layout locate <run ID>    # where a run lives
```

Tests fail with `No module named 'fleetmesh'` until the editable install is done. The one expected skip is the POSIX-shell test (no `sh` on the PATH in PowerShell), so a green PowerShell run reads `OK (skipped=1)`. Quote a test count only from a fresh run. Run `reproduce` before touching `profiling.py` or `profile_summary.py`. More commands: [repository map](docs/repository-map.md#common-commands).

## Roles and models

Use the column for the tool in use (Terra is Sonnet 5.5, Sol is Opus 5.5, same effort). A substitute model or effort needs approval.

| Role | Claude Code | Codex | Responsibility |
| --- | --- | --- | --- |
| Orchestrator | Sonnet 5.5 medium | GPT-6.1 Terra medium | Decisions routing, assignment, integration, handoffs, record of who produced, reviewed and verified |
| Planner | Opus 5.5 medium | GPT-6.2 Sol medium | Plans, benchmark design, analysis |
| Reviewer | Opus 5.5 medium | GPT-6.2 Sol medium | Independent check of plans, changes, evidence |
| Implementer | Sonnet 5.5 medium | GPT-6.1 Terra medium | Changes, board setup, runtime and policy code |
| QA | Sonnet 5.5 medium | GPT-6.1 Terra medium | Independent checks of the exact revision and evidence |

Keep authorship, review and QA separate. Pass a finishing agent's own handoff on unchanged (paths, decisions, revision, findings, next step); add only a short addendum. Point to files and run IDs instead of pasting them. One bounded task per delegate, capped output with full logs under `runs/logs/` or `runs/scratch/<UTC>-<topic>/`, retire an agent near half its context after it writes a handoff, do not poll, batch questions and board requests.

## Keeping these files current

- Update the map, plan, status table or guide in the same PR or commit series as any change that makes it stale: a new or moved module, command, doc, run family, run group, branch or worktree, decision, frozen setting, or block status change.
- Close each block or experiment with a freshness checklist: repository map, `docs/master-plan.md` status table, `docs/START-HERE.md` current state, this file's rules, label mapping, archive guide, workspace map.
- Stamp "last verified" with the date and head revision on the repository map, the master plan status table and START-HERE.
- Open an issue for a stale statement that the current change cannot fix; never leave it standing.
- Never leave "not run" or "planned" text after the work has run.
- Keep this file under about 150 lines and link out instead of copying.
