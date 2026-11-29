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
