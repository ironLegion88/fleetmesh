# Reproducing the measured results from saved evidence

Every number the report and slides quote can be regenerated from the saved run evidence, with run IDs. The tool recomputes each headline claim from the RAW traces and per-run summaries (not from the docs) and compares the result with what was quoted.

```sh
python -m fleetmesh.reproduce [--evidence-root DIR] [--out-dir DIR] [--report-data FILE] [--deck-data FILE]
```

- `--evidence-root` defaults to the main checkout's `runs/` (the sibling `fleetmesh/runs`, else this checkout's `runs/`).
- `--out-dir` defaults to `runs/reproduction/reproduce-<UTC>/` (ignored by Git). It writes `reproduction.json` (every claim, quotes, per-window clock results) and `reproduction.md`. It refuses to write inside an existing run directory, a group folder or the root of `runs/`.
- `--report-data` and `--deck-data` default to the presentation worktree's `report/data.json` and `presentation/deck/data/results.json` when present; without them only the saved run summaries and the embedded docs figures are compared.
- Offline, read-only, about 10 seconds. It never contacts a board and never writes to the evidence.
- Exit code 0 only if there is no MISMATCH and nothing is missing. 1 means a MISMATCH or missing or unreadable evidence; 2 means a refused output directory.

Each row gives the claim, recomputed value, units, sample count, run ID, source file, the quoted values with where they came from, and a status. PASS means every quote agrees within the precision the quote was printed with (a number quoted to one decimal must match to 0.05). MISMATCH means it does not. MISSING means evidence is absent or unreadable. NOTE means recomputed with nothing quoted, or a documented ambiguity.

## What is recomputed, and from what

| Claim | Raw source | Quoted in |
| --- | --- | --- |
| Warm CPU service p50/p95/p99 and ONNX p50 (Pi and Jetson, 1 thread and all cores), profiled node counts, per-repetition p50 spread | `warm-*.jsonl` (640 samples each) and the raw ORT profiles in `week1-cpu-warm-...205636Z` | run `summary.json`, report `data.json`, deck `results.json`, docs |
| Jetson CUDA p50/p95/p99, 2178 nodes on CUDA, no fallback, speedup | `week1-jetson-accel-...212015Z/profile-*/` | same |
| Cross-provider smoke maximum differences | `pi-local.jsonl` against `pi-remote.jsonl` (`week1-smoke-xprov-...`), `local-cpu.jsonl` against `local-cuda.jsonl` (`week1-jetson-accel-...`) | `max-diff.txt`, `data.json` |
| Clock bound per window (drift-based) and qualified windows | raw `pi.jsonl` and `jetson.jsonl` (qualification and first window) and every trial's `clock-pi.jsonl`/`clock-jetson.jsonl`, through `clock_qualification.bound` with the saved arguments | each window's saved `clock-bound.json`, docs |
| Load ramp, sweep per offered rate (completed/s, success, p50/p95/p99), knee | each trial's `pi/remote.jsonl` (`week1-load-pilot-...214615Z`) | `capacity.json`, `data.json`, docs sweep table |
| Paired foreground misses and pp change per arm and pooled, overlap, foreground and borrowed latencies | `jetson/foreground.jsonl`, `jetson/helper.jsonl`, `pi/remote.jsonl` of each arm (three `week1-paired-...` runs) | saved `pairs/*.json`, docs |
| Constrained link against normal | each trial's `pi/remote.jsonl` and `jetson/helper.jsonl` (`week1-constrained-...010554Z`) | docs constrained table |
| Week 2 board acceptance per scenario, cumulative count with repeats, B01 comparison, preflight probes | each scenario's `check.json` and raw `pi.jsonl`/`jetson.jsonl` (the checker is re-run in memory), `summary.json`, `preflight.json` | `summary.json`, docs |

The raw-trace paths reuse the project's own validators (`profile_summary.check_replay`, `trace_check.check`, `acceptance.compare_b01`, `clock_qualification.bound`), so a trace that fails its integrity rules is reported as invalid evidence, not as a number. The percentile rule is nearest rank. The report's own scraper, `report/refresh_data.py`, reads the saved summaries; this tool goes one level lower, to the raw traces.

## Definitions and ambiguities (stated, not guessed)

- Knee: the docs give only the bracket (16 to 20 per second). The tool reports the last offered rate with at least 99 percent success and the first rate below it. The 99 percent threshold is the tool's definition.
- Load trials: a trial directory without `remote-summary.json` is a failed attempt and is excluded (`b1-normal-p125-w4`, kept with its raw data; the `-a2` repeat is used). If two attempts both have summaries, the later one is used and a note says so.
- Preflight probes (`reconnect`, `handoff overshoot`, `service`) are saved only as statistics in `preflight.json`; no raw probe samples were kept, so they are read, not recomputed.
- The older half-span (4 ms) and full-span (7 to 16 ms) clock bounds belong to rejected models whose code was not retained; they are noted, not recomputed.
- Week 2 scenario labels such as `F11-B07-r1` are numbered per invocation, so they repeat across runs. The 43-run schedule is the 15 + 24 + 4 runs of the first three board runs; with the 12 reruns there are 55 executions, each with its own wire run ID.
- Quotes taken from prose (docs) are encoded in the tool with the rounding the prose used; an edit to the prose needs the same edit there.

## Run IDs and the grouped layout

The tool looks up each run ID in the grouped `runs/` folder with `fleetmesh.run_layout`, so `IDS` holds IDs, not paths. Absolute paths saved inside clock windows before the grouping are mapped to the run's current folder. Sources in the output stay relative to the run's parent (`<run ID>/...`), so a reproduction is comparable across layouts.

## Re-deriving a frozen design

The derivation scripts inside a frozen design folder read sibling folders by name and are never run in place:

1. Run `python -m fleetmesh.run_layout flatview --names <the inputs the design names> --to <dir outside runs/>`.
2. Copy the design folder there as `<item>-design-repro-<UTC>`.
3. Run its scripts with that directory as the working directory, and compare the outputs with `digests.txt`. For rev 3, all 21 outputs equal the frozen digests.
4. Adopt the repro folder into the design's group.

## Tests

`tests/test_reproduce.py` uses small synthetic traces, and, when the ignored evidence is present, read-only integration tests that find the evidence through the layout (skipped only when `runs/` is missing or empty), and `tests/test_layout_real.py` checks that every cited run and recorded path resolves and that `run_layout lint` is clean.

The full suite has one expected skip, the POSIX-shell test in `tests/test_acceptance.py`: it needs `sh` on the PATH, so it is skipped from PowerShell and runs from Git Bash. Run from PowerShell, a green suite reads `OK (skipped=1)`; quote the count from a fresh run.

## Read-only guarantee

The tool writes only to its output directory and to a temporary directory. `acceptance.compare_b01` writes `b01-compare.json` into the run it is given, so the tool runs it on a temporary copy of the two scenario traces and reads the saved `b01-compare.json` untouched. `tests/test_reproduce.py` hashes every file under every Week 2 run in the evidence root (and a synthetic fixture) before and after a full run and fails on any change.

Record: the first verification run of an earlier version (bf77bbd) called `compare_b01` on the real run and rewrote `week2-direct-ef30efa-20261127T025722Z/b01-compare.json`. Its content still equals the copy in that run's `summary.json`; only the file's timestamp changed.

## Deck data

The deck's `results.json` is checked when `--deck-data` is given or auto-detected. It now shows the CUDA speedup as 4.1 (recomputed ratio 100.65 / 24.78 = 4.06); earlier it said 4.0, which the tool reported as a MISMATCH. Runs without the deck file report 0 MISMATCH.
