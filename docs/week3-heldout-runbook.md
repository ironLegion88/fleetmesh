# Held-out (E3) and fault (E4) runs: runbook

The steps to prepare and run the held-out board session from the [frozen design](week3-heldout-freeze.md). The ordered implementer tasks are in [the task list](week3-heldout-implementer-tasks.md). Board addresses, users, keys and passwords never appear here: they live in private files under `runs/` (ignored by Git).

## 1. Workstation environment (board-prep venv)

The calibration venv `runs/venv-board-prep` was an editable install of a deleted worktree, so `import fleetmesh` failed in it. Use a fresh venv under `runs/` (ignored by Git) that is an editable install of this branch. Python 3.10 to 3.13 works (3.13.2 was used). From the repository root of the branch checkout, with `RUNS` the shared `runs/` directory:

```sh
python -m venv "$RUNS/venv-heldout-prep"
"$RUNS/venv-heldout-prep/Scripts/python.exe" -m pip install -r requirements-cpu.txt     # Linux and macOS: bin/python
"$RUNS/venv-heldout-prep/Scripts/python.exe" -m pip install -e .                       # builds the gRPC stubs into src/
"$RUNS/venv-heldout-prep/Scripts/python.exe" -c "import fleetmesh; print(fleetmesh.__path__)"
"$RUNS/venv-heldout-prep/Scripts/python.exe" -m unittest discover tests
```

`requirements-cpu.txt` pins onnxruntime 1.22.0, grpcio and grpcio-tools 1.73.1, protobuf 6.31.1, numpy 2.2.4, opencv-python-headless 4.11.0.86 and pillow 11.1.0; `pip install -e .` builds with setuptools 84.2.1 (from `pyproject.toml`) and writes `src/inference_pb2.py` and `src/inference_pb2_grpc.py`, which Git ignores. The install is editable, so a new checkout needs the venv reinstalled (`pip install -e .` again) before it is used; a venv bound to a removed worktree fails the import.

Reproduce the frozen design (task T0) without touching it: copy `runs/week3-heldout-design-20261129T090515Z/` to a new `runs/week3-heldout-design-repro-<UTC>/`, run `python <copy>/derive.py <copy>/derive-out.json` and `python <copy>/make-design.py` from `runs/` with the venv's Python, and compare every file with the frozen `digests.txt` (`sha256sum -c`). Every file reproduces byte for byte (run `week3-heldout-design-repro-20261129T092529Z`).

## 2. Gates and the hold

The held-out image fetch (T2) and the board plan (T3) wait for the Orchestrator's explicit "G0 open". Every command in sections 3 and 4 is run only after it. Before it, everything runs with fixture images on the workstation. No change after the first held-out arm is allowed without being labelled post hoc.

## 3. Held-out dataset (T2)

On the workstation, with the venv of section 1 and the approved ID list `heldout-ids.json` of the design folder:

```sh
python -m fleetmesh.evaluation heldout-dataset --ids <design>/heldout-ids.json --annotations <instances_val2017.json> \
    --root runs/week3-heldout-data-<UTC> --out runs/week3-heldout-data-<UTC>/heldout-dataset.json --profile <design>/runtime-profile.json
```

It reads only the 300 IDs, fetches each JPEG from the official COCO 2017 validation source, and refuses (never drops) an image that fails the JPEG marker, the profile's size limit, the pixel limit or the annotated width and height; it writes nothing unless all 300 pass. The manifest digest is the held-out dataset digest; `heldout-dataset.json.record.json` carries it with the count and the annotation digest. Nothing opens, scores or detects on these images before the run. Then copy the images, the annotation file and the manifest to the Pi root, verify every digest there (`sha256sum`) and keep the logs in the data folder. The deployment file gets a `requester_dataset` entry (the Pi path of the manifest in `manifest`, the Pi path of the annotation file in `annotation_path`, `sha256`, `count`, `annotation_sha256`, `observations`) beside the unchanged `dataset` (IDs 1 to 3: probes, warmup, foreground, B01).

## 4. Plan (T3)

```sh
python -m fleetmesh.heldout_plan build --design runs/week3-heldout-design-20261129T115318Z --dataset-record <manifest>.record.json --out runs/week3-heldout-plan-<UTC>/plan.json
python -m fleetmesh.heldout_plan check --design runs/week3-heldout-design-20261129T115318Z --plan runs/week3-heldout-plan-<UTC>/plan.json
```

`check` asserts the plan equals the frozen design: every arm's policy bytes hash to the `arm-policies.json` digest, the arm order equals `run-order.json`, every requester sequence equals its `offers-block-<k>.json`, the foreground offsets digests, the runtime and scoring digests, the stage order, the E4 arm list and each case's expected runtime digest, and each block's requester schedule digest is recorded. Record the plan and deployment digests. The plan's stage order is B-0, H-M1, H-H1, H-M2, H-H2, E4, E4-W, H-M3, H-H3 (E4-W runs the six Week 2 contract scenarios once after the policy-level arms; it is not in the design's stage list and is labelled regression evidence).

The open-question values (order seed, MAIN foreground seed, offer rotation, foreground images, MAIN B4 estimate, E4 settings) are design-folder fields: a change is a one-line edit in `make-design.py` and a new design folder, then a regenerated and re-checked plan. The foreground image set is the plan's `foreground_inputs.observation_ids`.

## 5. Pre-steps and preflight

Clock check only, never a change (task list section 4). The ssh aliases `fm-jetson` and `fm-pi` are permanent and owner-approved: no temporary alias is created, cleanup never removes or restores over them, and the baseline `~/.ssh/config` sha256 goes into the deployment (`ssh_config_sha256`). The driver preflight confirms `hostname` answers through both aliases and records which alias was used; a `-wifi` fallback alias is used only after the owner is told. The USB route needs the Jetson USB-C cable plugged into the laptop and the laptop's USB network adapter configured for the Jetson's device-mode subnet. The preflight also compares the Pi's held-out manifest digest, entry count and annotation digest with the plan and the deployment, and the revision, runtime, policy, Nano, throttle, clock and chrony facts as in calibration. Exit 3 means stop at G4.

## 6. Start, pause and resume

```sh
python -m fleetmesh.policy_runs --runs-dir runs boards --deployment runs/<private>.json --plan runs/week3-heldout-plan-<UTC>/plan.json --budget-min 600
python -m fleetmesh.policy_runs --runs-dir runs boards --resume <ABSOLUTE path of runs/week3-board-<rev>-<UTC>> --budget-min 600
python -m fleetmesh.policy_runs --runs-dir runs boards --deployment ... --plan ... --budget-min 600 --dry-run      # lists every arm with its estimate
```

There is no deadline: the budget is only a pause tool, set above the planning total (about 400 min for the 137 arms at 2.8 min, more with repeats), and any `paused-budget` exit is resumed. Pass the same `--stages` on resume when a subset was started, and use an absolute path for `--resume` (the arm processes run inside the arm directory). A failed or rejected arm repeats once as `-a1`; `--extra-attempt <arm>` allows one more attempt of a named arm only when the owner says so. After each arm the driver checks the policy, runtime, dataset and schedule digests, the Pi `offer` image IDs against the block's sequence, inert fault injection (E3), `run_end` outcomes, boot IDs and power mode before and after, control activity and the checker; none of it reads a performance metric. A checker failure is recorded as a correctness finding with the failing rule and keys. `summary.json` and `README.md` record stage boundaries and the control position per pair (control first in blocks 1 and 3, second in block 2, so B0's delta carries that order effect).

## 7. E4

The E4 stage runs the 22 policy-level arms from `e4-design.json` in order with the Pi fault proxy, helper and requester runtime overrides and helper fault plans only in the arms that need them; every par-nano arm is `e4-<case>-par-nano-wr` and carries the prospective `withdrawn_after_local_win` rule (committed and pushed before the deployment revision is cut). The four calibration par-nano attempts stay excluded. E4-W then reruns `F2,F3,F4,F13,F14,F22` through `acceptance boards`.

## 8. Analysis (T9)

```sh
python -m fleetmesh.heldout_report --run <run dir> --plan <plan.json> --design <design folder> --annotations <instances_val2017.json> --scoring <design>/scoring.json --out runs/week3-heldout-analysis-<UTC>
```

Read-only. It scores every accepted arm with the frozen scoring over all offered observations, pairs each arm with its own control, writes per-block records, mean and min-max with n per (condition, arm), block-paired within-block differences (arm minus B4, arm minus B0) and a verdict that is either "separated" (all within-block differences share a non-zero sign) or "not separated at n=<n>" (never "matches"), the exclusions with rule and evidence, the B0 control-position effect, predicted against measured B4 admission, the key plot, p99 plot and slack data as SVG and text, and the E4 per-arm rows. The report states the chance caveat: with three blocks a same-sign separation has chance rate 1 in 4, about 10 of 40 comparisons.
