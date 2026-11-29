"""Tests for the evidence reproduction tool (small synthetic fixtures; real evidence is optional and read-only)."""
import contextlib
import hashlib
import io
import json
import tempfile
import unittest
import uuid
from pathlib import Path

from fleetmesh import reproduce as R, run_layout

from layout_fixture import make_runs


def write_jsonl(path, rows, encoding="utf-8"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding=encoding)


def make_trace(count=10, period_ns=100_000_000, latency_ns=50_000_000, refuse_every=0):
    """A valid replay trace (foreground kind, so no RPC fields are required)."""
    run_id = uuid.uuid4().hex
    start = 1_000_000_000
    run = {"event": "profile_run", "kind": "foreground", "run_id": run_id, "job_count": count, "start_ns": start,
           "start_at_unix_ns": 5, "in_flight_cap": 2, "deadline_ns": 100_000_000, "workers": 1}
    rows, statuses = [run], []
    for i in range(count):
        release = start + i * period_ns
        base = {"run_id": run_id, "request_id": uuid.uuid4().hex, "index": i, "offset_ns": i * period_ns,
                "observation_id": i, "jpeg_sha256": "ab" * 32, "release_ns": release, "handled_ns": release}
        status = "RESOURCE_EXHAUSTED" if refuse_every and i % refuse_every == refuse_every - 1 else "OK"
        statuses.append(status)
        rows.append({"event": "profile_offer", **base, "in_flight_after_offer": 1})
        rows.append({"event": "profile_outcome", **base, "status": status, "completed_ns": release + latency_ns})
    end = {"event": "profile_end", "run_id": run_id, "offer_count": count, "outcome_count": count,
           "statuses": {s: statuses.count(s) for s in set(statuses)}, "ended_ns": start + count * period_ns + latency_ns,
           "ended_unix_ns": 10}
    rows.append(end)
    return rows


def tracking(mono_s, ref_id="C0A83214", system_time=1e-5, freq=20.0, skew=0.5, ref_time=1e9 - 5.0, dispersion=6e-5, delay=2.6e-4):
    csv = ",".join([ref_id, "192.168.50.20", "3", str(ref_time), str(system_time), "1e-6", "1e-6", str(freq), "0.1",
                    str(skew), str(delay), str(dispersion), "1.0", "Normal"])
    mono = int(mono_s * 1e9)
    return {"kind": "tracking", "label": "x", "phase": "during", "host": "h", "boot_id": "b", "wall_ns_start": mono + 10**18,
            "mono_ns_start": mono, "wall_ns_end": mono + 10**18 + 1000, "mono_ns_end": mono + 1000, "span_ns": 1000,
            "tracking_csv": csv}


class Primitives(unittest.TestCase):
    def test_nearest_rank_percentile(self):
        values = list(range(1, 101))
        self.assertEqual((R.pct(values, 50), R.pct(values, 95), R.pct(values, 99)), (50, 95, 99))
        self.assertEqual(R.pct([3, 1, 2], 50), 2)
        self.assertEqual(R.median([5, 1, 3]), 3)
        self.assertEqual(R.median([1, 2, 3, 4]), 2.5)

    def test_reads_utf8_bom_and_utf16(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, encoding in (("a.json", "utf-8-sig"), ("b.json", "utf-16"), ("c.json", "utf-8")):
                (Path(tmp) / name).write_text(json.dumps({"x": 1}), encoding=encoding)
                self.assertEqual(R.read_json(Path(tmp) / name), {"x": 1}, name)

    def test_quote_judging_uses_the_quoted_precision(self):
        self.assertTrue(R.judge(R.eq("s", 24.8, 1), 24.78))
        self.assertFalse(R.judge(R.eq("s", 4.0, 1), 4.0617))
        self.assertTrue(R.judge(R.eq("s", 4.0, 0), 4.0617))
        self.assertTrue(R.judge(R.rng("s", 57, 60, 0), [57.3, 59.2, 60.1]))
        self.assertFalse(R.judge(R.rng("s", 62, 65, 0), [60.8, 64.2, 65.0]))
        self.assertTrue(R.judge(R.lst("s", [97, 87], 0), [97, 87]))
        self.assertFalse(R.judge(R.lst("s", [97, 87], 0), [97]))
        self.assertTrue(R.judge(R.le("s", 0.3), 0.2))
        self.assertFalse(R.judge(R.le("s", 0.3), 1.4))
        self.assertTrue(R.judge(R.exact("s", {"OK": 3}), {"OK": 3}))
        self.assertFalse(R.judge(R.eq("s", 3, 0), {"OK": 3}))

    def test_report_statuses(self):
        report = R.Report()
        report.add("g", "a", "ok", 1.0, quotes=[R.eq("q", 1.0, 1)])
        report.add("g", "b", "bad", 2.0, quotes=[R.eq("q", 3.0, 1)])
        report.add("g", "c", "info", 5)
        report.missing("g", "gone")
        self.assertEqual(report.counts(), {"PASS": 1, "MISMATCH": 1, "NOTE": 1, "MISSING": 1})

    def test_saved_windows_map_under_the_evidence_root(self):
        root = Path("/evidence")
        windows = r"D:\Ashoka\Final Project\fleetmesh\runs\week1-x\t\pi\clock-pi.jsonl"
        self.assertEqual(R.resolve_clock_path(windows, Path("/elsewhere"), root), root / "week1-x/t/pi/clock-pi.jsonl")
        self.assertEqual(R.resolve_clock_path("pi.jsonl", Path("/evidence/run"), root), Path("/evidence/run/pi.jsonl"))
        with self.assertRaises(R.MissingEvidence):
            R.resolve_clock_path("C:/somewhere/else/pi.jsonl", Path("/x"), root)


class Replay(unittest.TestCase):
    def test_replay_recomputes_rates_and_percentiles(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "remote.jsonl"
            write_jsonl(path, make_trace(count=10, refuse_every=5))
            result = R.replay(path)
        self.assertEqual(result["offered"], 10)
        self.assertEqual(result["statuses"], {"OK": 8, "RESOURCE_EXHAUSTED": 2})
        self.assertAlmostEqual(result["offered_per_s"], 10.0)
        self.assertEqual(result["p50"], 50.0)
        self.assertEqual(result["p99"], 50.0)

    def test_replay_rejects_an_inconsistent_trace(self):
        rows = make_trace(count=4)
        rows[-1]["offer_count"] = 3
        with tempfile.TemporaryDirectory() as tmp:
            write_jsonl(Path(tmp) / "r.jsonl", rows)
            with self.assertRaises(ValueError):
                R.replay(Path(tmp) / "r.jsonl")

    def test_trials_use_the_accepted_attempt_and_skip_failed_ones(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "load"
            for name, summary in (("b1-normal-p125-w4", False), ("b1-normal-p125-w4-a2", True), ("b2-normal-p125-w4", True),
                                  ("b1-constrained-p125-w4", True), ("ramp-r1", True)):
                (root / name).mkdir(parents=True)
                if summary:
                    (root / name / "remote-summary.json").write_text("{}")
            chosen, notes = R.trials(R.Evidence(tmp), "load", "normal")
        self.assertEqual({k: v.name for k, v in chosen.items()},
                         {("b1", "p125"): "b1-normal-p125-w4-a2", ("b2", "p125"): "b2-normal-p125-w4"})
        self.assertTrue(any("b1-normal-p125-w4" in n and "failed" in n for n in notes))

    def test_pooled_sweep_row(self):
        trials = [{"ok": 9, "offered": 10, "offered_per_s": 8.0, "ok_per_s": 7.0, "statuses": {"OK": 9, "OVERFLOW": 1},
                   "p50": 10.0, "p95": 20.0, "p99": 30.0},
                  {"ok": 10, "offered": 10, "offered_per_s": 8.0, "ok_per_s": 9.0, "statuses": {"OK": 10},
                   "p50": 30.0, "p95": 40.0, "p99": 50.0},
                  {"ok": 10, "offered": 10, "offered_per_s": 8.0, "ok_per_s": 8.0, "statuses": {"OK": 10},
                   "p50": 20.0, "p95": 30.0, "p99": 40.0}]
        row = R.pooled(trials)
        self.assertAlmostEqual(row["ok_per_s"], 8.0)
        self.assertAlmostEqual(row["success_pct"], 100 * 29 / 30)
        self.assertEqual((row["p50"], row["p95"], row["p99"]), (20.0, 30.0, 40.0))
        self.assertEqual(row["failures"], {"OVERFLOW": 1})


class CrossProvider(unittest.TestCase):
    def test_smoke_diff_matches_boxes_one_to_one(self):
        def box(conf, shift=0.0, cls=1):
            return {"class_id": cls, "confidence": conf, "xmin": 0.1 + shift, "ymin": 0.1, "xmax": 0.5, "ymax": 0.5}
        left = {1: [box(0.9), box(0.8, 0.2, 2)], 2: []}
        right = {1: [box(0.8004, 0.2001, 2), box(0.9002)], 2: []}
        diff = R.smoke_diff(left, right)
        self.assertEqual(diff["unmatched"], 0)
        self.assertAlmostEqual(diff["conf"], 0.0004)
        self.assertAlmostEqual(diff["coord"], 0.0001)
        self.assertEqual(R.smoke_diff({1: [box(0.9)]}, {1: []})["unmatched"], 1)


class Clock(unittest.TestCase):
    def build(self, tmp):
        root = Path(tmp)
        window = root / "trial"
        client = [tracking(5 * i, freq=26.0, skew=1.0) for i in range(8)]
        reference = [tracking(5 * i, system_time=1e-8, freq=10.0, skew=0.0, dispersion=0.0, delay=0.0, ref_id="7F7F0101") for i in range(8)]
        write_jsonl(window / "pi.jsonl", client)
        write_jsonl(window / "jetson.jsonl", reference)
        arguments = {"mode": "local", "client": "pi.jsonl", "reference": "jetson.jsonl", "comparison_ppm": 10.0,
                     "expect_source": None, "phases": "during", "timing_margin_ms": None}
        return root, window, arguments

    def test_window_recomputation_matches_then_detects_tampering(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, window, arguments = self.build(tmp)
            result, _ = R.recompute_bound(window / "pi.jsonl", window / "jetson.jsonl", arguments)
            self.assertIn(result["CLOCK_UNCERTAINTY_MS"], (1, 2))
            self.assertTrue(result["meets_5ms"])
            (window / "clock-bound.json").write_text(json.dumps(result | {"arguments": arguments}))
            report = R.Report()
            self.assertTrue(R.clock_window(report, R.Evidence(root), window / "clock-bound.json")["match"])
            tampered = result | {"arguments": arguments, "CLOCK_UNCERTAINTY_MS": 4}
            (window / "clock-bound.json").write_text(json.dumps(tampered))
            self.assertFalse(R.clock_window(report, R.Evidence(root), window / "clock-bound.json")["match"])

    def test_missing_raw_samples_is_missing_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, window, arguments = self.build(tmp)
            (window / "pi.jsonl").unlink()
            (window / "clock-bound.json").write_text(json.dumps({"arguments": arguments, "CLOCK_UNCERTAINTY_MS": 1,
                                                                 "meets_5ms": True, "total_s": 0.001}))
            with self.assertRaises(R.MissingEvidence):
                R.clock_window(R.Report(), R.Evidence(root), window / "clock-bound.json")


class WholeTool(unittest.TestCase):
    def snapshot(self, root):
        return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(Path(root).rglob("*")) if p.is_file()}

    def test_empty_evidence_fails_loudly_and_writes_nothing_into_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, out = Path(tmp) / "runs", Path(tmp) / "out"
            root.mkdir()
            (root / "unrelated.txt").write_text("keep")
            before = self.snapshot(root)
            with contextlib.redirect_stdout(io.StringIO()) as printed:
                code = R.main(["--evidence-root", str(root), "--out-dir", str(out), "--report-data", str(Path(tmp) / "none.json"),
                               "--deck-data", str(Path(tmp) / "none2.json")])
            self.assertEqual(code, 1)
            self.assertIn("MISSING", printed.getvalue())
            self.assertEqual(self.snapshot(root), before)
            payload = json.loads((out / "reproduction.json").read_text())
            groups = {c["group"] for c in payload["claims"] if c["status"] == "MISSING"}
            self.assertTrue({"warm", "cuda", "xprov", "clock", "load", "paired", "week2"} <= groups)
            self.assertTrue((out / "reproduction.md").read_text().startswith("# Reproduction"))

    def test_nonexistent_root_is_missing_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            with contextlib.redirect_stdout(io.StringIO()):
                code = R.main(["--evidence-root", str(Path(tmp) / "nope"), "--out-dir", str(Path(tmp) / "out")])
            self.assertEqual(code, 1)

    def test_refuses_to_write_inside_an_existing_run_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "runs"
            (root / "week1-x").mkdir(parents=True)
            with contextlib.redirect_stderr(io.StringIO()):
                code = R.main(["--evidence-root", str(root), "--out-dir", str(root / "week1-x" / "reproduce")])
            self.assertEqual(code, 2)
            self.assertFalse((root / "week1-x" / "reproduce").exists())


class GroupedRoot(unittest.TestCase):
    """The tool finds its inputs by run ID in a grouped root and in the flat twin, and reports the same sources."""

    def roots(self, tmp):
        flat, grouped = Path(tmp) / "flat", Path(tmp) / "grouped"
        make_runs(flat, grouped=False)
        make_runs(grouped, grouped=True)
        return flat, grouped

    def test_need_and_rel_work_in_both_layouts_and_agree(self):
        with tempfile.TemporaryDirectory() as tmp:
            flat, grouped = self.roots(tmp)
            name = "week1-load-pilot-20261126T214615Z"
            for root in (flat, grouped):
                ev = R.Evidence(root)
                path = ev.need(name, "sub", "data.txt")
                self.assertEqual(path.read_text(), f"data of {name}\n")
                self.assertEqual(ev.rel(path), f"{name}/sub/data.txt")
            self.assertEqual(R.Evidence(grouped).need(name), grouped / "foundations" / "load" / name)
            with self.assertRaises(R.MissingEvidence):
                R.Evidence(grouped).need("week1-nothing-20261126T000000Z")
            with self.assertRaises(R.MissingEvidence):
                R.Evidence(grouped).need(name, "absent.json")

    def test_a_saved_flat_clock_path_maps_into_a_group(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, grouped = self.roots(tmp)
            name = "week1-load-pilot-20261126T214615Z"
            saved = r"D:\Ashoka\Final Project\fleetmesh\runs" + "\\" + name + r"\sub\data.txt"
            self.assertEqual(R.resolve_clock_path(saved, Path("/elsewhere"), grouped), grouped / "foundations/load" / name / "sub/data.txt")
            doubled = saved.replace(chr(92), chr(92) * 2)
            self.assertEqual(R.resolve_clock_path(doubled, Path("/elsewhere"), grouped), grouped / "foundations/load" / name / "sub/data.txt")
            self.assertEqual(R.resolve_clock_path("pi.jsonl", grouped / "x", grouped), grouped / "x" / "pi.jsonl")

    def test_the_output_guard_allows_a_new_run_in_the_reproduction_group(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, grouped = self.roots(tmp)
            self.assertFalse(R.inside_evidence(grouped, grouped / "reproduction" / "reproduce-20261201T000000Z"))
            self.assertFalse(R.inside_evidence(grouped, Path(tmp) / "elsewhere"))
            run = grouped / "foundations" / "load" / "week1-load-pilot-20261126T214615Z"
            for refused in (run, run / "reproduce", grouped, grouped / "foundations", grouped / "foundations" / "load",
                            grouped / "reproduction"):
                self.assertTrue(R.inside_evidence(grouped, refused), refused)

    def test_main_refuses_a_group_folder_and_a_run_in_a_grouped_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, grouped = self.roots(tmp)
            run = grouped / "foundations" / "load" / "week1-load-pilot-20261126T214615Z"
            for target in (grouped / "foundations" / "load", run / "reproduce", grouped):
                with contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(R.main(["--evidence-root", str(grouped), "--out-dir", str(target)]), 2)

    def test_a_grouped_root_without_evidence_reports_it_missing_and_writes_to_a_new_group_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, grouped = self.roots(tmp)
            out = grouped / "reproduction" / "reproduce-20261201T000000Z"
            with contextlib.redirect_stdout(io.StringIO()):
                code = R.main(["--evidence-root", str(grouped), "--out-dir", str(out)])
            self.assertEqual(code, 1)                       # the synthetic runs lack the real IDs
            self.assertTrue((out / "reproduction.json").is_file())


def tree_hashes(root):
    return {str(p): (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
            for p in sorted(Path(root).rglob("*")) if p.is_file()}


class NoWritesIntoEvidence(unittest.TestCase):
    def test_b01_comparison_leaves_the_run_directory_untouched(self):
        def terminal(route, conf):
            return [{"event_type": "offer", "request_id": "r", "schedule_index": 0},
                    {"event_type": "app_terminal", "request_id": "r", "winner_route": route,
                     "winner_detections": [{"class_id": 1, "confidence": conf, "xmin": 0.1, "ymin": 0.1, "xmax": 0.5, "ymax": 0.5}]}]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "week2-direct-x"
            results = []
            for name, route, conf in (("F0a", "local", 0.9), ("F0b", "remote", 0.9002)):
                write_jsonl(root / "scenarios" / f"{name}-B01-r1" / "pi.jsonl", terminal(route, conf))
                results.append({"scenario": name, "dir": f"scenarios\{name}-B01-r1"})
            before = tree_hashes(root)
            summary = R.pure_b01(root, results)
            self.assertTrue(summary["pass"])
            self.assertAlmostEqual(summary["max_abs_diff"], 0.0002, places=6)
            self.assertEqual(tree_hashes(root), before)
            self.assertFalse((root / "b01-compare.json").exists())


REAL = R.default_root()


def evidence_present():
    """The saved evidence is local only. Skip when the root is missing or empty, never because runs moved into groups."""
    return REAL.is_dir() and any(REAL.iterdir())


@unittest.skipUnless(evidence_present(), "saved evidence is not present (ignored, local only)")
class RealEvidence(unittest.TestCase):
    def test_no_file_under_any_week2_run_changes(self):
        runs = [p for p in run_layout.iter_runs(REAL, "week2-") if p.is_dir()]
        self.assertGreaterEqual(len(runs), 40)
        before = {str(d): tree_hashes(d) for d in runs}
        before_top = [(e.group, e.name) for e in run_layout.iter_entries(REAL)]
        R.run(REAL)
        self.assertEqual({str(d): tree_hashes(d) for d in runs}, before)
        self.assertEqual([(e.group, e.name) for e in run_layout.iter_entries(REAL)], before_top)

    def test_real_evidence_is_complete_and_unchanged(self):
        pilots = [p for p in run_layout.iter_runs(REAL, "week1-load-pilot-") if p.is_dir()]
        files = [f for p in pilots for f in p.glob("*.json")]
        self.assertTrue(files, "no load pilot summaries found")
        before = {f: f.stat().st_mtime_ns for f in files}
        report = R.run(REAL)
        counts = report.counts()
        self.assertNotIn("MISSING", counts, [r["claim"] for r in report.rows if r["status"] == "MISSING"])
        self.assertGreater(counts.get("PASS", 0), 250)
        self.assertEqual({f: f.stat().st_mtime_ns for f in files}, before)
        by_id = {r["id"]: r for r in report.rows}
        self.assertNotIn("MISMATCH", counts, [r["claim"] for r in report.rows if r["status"] == "MISMATCH"])
        self.assertEqual(by_id["warm.pi.tiny.t4.CPU.service.p50"]["status"], "PASS")
        self.assertEqual(by_id["week2.cumulative.scenarios"]["value"], 31)


if __name__ == "__main__":
    unittest.main()
