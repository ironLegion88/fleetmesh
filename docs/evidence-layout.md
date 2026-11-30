# Evidence layout

How the local evidence under `runs/` is organised, how a new run is named and placed, and how any run is found from its ID. `runs/` is ignored by Git and private. The tracked documents cite run IDs. A fresh clone has no `runs/`, so it cannot rebuild the frozen design from the repository alone.

Last verified: 2026-11-30 against `main` at `3855223`.

## Groups

Evidence is grouped by purpose, following the blocks of the [master plan](master-plan.md). A run keeps its ID when it is grouped; only its parent folder says where it belongs.

```text
runs/
├── _layout.json              layout version, group list and placement rules (read by src/run_layout.py)
├── INDEX.md, index.json      generated index of every entry (see "The index")
├── sudo-actions-log.md       private, append-only log of privileged board commands
├── _env/                     virtual environments; tooling, never evidence
├── _migrations/              journal, undo script and gate outputs of each layout migration
├── foundations/              Block A
│   ├── bringup/              board and workstation bring-up, rounding diagnostic, upstream provenance
│   ├── qa/                   independent workstation QA and smoke runs
│   ├── link/                 matched smoke (S1) and direct-link commissioning
│   ├── clock/                clock qualification
│   ├── profiles/             warm CPU and CUDA profiles, cross-provider smoke, their drivers
│   └── load/                 load pilot and sweep, constrained link, paired foreground trials, their driver
├── runtime/                  Block B
│   ├── method/               spike, test-profile package, review mutants
│   ├── workstation/          loopback acceptance runs
│   ├── standin/              loopback stand-ins of the board suite
│   └── boards/               board deployments and acceptance runs
├── policies/                 Blocks C and D
│   ├── harness/              workstation policy harness (harness exercised, not results)
│   ├── calibration/          D1: plan, split, deployment, stand-ins, calibration session and its attempts
│   ├── heldout/              D2: frozen design revisions and repro copy, data, plan, deployment, stand-ins,
│   │                         the held-out and fault session, analysis
│   ├── heldout-repeats/      D3 and any later rerun of a frozen held-out design
│   ├── instrumentation/      D0 shake-down runs
│   ├── breadth/<ladder>/     D4: phase0 to phase3, or one ladder (load, rdl, link, delay, wifi, fgp, fgdl,
│   │                         fgj, fgb, grid)
│   └── failure/              D5
├── models-workloads/         Block E
├── extensions/<name>/        Block F: wifi, tensorrt, maxn, coco-strict, thermal, ap-less
├── reproduction/             reproduce outputs and other recomputations (Block G)
├── designs/                  plan and manifest drafts that were never executed
├── notes/                    hand-written run notes
├── logs/                     console, unit-test, gate and environment logs that are not run directories
├── private/                  loose access material that is not evidence (normally empty)
└── scratch/                  ad hoc working output, <UTC>-<topic>/; deletable, never cited
```

A group folder is created when its first run is written. One experiment keeps its whole chain in one group: design, plan, data, deployment, stand-ins, sessions and analysis. The frozen held-out design folders therefore sit in `policies/heldout/` next to the plan whose digests they pin and the session that ran it. [Label mapping](label-mapping.md) gives the group of every existing run family, and the [archive guide](archive/README.md) maps old flat paths.

## Naming and placing a new run

- **Run ID.** `<family>-<revision or tag>-<UTC timestamp>`, with the timestamp as `YYYYMMDDTHHMMSSZ`. New families use block names:
  - sessions: `<item>-<layer>-<revision>-<UTC>`, for example `d3-board-3855223-<UTC>`, `d4p1-board-3855223-<UTC>`, `d4p0-standin-3855223-<UTC>`
  - everything else: `<item>-design-<UTC>`, `<item>-plan-<UTC>`, `<item>-data-<UTC>`, `<item>-deploy-3855223-<UTC>`, `<item>-analysis-<UTC>`, `<item>-design-repro-<UTC>`, `reproduce-<UTC>`
- **Uniqueness.** An ID exists once in the whole tree and is never reused. Each attempt, failed ones included, gets a new directory. An outcome suffix (`-aborted-...`, `-INVALID-...`) is added only before anything cites the ID. Wire run IDs derive from the name the run had when it started.
- **Placement.** A run lives at `runs/<group>/<run ID>/`.
  - The drivers choose the group themselves. `acceptance`, `policy_runs` and `reproduce` take the group from the first matching prefix in `_layout.json`, or from `--group`. They refuse a name that no rule places.
  - A run made by hand or by another command goes into the group of its experiment.
  - A run made in a worktree is brought in with `python -m fleetmesh.run_layout adopt <dir>`.
- **The root.** Nothing new goes at the root of `runs/` except the files listed above. Logs go to `logs/<run ID or topic>-<what>.<ext>`, notes to `notes/`, ad hoc output to `scratch/<UTC>-<topic>/`.
- **Deployment files.** A deployment file with board access details lives inside its `<item>-deploy-3855223-<UTC>/` directory. That keeps it under `runs/`, as the board drivers require, and it never appears in a tracked file.
- **Virtual environments.** They live in `_env/<name>/`. A run records its own `pip freeze`. The working environment is `_env/venv-main`, an editable install of the main checkout.

## Finding a run by ID

```sh
python -m fleetmesh.run_layout locate week1-paired-c0c22b3-20261127T014355Z   # prints its current path
```

- `runs/INDEX.md` lists every entry: ID, group, date, kind, status, related run and the tracked files that cite it. `runs/index.json` holds the same information for scripts that do not import `fleetmesh`.
- In code, `fleetmesh.run_layout.locate(root, run_id)` returns the directory, and it raises if an ID exists twice. `relocate(path, root)` maps a path recorded before a run was grouped (`...\runs\<run ID>\...`, absolute or relative) to its current location. `reproduce`, the board driver's resume and the deployment loader use it, so recorded paths inside evidence are never edited.
- A command-line argument that names an old flat path (for example `--design runs/week3-heldout-design-20261129T115318Z`) is mapped the same way, and the tool prints the mapping.
- Without `_layout.json`, as in a temporary test directory or a worktree's `runs/`, every tool uses flat paths.

## The index

`python -m fleetmesh.run_layout index` regenerates `INDEX.md` and `index.json`. Run it after every new run and every migration. The output is deterministic, and `index --check` fails when it is out of date. `python -m fleetmesh.run_layout lint` reports entries at the root that belong in a group, IDs that exist twice, and tracked documents that cite a moved entry by its old flat path.

## What never moves or changes

- **Run IDs and file names inside runs.** Never renamed. Evidence files are never edited, including recorded paths, commands and READMEs.
- **The sudo log.** `sudo-actions-log.md` stays at the root.
- **Frozen design folders.** Never overwritten. Their digests cover file contents only, so grouping does not affect them. Their derivation scripts read sibling folders by name and are re-run only in a flat copy:
  1. `python -m fleetmesh.run_layout flatview --names <inputs> --to <dir outside runs/>`
  2. Copy the design folder to `<item>-design-repro-<UTC>` inside that directory, run the scripts there, and compare with `digests.txt`.
  3. Adopt the repro folder into the design's group.
- **Parent folders.** A parent folder changes only through a layout migration. That is a manifest of moves, a journal and an undo script under `_migrations/<UTC>-<what>/`, with the tests, `reproduce`, the held-out analysis, `heldout_plan check` and every frozen digest verified before and after.
- **No junctions or symbolic links** are used anywhere under `runs/`.
