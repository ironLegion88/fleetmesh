"""Synthetic runs trees for the layout tests: a grouped root (with `_layout.json`) and its flat twin."""
import json
from pathlib import Path

from fleetmesh import run_layout

# (group, run ID): a few runs across groups, one loose log and one loose json file
RUNS = [
    ("foundations/load", "week1-load-pilot-20261126T214615Z"),
    ("foundations/profiles", "week1-cpu-warm-c0c22b3-20261126T205636Z"),
    ("runtime/boards", "week2-direct-ef30efa-20261127T025722Z"),
    ("runtime/method", "week2-t0b-package"),
    ("policies/calibration", "week3-board-plan-20261129T023637Z"),
    ("policies/calibration", "week3-board-deploy-885595b-20261129T033014Z"),
    ("policies/heldout", "week3-heldout-design-20261129T115318Z"),
    ("designs", "week2-plan-draft"),
]
LOOSE = [("logs", "ramp-console.txt"), ("runtime/standin", "standin-p3.json")]


def write(path, text="x\n"):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def make_runs(root, grouped=True):
    """Create the synthetic entries under `root`, in their groups or flat; returns `{name: path}`."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    if grouped:
        write(root / run_layout.MARKER, json.dumps(run_layout.DEFAULT_LAYOUT, indent=1) + "\n")
    out = {}
    for group, name in RUNS:
        base = root / group if grouped else root
        write(base / name / "summary.json", json.dumps({"pass": True}))
        write(base / name / "sub" / "data.txt", f"data of {name}\n")
        out[name] = base / name
    for group, name in LOOSE:
        base = root / group if grouped else root
        write(base / name, f"{name}\n")
        out[name] = base / name
    write(root / "sudo-actions-log.md", "log\n")
    return out
