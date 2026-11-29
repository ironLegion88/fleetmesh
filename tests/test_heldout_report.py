import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from fleetmesh import evaluation, heldout_plan as hp, heldout_report as hr, policy_boards as pb, run_layout

import heldout_fixture as fx
from layout_fixture import make_runs

MS = 1_000_000


def jl(path, rows):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text("".join(json.dumps(r) + "\n" for r in rows))


def write_arm(directory, spec, plan, *, useful_every=1, fail_every=0, p99_ms=40, slack_ms=30, miss_every=0, control=False):
    """A minimal accepted attempt: foreground, helper and (for a treatment) requester traces with consistent digests."""
    cond = plan["conditions"][spec["condition"]]
    jobs, t0 = cond["jobs"], 10**12
    digest = {"foreground_schedule_sha256": "f", "config_sha256": "c", "policy_config_sha256": "p"}
    fg = [{"event_type": "run_start", "role": "foreground", **digest}]
    for i in range(jobs):
        rel = t0 + i * 100 * MS
        fg.append({"event_type": "foreground_release", "schedule_index": i, "monotonic_ns": rel})
        missed = miss_every and i % miss_every == 0
        fg.append({"event_type": "foreground_terminal", "schedule_index": i, "monotonic_ns": rel + 50 * MS,
                   "outcome": "missed" if missed else "completed", "reason": "LATE" if missed else None,
                   "deadline_ns": rel + 100 * MS, "physical_done_ns": rel + (100 - slack_ms) * MS,
                   "response_ns": (p99_ms if i % 50 == 0 else 30) * MS})
    fg.append({"event_type": "run_end", "outcome": "completed", "monotonic_ns": t0 + jobs * 100 * MS})
    jet = [{"event_type": "run_start", "role": "helper", "revision": "r", "session_providers": ["CUDA"],
            "transport_path": "direct", "policy_config_sha256": "p"}]
    pi = []
    if not control:
        pi = [{"event_type": "run_start", "policy": spec["policy"], "role": "requester"}]
        for i, oid in enumerate(spec["offers"]["observation_ids"][:40]):
            rid = f"{i:032x}"
            pi.append({"event_type": "offer", "request_id": rid, "observation_id": oid, "schedule_index": i})
            failed = fail_every and i % fail_every == 0
            present = oid % 2 == 0
            good = i % useful_every == 0
            det = [{"xmin": 0, "ymin": 0, "xmax": 0.1, "ymax": 0.1, "class_id": 0, "confidence": 0.9}] if present and good else (
                [] if good else [{"xmin": 0.5, "ymin": 0.5, "xmax": 0.9, "ymax": 0.9, "class_id": 0, "confidence": 0.9}])
            pi.append({"event_type": "app_terminal", "request_id": rid, "observation_id": oid,
                       "reason": "NO_FEASIBLE_ROUTE" if failed else "SUCCESS", "latency_ns": 80 * MS,
                       "winner_route": "remote", "winner_model": "tiny", "winner_detections": None if failed else det})
            jet.append({"event_type": "admission", "request_id": rid, "action": "accept" if i % 2 else "refuse",
                        "monotonic_ns": t0 + 1000 * MS + i})
        pi.append({"event_type": "run_end", "outcome": "completed"})
    jet.append({"event_type": "run_end", "outcome": "completed"})
    jl(directory / "foreground.jsonl", fg)
    jl(directory / "jetson.jsonl", jet)
    if pi:
        jl(directory / "pi.jsonl", pi)
    (directory / "clock-bound.json").write_text(json.dumps({"CLOCK_UNCERTAINTY_MS": 1.5}))


def annotations(tmp):
    images, anns = [], []
    for oid in fx.HELD:
        images.append({"id": oid, "width": 100, "height": 100})
        if oid % 2 == 0:
            anns.append({"image_id": oid, "category_id": 1, "bbox": [0, 0, 10, 10], "iscrowd": 0})
    path = Path(tmp) / "annotations.json"
    path.write_text(json.dumps({"images": images, "annotations": anns, "categories": [{"id": 1, "name": "person"}]}))
    return path


class StatsTests(unittest.TestCase):
    def test_spread_and_separation_wording(self):
        self.assertEqual(hr.spread([1, 3, None]), {"mean": 2.0, "min": 1, "max": 3, "n": 2})
        self.assertEqual(hr.spread([None]), {"mean": None, "min": None, "max": None, "n": 0})
        self.assertEqual(hr.separated([1, 2, 3]), "separated (arm above the reference in all 3 blocks)")
        self.assertEqual(hr.separated([-1, -2, -3]), "separated (arm below the reference in all 3 blocks)")
        self.assertEqual(hr.separated([1, -2, 3]), "not separated at n=3")
        self.assertEqual(hr.separated([0, 1, 2]), "not separated at n=3")
        self.assertEqual(hr.separated([1, 2]), "not separated at n=2")
        self.assertEqual(hr.separated([]), "not separated at n=0")

    def test_the_word_matches_is_never_produced(self):
        for diffs in ([1, 2, 3], [0, 0, 0], [1, -1, 1], []):
            self.assertNotIn("match", hr.separated(diffs))


class FixtureRunTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        cls.design = fx.write_design(root / "design")
        cls.plan = hp.build_plan(cls.design)
        cls.specs = {s["name"]: s for s in pb.expand_plan(cls.plan)}
        cls.rundir = root / "run"
        state = {"arms": {}}
        # MAIN arms B0, B2 and B4 in all three blocks; B4's block 3 control is missing (an excluded pair)
        for block in (1, 2, 3):
            for arm, kw in (("B0", dict(useful_every=1)), ("B2", dict(useful_every=1, p99_ms=60)),
                            ("B4", dict(useful_every=2, p99_ms=50 + block, miss_every=100 if block == 2 else 0))):
                for control in (False, True):
                    name = f"main-b{block}-{arm}" + ("-control" if control else "")
                    spec = cls.specs[name]
                    if name == "main-b3-B4-control":
                        state["arms"][name] = {"status": "failed", "stage": spec["stage"], "attempts": [
                            {"name": name, "status": "rejected", "reason": "clock rule: bound too large", "dir": f"arms/{name}"},
                            {"name": name + "-a1", "status": "failed", "reason": "correctness finding (checker failure): join: request ab12 attempt 2",
                             "dir": f"arms/{name}-a1", "correctness_finding": [{"rule": "join", "message": "request ab12 attempt 2"}]}]}
                        continue
                    write_arm(cls.rundir / "arms" / name, spec, cls.plan, control=control,
                              **({} if control else kw))
                    state["arms"][name] = {"status": "done", "stage": spec["stage"],
                                           "attempts": [{"name": name, "status": "done", "dir": f"arms/{name}"}]}
        (cls.rundir / "state.json").write_text(json.dumps(state))
        cls.ann = evaluation.load_annotations(annotations(root))
        cls.scoring = {"status": "approved", "score_threshold": 0.35, "overlap_threshold": 0.5, "person_class_id": 0}
        cls.design_json = json.loads((cls.design / "heldout-design.json").read_text())
        cls.design_json["conditions"]["MAIN"]["predicted_admission_replay"] = {"B4": {"fraction": 0.384}, "B4-onnx": {"fraction": 0.868}}
        cls.design_json["conditions"]["HEAVY"]["predicted_admission_replay"] = {"B4": {"fraction": 0.11}, "B4-onnx": {"fraction": 0.92}}
        cls.report = hr.analyse(cls.rundir, cls.plan, cls.design_json, cls.ann, cls.scoring)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def records(self, arm):
        return [r for r in self.report["records"] if r["arm"] == arm and r["condition"] == "MAIN"]

    def test_scoring_keeps_every_offered_observation_in_the_denominator(self):
        b0 = self.records("B0")[0]["requester"]
        self.assertEqual(b0["offered"], 40)
        self.assertEqual(b0["timely_useful_rate"], 1.0)
        b4 = self.records("B4")[0]["requester"]
        self.assertAlmostEqual(b4["timely_useful_rate"], 0.5)                  # every second success is wrong, over 40 offered
        self.assertEqual(self.records("B4")[0]["metrics"]["timely_useful_rate_pp"], 50.0)

    def test_pairing_gives_the_foreground_deltas(self):
        b2 = self.records("B2")[0]
        self.assertAlmostEqual(b2["metrics"]["p99_delta_ms"], 20.0)           # 60 against the control's 40 ms
        self.assertEqual(b2["metrics"]["miss_delta_pp"], 0.0)
        self.assertAlmostEqual(self.records("B4")[1]["metrics"]["miss_delta_pp"], 100 * 4 / 303, places=6)   # block 2
        self.assertEqual(b2["clock_bound_ms"], 1.5)

    def test_an_excluded_pair_is_left_out_and_listed_with_its_rule_and_finding(self):
        b4 = {r["block"]: r for r in self.records("B4")}
        self.assertFalse(b4[3]["accepted"])
        agg = self.report["aggregate"][("MAIN", "B4")]
        self.assertEqual((agg["timely_useful_rate_pp"]["n"], agg["blocks"]), (2, [1, 2]))
        rules = {(e["arm"], e["attempt"]): e for e in self.report["exclusions"]}
        self.assertIn("clock rule", rules[("main-b3-B4-control", "main-b3-B4-control")]["rule"])
        finding = rules[("main-b3-B4-control", "main-b3-B4-control-a1")]
        self.assertEqual(finding["correctness_finding"][0]["rule"], "join")

    def test_within_block_differences_use_the_blocks_where_both_arms_are_accepted(self):
        diff = hr.within_block(self.report["records"], "MAIN", "B2", "B4")
        self.assertEqual(diff["blocks"], [1, 2])                               # block 3 has no B4 pair
        self.assertEqual(diff["timely_useful_rate_pp"]["diffs"], [50.0, 50.0])
        self.assertEqual(diff["timely_useful_rate_pp"]["verdict"], "not separated at n=2")
        self.assertEqual(diff["timely_useful_rate_pp"]["mean"], 50.0)
        vs_b0 = hr.within_block(self.report["records"], "MAIN", "B2", "B0")
        self.assertEqual(vs_b0["blocks"], [1, 2, 3])
        self.assertEqual(vs_b0["p99_delta_ms"]["verdict"], "separated (arm above the reference in all 3 blocks)")

    def test_offloading_verdict_needs_no_gain_and_a_cost_in_every_block(self):
        records = self.report["records"]
        b2 = hr.within_block(records, "MAIN", "B2", "B0")          # useful rate equal to B0 (no gain), p99 +20 ms in every block
        self.assertEqual(hr.offloading_verdict(b2), "did not pay (no gain in all 3 blocks, a cost in all 3 blocks)")
        b4 = hr.within_block(records, "MAIN", "B4", "B0")          # block 3 pair excluded: only two blocks, so never 'separated'
        self.assertEqual(hr.offloading_verdict(b4), "not separated at n=2")
        gain = {"timely_useful_rate_pp": {"diffs": [1.0, -1.0, 0.0]}, "miss_delta_pp": {"diffs": [1, 1, 1]},
                "p99_delta_ms": {"diffs": [1, 1, 1]}}
        self.assertEqual(hr.offloading_verdict(gain), "not separated at n=3")
        no_cost = {"timely_useful_rate_pp": {"diffs": [-1.0, -1.0, 0.0]}, "miss_delta_pp": {"diffs": [0, 0, 0]},
                   "p99_delta_ms": {"diffs": [1, -1, 1]}}
        self.assertEqual(hr.offloading_verdict(no_cost), "not separated at n=3")

    def test_no_output_says_matches_and_b0_reports_the_control_position(self):
        text = hr.render_text(self.report)
        self.assertNotIn("matches", text.lower())
        self.assertNotIn("match", text.lower().replace("mismatch", ""))
        positions = {(r["block"], r["control_position"]) for r in self.report["b0_order_effect"]}
        self.assertEqual(positions, {(1, "first"), (2, "second"), (3, "first")})
        self.assertIn("control-position", text)

    def test_predicted_against_measured_admission(self):
        rows = {(r["condition"], r["arm"]): r for r in self.report["predicted_vs_measured"]}
        self.assertEqual(rows[("MAIN", "B4")]["predicted_replay_fraction"], 0.384)
        self.assertEqual(rows[("MAIN", "B4")]["measured_admission_fraction_per_block"], [0.5, 0.5])

    def test_outputs_are_written_to_a_new_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "analysis"
            hr.write_outputs(self.report, out)
            self.assertTrue((out / "analysis.json").exists() and (out / "key-plot-MAIN.svg").exists())
            self.assertIn("<svg", (out / "key-plot-MAIN.svg").read_text())
            self.assertIn("MAIN/B4", json.loads((out / "analysis.json").read_text())["aggregate"])
            with self.assertRaises(FileExistsError):
                hr.write_outputs(self.report, out)


class GroupedInputsTests(unittest.TestCase):
    def test_old_flat_input_paths_are_mapped_before_they_are_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "runs"
            make_runs(root, grouped=True)
            run_layout.clear_cache()
            design = root / "policies" / "heldout" / "week3-heldout-design-20261129T115318Z"
            (design / "heldout-design.json").write_text("{}")
            plan = design.parent / "plan.json"
            plan.write_text("{}")
            for name in ("annotations.json", "scoring.json"):
                (design.parent / name).write_text("{}")

            def old(path):
                return root / path.name                       # the old flat path of the same entry

            seen = {}

            def analyse(run, plan_, design_, annotations, scoring):
                seen["run"] = run
                return {}
            argv = ["--run", str(old(design)), "--plan", str(old(plan)), "--design", str(old(design)),
                    "--annotations", str(old(design.parent / "annotations.json")),
                    "--scoring", str(old(design.parent / "scoring.json")), "--out", str(Path(tmp) / "out")]
            err = io.StringIO()
            with mock.patch.object(hr, "analyse", analyse), mock.patch.object(hr, "write_outputs"), \
                    mock.patch.object(evaluation, "load_annotations"), mock.patch.object(evaluation, "load_scoring"), \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                self.assertEqual(hr.main(argv), 0)
            self.assertEqual(seen["run"], design)
            self.assertIn("runs path relocated", err.getvalue())


if __name__ == "__main__":
    unittest.main()
