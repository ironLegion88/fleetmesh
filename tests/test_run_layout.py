"""Tests for the run layout module (synthetic trees only; nothing under the real runs/)."""
import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fleetmesh import run_layout as L

from layout_fixture import LOOSE, RUNS, make_runs, write

FAMILIES = {
    "week2-workstation-abc1234-20261201T000000Z": "runtime/workstation",
    "week2-standin-abc1234-20261201T000000Z": "runtime/standin",
    "week2-direct-abc1234-20261201T000000Z": "runtime/boards",
    "week3-workstation-abc1234-20261201T000000Z": "policies/harness",
    "week3-board-abc1234-20261201T000000Z": "policies/heldout-repeats",
    "week3-standin-abc1234-20261201T000000Z": "policies/heldout-repeats",
    "reproduce-20261201T000000Z": "reproduction",
    "d0-standin-abc1234-20261201T000000Z": "policies/instrumentation",
    "d3-board-abc1234-20261201T000000Z": "policies/heldout-repeats",
    "d4p0-standin-abc1234-20261201T000000Z": "policies/breadth/phase0",
    "d4p1-board-abc1234-20261201T000000Z": "policies/breadth/phase1",
    "d4p2-board-abc1234-20261201T000000Z": "policies/breadth/phase2",
    "d4p3-board-abc1234-20261201T000000Z": "policies/breadth/phase3",
    "d5-board-abc1234-20261201T000000Z": "policies/failure",
    "e1-board-abc1234-20261201T000000Z": "models-workloads",
    "e2-board-abc1234-20261201T000000Z": "models-workloads",
    "e3-board-abc1234-20261201T000000Z": "models-workloads",
    "f1-wifi-abc1234-20261201T000000Z": "extensions/wifi",
    "f2-trt-abc1234-20261201T000000Z": "extensions/tensorrt",
    "f3-maxn-abc1234-20261201T000000Z": "extensions/maxn",
    "f4-coco-abc1234-20261201T000000Z": "extensions/coco-strict",
    "f5-thermal-abc1234-20261201T000000Z": "extensions/thermal",
    "f6-apless-abc1234-20261201T000000Z": "extensions/ap-less",
    "g4-repro-20261201T000000Z": "reproduction",
}


def quiet(function, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
        result = function(*args, **kwargs)
    return result, out.getvalue(), err.getvalue()


class Tmp(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        L.clear_cache()

    def grouped(self, name="runs"):
        root = self.tmp / name
        return root, make_runs(root, grouped=True)

    def flat(self, name="flat"):
        root = self.tmp / name
        return root, make_runs(root, grouped=False)


class GroupFor(unittest.TestCase):
    def test_every_current_and_reserved_family(self):
        for name, group in FAMILIES.items():
            self.assertEqual(L.group_for(name), group, name)

    def test_an_unknown_prefix_is_refused_with_the_choices(self):
        with self.assertRaises(L.LayoutError) as caught:
            L.group_for("mystery-run-20261201T000000Z")
        self.assertIn("--group", str(caught.exception))
        self.assertIn("runtime/boards", str(caught.exception))

    def test_an_ambiguous_legacy_prefix_refuses_when_the_layout_says_so(self):
        layout = json.loads(json.dumps(L.DEFAULT_LAYOUT))
        layout["new_run_rules"] = [["week3-board", ""], *layout["new_run_rules"]]
        with self.assertRaises(L.LayoutError) as caught:
            L.group_for("week3-board-abc1234-20261201T000000Z", layout)
        self.assertIn("ambiguous", str(caught.exception))

    def test_group_matches_expands_wildcards_and_rejects_unknown_groups(self):
        layout = L.DEFAULT_LAYOUT
        self.assertTrue(L.group_matches(layout, "policies/breadth/phase7"))
        self.assertTrue(L.group_matches(layout, "extensions/anything"))
        self.assertTrue(L.group_matches(layout, "runtime/boards"))
        self.assertFalse(L.group_matches(layout, "runtime"))
        self.assertFalse(L.group_matches(layout, "policies/other"))


class Locate(Tmp):
    def test_grouped_hit_and_flat_fallback(self):
        root, made = self.grouped()
        for name, path in made.items():
            if name != "sudo-actions-log.md":
                self.assertEqual(L.locate(root, name), path)
        write(root / "week2-stray-20261201T000000Z" / "a.txt")           # a stray still resolves (partial migration)
        self.assertEqual(L.locate(root, "week2-stray-20261201T000000Z"), root / "week2-stray-20261201T000000Z")

    def test_a_missing_entry_is_none(self):
        root, _ = self.grouped()
        self.assertIsNone(L.locate(root, "week9-nothing"))

    def test_no_marker_means_the_flat_path_only(self):
        root, made = self.flat()
        self.assertEqual(L.locate(root, "week2-t0b-package"), root / "week2-t0b-package")
        write(root / "foundations" / "load" / "hidden-run" / "a.txt")       # groups are not searched without a marker
        self.assertIsNone(L.locate(root, "hidden-run"))

    def test_duplicate_entries_raise(self):
        root, made = self.grouped()
        name = "week2-t0b-package"
        write(root / "designs" / name / "a.txt")
        with self.assertRaises(L.LayoutError) as caught:
            L.locate(root, name)
        self.assertIn("more than one place", str(caught.exception))
        write(root / "week2-direct-ef30efa-20261127T025722Z" / "a.txt")       # a flat copy of a grouped run
        with self.assertRaises(L.LayoutError):
            L.locate(root, "week2-direct-ef30efa-20261127T025722Z")

    def test_the_index_finds_an_entry_in_an_unlisted_folder_and_a_stale_entry_is_ignored(self):
        root, made = self.grouped()
        write(root / "private" / "deeper" / "x" / "week9-hidden" / "a.txt")
        (root / "index.json").write_text(json.dumps({"version": 1, "entries": {
            "week9-hidden": {"path": "private/deeper/x/week9-hidden"},
            "week9-gone": {"path": "private/week9-gone"},
            "week2-t0b-package": {"path": "designs/week2-t0b-package"}}}))
        self.assertEqual(L.locate(root, "week9-hidden"), root / "private/deeper/x/week9-hidden")
        self.assertIsNone(L.locate(root, "week9-gone"))                      # the index entry points at nothing
        self.assertEqual(L.locate(root, "week2-t0b-package"), made["week2-t0b-package"])   # the tree wins over the index

    def test_the_cache_does_not_hide_a_move(self):
        root, made = self.grouped()
        name = "week2-t0b-package"
        self.assertEqual(L.locate(root, name), made[name])
        target = root / "designs" / name
        os.rename(made[name], target)
        self.assertEqual(L.locate(root, name), target)

    def test_a_loose_file_is_located(self):
        root, made = self.grouped()
        self.assertEqual(L.locate(root, "standin-p3.json"), root / "runtime/standin/standin-p3.json")

    def test_runs_root_of(self):
        root, made = self.grouped()
        self.assertEqual(L.runs_root_of(made["week2-t0b-package"] / "x" / "missing"), Path(os.path.abspath(root)))
        self.assertIsNone(L.runs_root_of(self.tmp))


class Relocate(Tmp):
    def setUp(self):
        super().setUp()
        self.root, self.made = self.grouped()
        self.name = "week1-load-pilot-20261126T214615Z"
        self.target = self.root / "foundations/load" / self.name / "sub/data.txt"

    def test_a_windows_absolute_path_with_backslashes(self):
        saved = "D:\\Ashoka\\Final Project\\fleetmesh\\runs\\" + self.name + "\\sub\\data.txt"
        self.assertEqual(L.relocate(saved, self.root), self.target)

    def test_a_forward_slash_path_and_the_doubled_backslashes_of_json(self):
        saved = "D:/Ashoka/Final Project/fleetmesh/runs/" + self.name + "/sub/data.txt"
        self.assertEqual(L.relocate(saved, self.root), self.target)
        doubled = json.loads(json.dumps("D:\\Ashoka\\fleetmesh\\runs\\" + self.name + "\\sub\\data.txt"))
        self.assertEqual(L.relocate(doubled, self.root), self.target)
        self.assertEqual(L.relocate(r"D:\\Ashoka\\fleetmesh\\runs\\" + self.name + r"\\sub\\data.txt", self.root), self.target)

    def test_a_relative_path_with_or_without_the_runs_component(self):
        self.assertEqual(L.relocate("runs\\" + self.name + "\\sub\\data.txt", self.root), self.target)
        self.assertEqual(L.relocate(self.name + "\\sub\\data.txt", self.root), self.target)
        self.assertEqual(L.relocate(self.name, self.root), self.root / "foundations/load" / self.name)

    def test_group_names_after_runs_are_skipped(self):
        saved = "runs/foundations/load/" + self.name + "/sub/data.txt"
        self.assertEqual(L.relocate(saved, self.root), self.target)
        wild = "runs/policies/breadth/phase1/" + self.name + "/sub/data.txt"
        self.assertEqual(L.relocate(wild, self.root), self.target)

    def test_a_loose_file(self):
        self.assertEqual(L.relocate("D:\\x\\runs\\standin-p3.json", self.root), self.root / "runtime/standin/standin-p3.json")

    def test_a_path_that_still_exists_is_returned_unchanged(self):
        existing = self.root / "designs" / "week2-plan-draft" / "summary.json"
        self.assertEqual(L.relocate(existing, self.root), existing)
        other = self.tmp / "copy" / "runs" / self.name
        write(other / "sub" / "data.txt", "copy\n")
        self.assertEqual(L.relocate(other / "sub" / "data.txt", self.root), other / "sub" / "data.txt")
        self.assertEqual(L.relocate(other / "sub" / "data.txt", self.root, strict_root=True), self.target)

    def test_an_unknown_path(self):
        unknown = "D:\\somewhere\\else\\file.json"
        self.assertEqual(L.relocate(unknown, self.root), Path(unknown))
        with_runs = "D:\\x\\runs\\week9-unknown\\a.json"
        self.assertEqual(L.relocate(with_runs, self.root), self.root / "week9-unknown" / "a.json")

    def test_a_flat_root_gives_the_flat_path(self):
        flat, _ = self.flat()
        saved = "D:\\x\\runs\\" + self.name + "\\sub\\data.txt"
        self.assertEqual(L.relocate(saved, flat), flat / self.name / "sub" / "data.txt")

    def test_resolve_arg_maps_prints_and_leaves_unknowns_alone(self):
        old = self.root / self.name / "sub" / "data.txt"                        # the old flat path (no longer there)
        result, _, err = quiet(L.resolve_arg, old)
        self.assertEqual(result, self.target)
        self.assertIn("note: runs path relocated", err)
        existing, _, err = quiet(L.resolve_arg, self.target)
        self.assertEqual((existing, err), (self.target, ""))
        missing = self.root / "week9-unknown" / "x.json"
        result, _, err = quiet(L.resolve_arg, missing)
        self.assertEqual((result, err), (missing, ""))
        outside = self.tmp / "no-layout" / "week9" / "x.json"
        self.assertEqual(L.resolve_arg(outside), outside)
        result, _, _ = quiet(L.resolve_arg, Path(self.name) / "sub" / "data.txt", self.root)
        self.assertEqual(result, self.target)


class NewRuns(Tmp):
    def test_a_flat_root_stays_flat(self):
        root = self.tmp / "flat"
        path = L.new_run_dir(root, "week2-workstation", "abc1234")
        self.assertEqual(path.parent, root)
        self.assertTrue(path.is_dir())
        self.assertRegex(path.name, r"^week2-workstation-abc1234-\d{8}T\d{6}Z$")
        with self.assertRaises(L.LayoutError):
            L.new_run_dir(root, "week2-workstation", "abc1234", group="runtime/workstation")

    def test_a_grouped_root_places_by_prefix_and_by_group(self):
        root, _ = self.grouped()
        path = L.new_run_dir(root, "week2-workstation", "abc1234")
        self.assertEqual(path.parent, root / "runtime" / "workstation")
        path = L.new_run_dir(root, "week3-board", "abc1234")
        self.assertEqual(path.parent, root / "policies" / "heldout-repeats")
        path = L.new_run_dir(root, "week3-board", "abc1235", group="policies/calibration")
        self.assertEqual(path.parent, root / "policies" / "calibration")
        path = L.new_run_dir(root, "d4p1-board", "abc1234", group="policies/breadth/phase9")
        self.assertEqual(path.parent, root / "policies" / "breadth" / "phase9")
        run = L.new_run_dir(root, "reproduce")
        self.assertEqual(run.parent, root / "reproduction")
        self.assertRegex(run.name, r"^reproduce-\d{8}T\d{6}Z$")

    def test_an_unknown_group_or_prefix_is_refused_and_nothing_is_created(self):
        root, _ = self.grouped()
        before = sorted(p.name for p in root.iterdir())
        with self.assertRaises(L.LayoutError):
            L.new_run_dir(root, "week2-direct", "abc1234", group="nonsense/group")
        with self.assertRaises(L.LayoutError):
            L.new_run_dir(root, "mystery", "abc1234")
        self.assertEqual(sorted(p.name for p in root.iterdir()), before)

    def test_the_name_must_not_exist_anywhere_in_the_tree(self):
        root, _ = self.grouped()
        stamp = "20261201T000000Z"
        existing = root / "policies/calibration" / f"week2-direct-abc1234-{stamp}"
        write(existing / "a.txt")
        with self.assertRaises(L.LayoutError) as caught:
            L.new_run_path(root, "week2-direct", "abc1234", stamp=stamp)         # it would go to runtime/boards
        self.assertIn("already exists", str(caught.exception))

    def test_parent_for_new(self):
        root, _ = self.grouped()
        self.assertEqual(L.parent_for_new(root, "week2-direct"), root / "runtime" / "boards")
        self.assertEqual(L.parent_for_new(self.tmp / "flat", "week2-direct"), self.tmp / "flat")

    def test_split_and_rel_from_run(self):
        root, made = self.grouped()
        path = made["week3-board-plan-20261129T023637Z"] / "sub" / "data.txt"
        self.assertEqual(L.split(root, path), ("policies/calibration", "week3-board-plan-20261129T023637Z", "sub/data.txt"))
        self.assertEqual(L.rel_from_run(root, path), "week3-board-plan-20261129T023637Z/sub/data.txt")
        self.assertEqual(L.rel_from_run(root, made["week2-t0b-package"]), "week2-t0b-package")
        flat, fmade = self.flat()
        self.assertEqual(L.rel_from_run(flat, fmade["week2-t0b-package"] / "a"), "week2-t0b-package/a")
        self.assertEqual(L.split(flat, fmade["week2-t0b-package"]), ("", "week2-t0b-package", ""))
        with self.assertRaises(ValueError):
            L.rel_from_run(root, self.tmp / "elsewhere" / "x")

    def test_iter_entries_and_iter_runs(self):
        root, made = self.grouped()
        names = [e.name for e in L.iter_entries(root)]
        self.assertEqual(names, sorted(names))
        self.assertEqual(len(names), len(RUNS) + len(LOOSE))
        self.assertNotIn("sudo-actions-log.md", names)
        self.assertEqual([p.name for p in L.iter_runs(root, "week2-")], ["week2-direct-ef30efa-20261127T025722Z",
                                                                       "week2-plan-draft", "week2-t0b-package"])
        flat, _ = self.flat()
        self.assertIn("sudo-actions-log.md", [e.name for e in L.iter_entries(flat)])


class Index(Tmp):
    def fake_repo(self):
        repo = self.tmp / "repo"
        write(repo / "docs" / "guide.md", "see runs/week2-t0b-package/package.md and week1-load-pilot-20261126T214615Z.\n")
        write(repo / "docs" / "other.md", "week1-load-pilot-20261126T214615Z-aborted is a different ID\n")
        return repo, sorted(repo.rglob("*.md"))

    def test_two_generations_are_identical_and_complete(self):
        root, made = self.grouped()
        repo, files = self.fake_repo()
        md1, js1 = L.build_index(root, files, repo)
        md2, js2 = L.build_index(root, files, repo)
        self.assertEqual((md1, js1), (md2, js2))
        data = json.loads(js1)["entries"]
        self.assertEqual(set(data), {name for name in made if name != "sudo-actions-log.md"})
        self.assertEqual(data["week2-t0b-package"]["path"], "runtime/method/week2-t0b-package")
        self.assertEqual(data["week1-load-pilot-20261126T214615Z"]["date"], "2026-11-26T21:46:15Z")
        self.assertEqual(data["week2-t0b-package"]["date"], "undated")
        self.assertEqual(data["week1-load-pilot-20261126T214615Z"]["status"], "pass")
        self.assertEqual(data["ramp-console.txt"]["kind"], "log")
        self.assertNotIn("generated", md1)

    def test_the_citation_column_lists_tracked_files_that_name_the_entry(self):
        root, _ = self.grouped()
        repo, files = self.fake_repo()
        md, _ = L.build_index(root, files, repo)
        rows = {line.split("|")[1].strip(): line for line in md.splitlines() if line.startswith("| week")}
        self.assertIn("docs/guide.md", rows["week2-t0b-package"])
        self.assertIn("docs/guide.md", rows["week1-load-pilot-20261126T214615Z"])
        self.assertNotIn("docs/other.md", rows["week1-load-pilot-20261126T214615Z"])
        self.assertTrue(rows["week2-plan-draft"].rstrip().endswith("| - |"))

    def test_a_log_names_the_run_it_belongs_to(self):
        root, _ = self.grouped()
        write(root / "logs" / "week1-load-pilot-20261126T214615Z-console.txt")
        _, js = L.build_index(root)
        self.assertEqual(json.loads(js)["entries"]["week1-load-pilot-20261126T214615Z-console.txt"]["related"],
                         "week1-load-pilot-20261126T214615Z")

    def test_write_then_check_then_detect_drift(self):
        root, _ = self.grouped()
        self.assertTrue(L.index_stale(root))                                   # nothing written yet
        L.write_index(root, repo=None)
        self.assertEqual(L.index_stale(root), [])
        self.assertEqual((root / "INDEX.md").read_bytes(), L.build_index(root)[0].encode())
        self.assertEqual(quiet(L.main, ["index", "--check", "--root", str(root)])[0], 0)
        write(root / "designs" / "new-draft" / "a.txt")
        self.assertTrue(L.index_stale(root))
        self.assertEqual(quiet(L.main, ["index", "--check", "--root", str(root)])[0], 1)
        self.assertEqual(quiet(L.main, ["index", "--root", str(root)])[0], 0)
        self.assertEqual(L.index_stale(root), [])

    def test_the_index_is_not_confused_with_the_entries_it_hides(self):
        root, _ = self.grouped()
        L.write_index(root, repo=None)
        self.assertNotIn("INDEX.md", json.loads((root / "index.json").read_text())["entries"])


class Lint(Tmp):
    def clean(self):
        root, made = self.grouped()
        L.write_index(root, repo=None)
        return root, made

    def test_a_clean_tree_has_no_problems(self):
        root, _ = self.clean()
        self.assertEqual(L.lint(root, repo=None), [])
        self.assertEqual(quiet(L.main, ["lint", "--root", str(root)])[0], 0)

    def test_a_root_stray_is_reported(self):
        root, _ = self.clean()
        write(root / "paired-console-3.txt")
        problems = L.lint(root, repo=None)
        self.assertIn("stray at the root: paired-console-3.txt", problems)
        self.assertEqual(quiet(L.main, ["lint", "--root", str(root)])[0], 1)

    def test_an_unknown_group_a_duplicate_and_a_stale_index_are_reported(self):
        root, _ = self.clean()
        write(root / "policies" / "mystery" / "run" / "a.txt")
        write(root / "policies" / "week3-misplaced" / "a.txt")
        write(root / "designs" / "week2-t0b-package" / "a.txt")
        problems = "\n".join(L.lint(root, repo=None))
        self.assertIn("unknown group: policies/mystery", problems)
        self.assertIn("unknown group: policies/week3-misplaced", problems)
        self.assertIn("duplicate entry week2-t0b-package", problems)
        self.assertIn("out of date", problems)

    def test_a_flat_root_is_reported(self):
        flat, _ = self.flat()
        self.assertIn("has no _layout.json", L.lint(flat, repo=None)[0])

    def test_flat_paths_to_moved_entries_in_tracked_docs(self):
        root, _ = self.clean()
        repo = self.tmp / "repo"
        write(repo / "docs" / "living.md", "run python x --plan runs/week3-board-plan-20261129T023637Z/plan.json\n")
        write(repo / "docs" / "fine.md", "runs/policies/calibration/week3-board-plan-20261129T023637Z/plan.json and the bare ID "
                                         "week3-board-plan-20261129T023637Z\n")
        write(repo / "docs" / "week3-heldout-freeze.md", "runs/week3-heldout-design-20261129T115318Z/ (a frozen record)\n")
        write(repo / "tests" / "t.py", "runs/week2-t0b-package\n")
        files = [repo / "docs" / "living.md", repo / "docs" / "fine.md", repo / "docs" / "week3-heldout-freeze.md",
                 repo / "tests" / "t.py"]
        with mock.patch.object(L, "tracked_files", return_value=files):
            problems = L.flat_citations(root, repo, L.load(root))
        self.assertEqual(len(problems), 1)
        self.assertIn("docs/living.md:1", problems[0])
        self.assertIn("policies/calibration/", problems[0])


if __name__ == "__main__":
    unittest.main()
