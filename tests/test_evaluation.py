import copy
from pathlib import Path
import unittest

from fleetmesh import evaluation as ev

FIXTURE = Path(__file__).parent / "fixtures" / "week3-annotations.json"
TRUTH = ev.load_annotations(FIXTURE)


def det(box, confidence=0.9, class_id=0):
    return {"class_id": class_id, "confidence": confidence, "xmin": box[0], "ymin": box[1], "xmax": box[2],
            "ymax": box[3]}


class ScoringTests(unittest.TestCase):
    kw = dict(score_threshold=0.5, overlap_threshold=0.5)

    def test_present_needs_matched_noncrowd_person_at_iou_threshold(self):
        truth = TRUTH[1]                      # person at (0.1, 0.1, 0.5, 0.5)
        self.assertTrue(ev.score_image([det((0.1, 0.1, 0.5, 0.5))], truth, **self.kw)["useful"])
        self.assertFalse(ev.score_image([det((0.1, 0.1, 0.5, 0.5), confidence=0.4)], truth, **self.kw)["useful"])
        self.assertFalse(ev.score_image([det((0.1, 0.1, 0.5, 0.5), class_id=3)], truth, **self.kw)["useful"])
        self.assertFalse(ev.score_image([det((0.6, 0.6, 0.9, 0.9))], truth, **self.kw)["useful"])
        # a box with IoU 0.5: the overlap threshold decides (float-safe margins)
        half = (0.1, 0.1, 0.3, 0.5)
        self.assertTrue(ev.score_image([det(half)], truth, score_threshold=0.5, overlap_threshold=0.499)["useful"])
        self.assertFalse(ev.score_image([det(half)], truth, score_threshold=0.5, overlap_threshold=0.501)["useful"])
        self.assertEqual(ev.score_image([], truth, **self.kw)["truth"], "present")
        # image 4 uses a non-square image: boxes are normalized per axis
        self.assertTrue(ev.score_image([det((0.5, 0.0, 1.0, 1.0))], TRUTH[4], **self.kw)["useful"])

    def test_absent_needs_zero_person_alarms_and_crowd_overlap_is_ignored(self):
        self.assertEqual(ev.score_image([], TRUTH[3], **self.kw), {"truth": "absent", "useful": True,
                                                                  "person_detections": 0, "alarms": 0})
        self.assertFalse(ev.score_image([det((0.2, 0.2, 0.4, 0.4))], TRUTH[3], **self.kw)["useful"])
        self.assertTrue(ev.score_image([det((0.2, 0.2, 0.4, 0.4), class_id=3)], TRUTH[3], **self.kw)["useful"])
        # image 2 has only a crowd person region covering the image: the detection inside it is ignored
        self.assertEqual(ev.score_image([det((0.2, 0.2, 0.4, 0.4))], TRUTH[2], **self.kw)["truth"], "absent")
        self.assertTrue(ev.score_image([det((0.2, 0.2, 0.4, 0.4))], TRUTH[2], **self.kw)["useful"])

    def test_quality_table_counts_detection_and_false_alarm_per_threshold(self):
        results = {1: [det((0.1, 0.1, 0.5, 0.5), 0.8)], 3: [det((0.2, 0.2, 0.4, 0.4), 0.6)], 4: []}
        table = ev.quality_table(results, TRUTH, [0.5, 0.7, 0.9], [0.5])
        rows = {row["score_threshold"]: row for row in table}
        self.assertEqual((rows[0.5]["detection_rate"], rows[0.5]["false_alarm_rate"]), (0.5, 1.0))
        self.assertEqual((rows[0.7]["detection_rate"], rows[0.7]["false_alarm_rate"]), (0.5, 0.0))
        self.assertEqual((rows[0.9]["detection_rate"], rows[0.9]["false_alarm_rate"]), (0.0, 0.0))
        self.assertEqual((rows[0.5]["present_images"], rows[0.5]["absent_images"]), (2, 1))


JPEG = bytes([0xFF, 0xD8])


class FakeTiny:
    """Detections by JPEG bytes: image 1 is found at 0.8, image 3 gets a 0.6 false alarm."""
    def __init__(self):
        self.seen = []

    def infer(self, jpeg, max_pixels):
        self.seen.append(jpeg)
        return {JPEG + b"one": [det((0.1, 0.1, 0.5, 0.5), 0.8)], JPEG + b"three": [det((0.2, 0.2, 0.4, 0.4), 0.6)],
                JPEG + b"four": []}[jpeg], {}


class QualityRunTests(unittest.TestCase):
    def setUp(self):
        import json, tempfile
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, self.tmp, True)
        data = json.loads(FIXTURE.read_text())
        for image, name in zip(data["images"], ("one", "two", "three", "four")):
            image["file_name"] = f"{name}.jpg"
        self.annotations = self.tmp / "instances.json"
        self.annotations.write_text(json.dumps(data))
        for name in ("one", "three", "four"):                                     # image 2 is held out: never fetched
            (self.tmp / "root" / "val2017").mkdir(parents=True, exist_ok=True)
            (self.tmp / "root" / "val2017" / f"{name}.jpg").write_bytes(JPEG + name.encode())
        self.split = lambda status: self.write_split(status)

    def write_split(self, status):
        import json
        path = self.tmp / "split.json"
        path.write_text(json.dumps({"status": status, "calibration": [1, 3, 4], "held_out": [2],
                                    "calibration_seed": 5, "calibration_sha256": "c" * 64}))
        return path

    def test_a_draft_split_is_refused(self):
        with self.assertRaises(PermissionError):
            ev.run_quality(self.write_split("draft"), self.annotations, self.tmp / "root", self.tmp / "out",
                           detector=FakeTiny())
        self.assertFalse((self.tmp / "out" / "quality.json").exists())

    def test_run_scores_the_calibration_images_only_and_proposes_without_choosing(self):
        import json
        fake = FakeTiny()
        report = ev.run_quality(self.write_split("approved"), self.annotations, self.tmp / "root", self.tmp / "out",
                                scores=[0.5, 0.7, 0.9], detector=fake)
        self.assertEqual(len(fake.seen), 3)                                       # the held-out image was never read
        self.assertFalse(report["split"]["held_out_read"])
        rows = {r["score_threshold"]: r for r in report["table"]}
        self.assertEqual((rows[0.5]["present_images"], rows[0.5]["absent_images"]), (2, 1))
        self.assertEqual((rows[0.5]["detection_rate"], rows[0.5]["false_alarm_rate"]), (0.5, 1.0))
        self.assertEqual((rows[0.7]["detection_rate"], rows[0.7]["false_alarm_rate"]), (0.5, 0.0))
        self.assertEqual(report["proposal"]["score_threshold"], 0.7)              # J = 0.5 at 0.7, -0.5 at 0.5, 0 at 0.9
        self.assertIn("never applied automatically", report["proposal"]["rule"])
        self.assertEqual(json.loads((self.tmp / "out" / "quality.json").read_text())["table"], report["table"])
        manifest = json.loads((self.tmp / "out" / "calibration-dataset.json").read_text())
        self.assertEqual([i["id"] for i in manifest["images"]], [1, 3, 4])
        self.assertEqual(manifest["images"][0]["sha256"], __import__("hashlib").sha256(JPEG + b"one").hexdigest())
        text = (self.tmp / "out" / "quality.txt").read_text()
        self.assertIn("Layer: workstation Tiny detector, CPU provider", text)
        self.assertIn("Proposal (owner decides): score threshold 0.7", text)

    def test_missing_images_are_fetched_and_verified_as_jpeg(self):
        import io
        (self.tmp / "root" / "val2017" / "one.jpg").unlink()
        calls = []

        class Response(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        def opener(url, timeout):
            calls.append(url)
            return Response(JPEG + b"one")

        ev.run_quality(self.write_split("approved"), self.annotations, self.tmp / "root", self.tmp / "out",
                       scores=[0.5], detector=FakeTiny(), opener=opener, base_url="http://x/")
        self.assertEqual(calls, ["http://x/val2017/one.jpg"])
        (self.tmp / "root" / "val2017" / "one.jpg").unlink()
        with self.assertRaises(ValueError):
            ev.run_quality(self.write_split("approved"), self.annotations, self.tmp / "root", self.tmp / "out",
                           scores=[0.5], detector=FakeTiny(), opener=lambda url, timeout: Response(b"<html>"))


def offer(rid, index=0):
    return {"event_type": "offer", "request_id": rid, "schedule_index": index}


def terminal(rid, reason, obs=1, **extra):
    return {"event_type": "app_terminal", "request_id": rid, "observation_id": obs, "reason": reason,
            "outcome": "success" if reason == "SUCCESS" else "failure", "latency_ns": 1000, **extra}


class SummaryTests(unittest.TestCase):
    def test_rates_use_all_offered_including_overflow_and_no_route(self):
        reasons = ["SUCCESS", "SUCCESS", "REQUESTER_OVERFLOW", "NO_FEASIBLE_ROUTE", "DEADLINE_MISSED"]
        pi = []
        for n, reason in enumerate(reasons):
            rid = f"{n:032x}"
            pi += [offer(rid, n), terminal(rid, reason, winner_route="local", winner_model="tiny",
                                           winner_detections=[det((0.1, 0.1, 0.5, 0.5))] if n == 0 else [])]
        scored = ev.score_trace(pi, TRUTH, {"score_threshold": 0.5, "overlap_threshold": 0.5, "person_class_id": 0})
        summary = ev.summarize_requester(pi, scored=scored)
        self.assertEqual(summary["offered"], 5)
        self.assertEqual(summary["timely_valid"], 2)
        self.assertAlmostEqual(summary["timely_valid_rate"], 0.4)
        self.assertEqual(summary["timely_useful"], 1)           # the second SUCCESS has no person detection
        self.assertAlmostEqual(summary["timely_useful_rate"], 0.2)
        self.assertAlmostEqual(summary["rates_over_offered"]["NO_FEASIBLE_ROUTE"], 0.2)
        self.assertAlmostEqual(summary["rates_over_offered"]["REQUESTER_OVERFLOW"], 0.2)
        self.assertIsNone(ev.summarize_requester(pi)["timely_useful_rate"])    # no scoring, no useful rate


def fg_release(index, release=0, deadline=100, mono=0):
    return {"event_type": "foreground_release", "schedule_index": index, "release_ns": release,
            "deadline_ns": deadline, "monotonic_ns": mono}


def fg_terminal(index, outcome="on_time", reason=None, done=50, deadline=100, response=None, mono=0):
    row = {"event_type": "foreground_terminal", "schedule_index": index, "outcome": outcome, "reason": reason,
           "deadline_ns": deadline, "monotonic_ns": mono}
    if done is not None:
        row.update(physical_done_ns=done, response_ns=response if response is not None else done)
    return row


class ForegroundTests(unittest.TestCase):
    def test_foreground_miss_rate_counts_late_overflow_failure_and_not_completed(self):
        rows = [fg_terminal(0), fg_terminal(1, "missed", "LATE", done=120),
                fg_terminal(2, "missed", "OVERFLOW", done=None), fg_terminal(3, "missed", "EXECUTION_FAILED", done=None)]
        summary = ev.foreground_summary(rows, scheduled_jobs=6)       # jobs 4 and 5 never terminated
        self.assertEqual(summary["misses"], {"LATE": 1, "OVERFLOW": 1, "EXECUTION_FAILED": 1, "NOT_COMPLETED": 2})
        self.assertAlmostEqual(summary["miss_rate"], 5 / 6)
        self.assertEqual(summary["min_slack_ns"], -20)               # negative slack is kept in analysis output


def arm(done_by_index, borrowed=(), *, link=None, digest="a" * 64, policy_digest="b" * 64, revision="r1",
        jetson_extra=None):
    fg = [{"event_type": "run_start", "foreground_schedule_sha256": digest, "config_sha256": "c" * 64,
           "policy_config_sha256": policy_digest, "monotonic_ns": 0}]
    for i, done in enumerate(done_by_index):
        fg += [fg_release(i, mono=i * 100), fg_terminal(i, "on_time" if done < 100 else "missed",
                                                         None if done < 100 else "LATE", done=done, mono=i * 100 + done)]
    fg.append({"event_type": "run_end", "monotonic_ns": 10_000})
    jet = [{"event_type": "run_start", "revision": revision, "session_providers": ["FakeProvider"],
            "link_condition": link, "transport_path": "loopback", "policy_config_sha256": policy_digest,
            "monotonic_ns": 0}]
    jet += [{"event_type": kind, "monotonic_ns": at, "action": "refuse"} for kind, at in borrowed]
    jet += jetson_extra or []
    return {"foreground": fg, "jetson": jet}


class PairTests(unittest.TestCase):
    def test_pair_delta_pp_and_control_with_borrowing_is_rejected(self):
        treatment = arm([50, 120, 50, 50], [("admission", 150)])
        control = arm([50, 50, 50, 50])
        result = ev.pair(treatment, control, policy="B3", scheduled_jobs=4)
        self.assertAlmostEqual(result["delta_pp"], 25.0)
        with self.assertRaisesRegex(ValueError, "control has borrowed activity"):
            ev.pair(treatment, arm([50, 50, 50, 50], [("dispatch", 150)]), policy="B3", scheduled_jobs=4)
        # activity outside the foreground window does not count against the control
        ev.pair(treatment, arm([50, 50, 50, 50], [("admission", 99_999)]), policy="B3", scheduled_jobs=4)

    def test_pair_accepts_all_refused_treatment_as_borrowing_activity(self):
        treatment = arm([50, 50], [("admission", 10), ("admission", 20)])      # every attempt refused: no dispatch
        self.assertEqual(ev.pair(treatment, arm([50, 50]), policy="B3", scheduled_jobs=2)["delta_pp"], 0)
        with self.assertRaisesRegex(ValueError, "no borrowed activity"):
            ev.pair(arm([50, 50]), arm([50, 50]), policy="B3", scheduled_jobs=2)
        ev.pair(arm([50, 50]), arm([50, 50]), policy="B0", scheduled_jobs=2)   # B0 needs none

    def test_pair_reports_tail_deltas_and_minimum_slack(self):
        treatment = arm([60, 70, 90, 95], [("admission", 5)])
        control = arm([50, 50, 50, 50])
        result = ev.pair(treatment, control, policy="B4", scheduled_jobs=4)
        self.assertAlmostEqual(result["p95_delta_ms"], (95 - 50) / 1e6)
        self.assertAlmostEqual(result["p99_delta_ms"], (95 - 50) / 1e6)
        self.assertEqual(result["min_slack_ns"], {"treatment": 5, "control": 50})
        self.assertEqual(result["delta_pp"], 0)

    def test_pair_requires_matching_schedule_link_and_digests(self):
        base = dict(policy="B3", scheduled_jobs=2)
        treatment = arm([50, 50], [("admission", 5)])
        for name, other in (("schedule", arm([50, 50], digest="d" * 64)),
                            ("link", arm([50, 50], link="wifi")),
                            ("policy digest", arm([50, 50], policy_digest="e" * 64)),
                            ("revision", arm([50, 50], revision="r2"))):
            with self.assertRaises(ValueError, msg=name):
                ev.pair(treatment, other, **base)
        ev.pair(treatment, arm([50, 50]), **base)

    def test_losing_work_counts_the_pi_lane_as_well_as_the_jetson(self):
        rid = lambda n: f"{n:032x}"
        pi = []
        for n in (1, 2):
            pi += [offer(rid(n), n), terminal(rid(n), "SUCCESS", winner_route="local" if n == 1 else "remote")]
        pi += [{"event_type": "work_end", "request_id": rid(1), "service_ns": 10},      # won locally
               {"event_type": "work_end", "request_id": rid(2), "service_ns": 30}]      # local ran, remote won
        jetson = [{"event_type": "work_end", "request_id": rid(1), "service_ns": 5},    # remote lost
                  {"event_type": "work_end", "request_id": rid(2), "service_ns": 7}]    # remote won
        losing = ev.summarize_requester(pi, jetson)["losing_work"]
        self.assertEqual(losing["jetson"], {"count": 1, "service_ns": 5})
        self.assertEqual(losing["pi"], {"count": 1, "service_ns": 30})
        self.assertEqual((losing["count"], losing["service_ns"]), (2, 35))


class SweepManifestSplitTests(unittest.TestCase):
    def test_sweep_keeps_every_point_and_selects_nothing(self):
        points = [{"point": f"A{n}", "repeat": 1, "allowance_ms": n, "delta_pp": 0.0, "p95_delta_ms": float(n),
                   "layer": "x", "min_slack_ns": {"treatment": 1, "control": 2}} for n in (0, 100, 200)]
        table = ev.sweep(points)
        self.assertEqual([p["point"] for p in table["points"]], ["A0", "A100", "A200"])
        self.assertIsNone(table["selected"])
        self.assertNotIn("best", str(table).lower())
        self.assertEqual(len(ev.sweep_csv(table).splitlines()), 4)

    def test_sweep_rows_carry_every_helper_refusal_reason(self):
        table = ev.sweep([{"point": "A200", "layer": "x", "helper_refusals": {"DEDUP_LIMIT": 87}}])
        self.assertEqual(table["points"][0]["helper_refusals"], {"DEDUP_LIMIT": 87})
        self.assertIn("DEDUP_LIMIT", ev.sweep_text(table, "t"))

    def test_manifest_pairs_each_policy_arm_with_a_control_and_balances_order(self):
        manifest = ev.build_manifest({"seed": 7, "blocks": 4})
        self.assertEqual(manifest["status"], "draft")
        by_pair = {}
        for arm_ in manifest["arms"]:
            by_pair.setdefault(arm_["pair"], []).append(arm_)
        self.assertEqual(len(by_pair), 4 * 6)
        for members in by_pair.values():
            self.assertEqual(sorted(m["kind"] for m in members), ["control", "policy"])
        for block in range(1, 5):
            policies = [a["policy"] for a in manifest["arms"] if a["block"] == block and a["kind"] == "policy"]
            self.assertEqual(sorted(policies), ["B0", "B1", "B2", "B3", "B4", "B5"])
        control_first = [members[0]["kind"] == "control" for members in by_pair.values()]
        self.assertEqual(sum(control_first), len(control_first) // 2)
        self.assertEqual(ev.build_manifest({"seed": 7, "blocks": 4}), manifest)      # deterministic
        self.assertEqual(manifest["pending"]["held_out_split"], "pending")
        self.assertEqual(manifest["digests"]["dataset_sha256"], "pending")

    def test_split_is_deterministic_and_disjoint(self):
        ids = list(range(1, 101))
        a = ev.split(ids, seed=3, calibration=20, held_out=30, exclude=[1, 2, 3])
        self.assertEqual(a, ev.split(ids, seed=3, calibration=20, held_out=30, exclude=[1, 2, 3]))
        self.assertFalse(set(a["calibration"]) & set(a["held_out"]))
        self.assertFalse({1, 2, 3} & (set(a["calibration"]) | set(a["held_out"])))
        self.assertNotEqual(a["calibration"], ev.split(ids, seed=4, calibration=20, held_out=30)["calibration"])
        self.assertEqual(a["status"], "draft")
        with self.assertRaises(ValueError):
            ev.split(ids, seed=3, calibration=90, held_out=30)

    def test_split_leaves_out_crowd_only_images_and_keeps_profiling_images_out_of_held_out(self):
        self.assertEqual(ev.crowd_only_ids(TRUTH), [2])                        # image 2 has only a crowd person region
        ids = list(range(1, 201))
        profiling = list(range(1, 61))
        crowd = [70, 71, 72]
        out = ev.split(ids, seed=11, calibration=40, held_out=60, held_out_seed=12, calibration_only=profiling,
                       crowd_only=crowd, exclude=[100, 101], status="approved")
        self.assertEqual(out["status"], "approved")
        self.assertFalse(set(out["held_out"]) & set(profiling))                 # calibration only
        self.assertTrue(set(out["calibration"]) & set(profiling))               # but allowed in calibration
        used = set(out["calibration"]) | set(out["held_out"])
        self.assertFalse(used & set(crowd) | used & {100, 101})
        self.assertEqual((out["excluded_crowd_only"], out["calibration_only"]), (crowd, profiling))
        self.assertEqual((len(out["calibration"]), len(out["held_out"]), out["eligible"]), (40, 60, 195))
        # distinct seeds: the held-out order comes from its own seed
        same = ev.split(ids, seed=11, calibration=40, held_out=60, calibration_only=profiling, crowd_only=crowd,
                        exclude=[100, 101])
        self.assertEqual(same["calibration"], out["calibration"])
        self.assertNotEqual(same["held_out"], out["held_out"])
        with self.assertRaises(ValueError):
            ev.split(ids, seed=11, calibration=40, held_out=60, held_out_seed=11)
        with self.assertRaises(ValueError):                                     # too few images outside the profiling set
            ev.split(ids, seed=11, calibration=40, held_out=150, calibration_only=profiling)

    def test_split_cli_reads_annotations_smoke_and_profiling_manifests(self):
        import contextlib, io, json, tempfile
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            smoke = tmp / "smoke.json"
            smoke.write_text(json.dumps({"images": [{"id": 1}]}))
            profiling = tmp / "profiling.json"
            profiling.write_text(json.dumps({"images": [{"id": 3}]}))
            out = tmp / "split.json"
            with contextlib.redirect_stdout(io.StringIO()):
                ev.main(["split", "--annotations", str(FIXTURE), "--seed", "2", "--held-out-seed", "5",
                         "--calibration", "1", "--held-out", "1", "--exclude-manifest", str(smoke),
                         "--calibration-only-manifest", str(profiling), "--status", "approved", "--out", str(out)])
            result = json.loads(out.read_text())
        self.assertEqual(result["excluded"], [1])
        self.assertEqual(result["excluded_crowd_only"], [2])
        self.assertEqual(result["calibration_only"], [3])
        self.assertEqual(result["held_out"], [4])                              # 1 and 2 are out, 3 is calibration only
        self.assertEqual(result["calibration"], [3])                           # calibration may take a profiling image


if __name__ == "__main__":
    unittest.main()
