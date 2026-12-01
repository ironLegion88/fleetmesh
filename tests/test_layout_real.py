"""Every tool still finds its inputs in the saved evidence, flat or grouped (read-only; local evidence only).

Skipped only when the evidence folder is missing, never because runs moved into groups.
"""
import hashlib
import json
import re
import subprocess
import unittest
from pathlib import Path

from fleetmesh import reproduce, run_layout

REAL = reproduce.default_root()
CHECKOUT = Path(__file__).resolve().parents[1]
CITED = re.compile(r"(?<![\w.-])runs[/\\]((?:week\d|reproduce|board|workstation|upstream|profile|venv)[\w.-]*[\w])(?![\w-])")
DATED = re.compile(r"\d{8}T\d{4}(?:\d{2})?Z|week2-t0b-package|week2-plan-draft|week3-plan-draft|week3-heldout-manifest-draft")


# a stand-in session whose plan file was regenerated after it failed (the run name says so); a resume refuses it
PLAN_CHANGED = {"week3-standin-sssssss-20261129T101418Z-failed-lead-and-policy-digest-artifact"}


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def tracked_texts():
    if not (CHECKOUT / ".git").exists():
        return []
    out = subprocess.run(["git", "-C", str(CHECKOUT), "ls-files", "-z", "docs", "src", "README.md"],
                         capture_output=True, check=True).stdout
    return [CHECKOUT / name for name in out.decode().split("\0") if name.endswith((".md", ".py", ".txt"))]


@unittest.skipUnless(REAL.is_dir(), "the evidence folder is not present (ignored, local only)")
class RealLayout(unittest.TestCase):
    def test_every_reproduce_id_resolves(self):
        ids = []
        for value in reproduce.IDS.values():
            ids.extend(value if isinstance(value, list) else [value])
        self.assertEqual(len(ids), 14)
        for name in ids:
            found = run_layout.locate(REAL, name)
            self.assertIsNotNone(found, name)
            self.assertTrue(found.is_dir(), name)

    def test_every_run_path_cited_in_tracked_files_resolves(self):
        cited = {}
        for file in tracked_texts():
            for match in CITED.finditer(file.read_text(encoding="utf-8", errors="ignore")):
                name = match.group(1)
                if DATED.search(name):
                    cited.setdefault(name, file.name)
        self.assertGreaterEqual(len(cited), 5)
        missing = {name: where for name, where in cited.items() if run_layout.locate(REAL, name) is None}
        self.assertEqual(missing, {}, "tracked files cite runs that are not under the evidence folder")

    def test_every_entry_named_in_tracked_files_resolves_by_id_and_by_its_old_path(self):
        files = tracked_texts()
        names = {e.name for e in run_layout.iter_entries(REAL)}
        cited = run_layout.citations(names, files, CHECKOUT)
        self.assertGreaterEqual(len(cited), 40)
        for name in cited:
            found = run_layout.locate(REAL, name)
            self.assertIsNotNone(found, name)
            self.assertTrue(run_layout.relocate("runs/" + name, REAL).exists(), name)
            self.assertTrue(run_layout.relocate(r"D:\x\fleetmesh\runs" + "\\" + name, REAL).exists(), name)

    def test_recorded_state_paths_relocate_to_files_with_matching_sha256(self):
        checked = 0
        for state in REAL.rglob("state.json"):
            if run_layout.split(REAL, state)[1] in ("_migrations", "_layout-plan"):
                continue
            try:
                data = json.loads(state.read_text(encoding="utf-8"))
            except ValueError:
                continue
            for item in ("deployment", "plan"):
                recorded = data.get(item) if isinstance(data, dict) else None
                if not isinstance(recorded, dict) or "path" not in recorded or recorded["path"].startswith("<"):
                    continue
                target = run_layout.relocate(recorded["path"], REAL)
                self.assertTrue(target.is_file(), f"{state}: {recorded['path']} -> {target}")
                if run_layout.split(REAL, state)[1] not in PLAN_CHANGED:
                    self.assertEqual(sha256(target), recorded["sha256"], f"{state}: {item} changed")
                checked += 1
        self.assertGreaterEqual(checked, 30)

    def test_deployment_config_paths_relocate(self):
        found = 0
        for entry in run_layout.iter_entries(REAL, "week3-"):
            deployment = entry.path / "deployment.json"
            if not deployment.is_file():
                continue
            config = json.loads(deployment.read_text(encoding="utf-8")).get("config")
            if config:
                self.assertTrue(run_layout.relocate(config, REAL).is_file(), f"{deployment}: {config}")
                found += 1
        self.assertGreaterEqual(found, 2)

    def test_the_held_out_report_inputs_resolve(self):
        run = run_layout.locate(REAL, "week3-board-458fa0f-20261129T125002Z")
        plan = run_layout.locate(REAL, "week3-heldout-plan-20261129T123711Z")
        design = run_layout.locate(REAL, "week3-heldout-design-20261129T115318Z")
        split = run_layout.locate(REAL, "week3-calibration-split-20261129T0300Z")
        analysis = run_layout.locate(REAL, "week3-heldout-analysis-20261129T172922Z")
        for path in (run, plan, design, split, analysis):
            self.assertIsNotNone(path)
        self.assertTrue((run / "state.json").is_file())
        self.assertTrue((plan / "plan.json").is_file())
        self.assertTrue((design / "scoring.json").is_file())
        self.assertTrue((split / "assets" / "annotations" / "instances_val2017.json").is_file())
        self.assertTrue((analysis / "analysis.json").is_file())

    def test_the_index_and_the_layout_are_clean_when_the_tree_is_grouped(self):
        if run_layout.load(REAL) is None:
            self.assertEqual([p.name for p in run_layout.iter_runs(REAL, "week1-load-pilot-")], ["week1-load-pilot-20261126T214615Z"])
            return
        self.assertEqual(run_layout.index_stale(REAL), [])
        self.assertEqual(run_layout.lint(REAL, repo=None), [])


if __name__ == "__main__":
    unittest.main()
