from itertools import product
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from fleetmesh.foreground import (ForegroundCore, StatePublisher, check_stale_bound, check_test_hooks,
                                  encode_snapshot, is_miss, load_script, min_release_gap)

D = 100


class Rig:
    def __init__(self, cap=2, deadline=D, estimate=30):
        self.now, self.events = 0, []
        self.core = ForegroundCore(deadline_ns=deadline, cap=cap, service_estimate_ns=estimate,
                                   clock=lambda: self.now, emit=lambda e, **f: self.events.append((e, f)))

    def event(self, name, **match):
        return [f for e, f in self.events if e == name and all(f.get(k) == v for k, v in match.items())]

    def release(self, index, release_ns, at=None):
        if at is not None:
            self.now = at
        return self.core.release(index, 100 + index, f"{index:02x}" * 32, release_ns)

    def run(self, job, done, **kw):
        self.now = done
        self.core.finish(job, done, **kw)


class CoreTests(unittest.TestCase):
    def test_releases_follow_schedule_and_deadline(self):
        rig = Rig()
        self.assertTrue(rig.release(0, 1000, at=1004))
        self.assertTrue(rig.release(1, 1200, at=1203))
        first, second = rig.event("foreground_release")
        self.assertEqual((first["release_ns"], first["deadline_ns"], first["handled_ns"], first["backlog"],
                          first["admitted"]), (1000, 1100, 1004, 0, True))
        self.assertEqual((second["release_ns"], second["deadline_ns"], second["handled_ns"], second["backlog"]),
                         (1200, 1300, 1203, 1))
        self.assertEqual((first["schedule_index"], first["observation_id"]), (0, 100))
        job = rig.core.start_next()
        self.assertEqual((job.index, job.deadline_ns, job.dispatch_ns), (0, 1100, 1203))

    def test_overflow_at_cap_is_a_miss_without_execution(self):
        rig = Rig(cap=2)
        self.assertEqual([rig.release(i, 0) for i in range(3)], [True, True, False])
        (overflow,) = rig.event("foreground_terminal")
        self.assertEqual((overflow["schedule_index"], overflow["outcome"], overflow["reason"]), (2, "missed", "OVERFLOW"))
        self.assertNotIn("dispatch_ns", overflow)
        self.assertEqual(rig.event("foreground_release", schedule_index=2)[0]["backlog"], 2)
        started = [rig.core.start_next()]
        self.assertIsNone(rig.core.start_next())                          # one worker: the second job waits
        self.assertEqual(started[0].index, 0)
        self.assertEqual(rig.core.unfinished, 2)                          # queued plus running count toward the cap
        self.assertFalse(rig.release(3, 0))                               # a running job still occupies the cap
        rig.run(started[0], 50)
        self.assertTrue(rig.release(4, 50))                               # a completion frees a slot
        self.assertEqual(rig.core.counts["OVERFLOW"], 2)

    def test_completion_at_deadline_is_a_miss_and_one_ns_before_is_on_time(self):
        for done, outcome, reason in ((99, "on_time", None), (100, "missed", "LATE"), (101, "missed", "LATE")):
            rig = Rig()
            rig.release(0, 0)
            job = rig.core.start_next()
            rig.run(job, done, timings={"onnx_ns": 7, "decode_ns": 1})
            (terminal,) = rig.event("foreground_terminal")
            self.assertEqual((terminal["outcome"], terminal.get("reason")), (outcome, reason), done)
            self.assertEqual((terminal["physical_done_ns"], terminal["response_ns"], terminal["service_ns"]),
                             (done, done, done), done)
            self.assertEqual((terminal["onnx_ns"], terminal["decode_ns"]), (7, 1))
        # parity with the Week 1 rule: miss when status is not OK or completed >= release + deadline
        for ok, done, release in product((True, False), (0, 99, 100, 101, 250), (0, 10)):
            rig = Rig()
            rig.release(0, release, at=release)
            job = rig.core.start_next()
            rig.run(job, release + done, failed=not ok)
            (terminal,) = rig.event("foreground_terminal")
            self.assertEqual(terminal["outcome"] == "missed", is_miss(ok, release + done, release + D), (ok, done))
            self.assertEqual(terminal["outcome"] == "missed", (not ok) or release + done >= release + D)

    def test_execution_failure_is_a_miss(self):
        rig = Rig()
        rig.release(0, 0)
        job = rig.core.start_next()
        rig.run(job, 10, failed=True)                                      # early failure is still a miss
        (terminal,) = rig.event("foreground_terminal")
        self.assertEqual((terminal["outcome"], terminal["reason"]), ("missed", "EXECUTION_FAILED"))
        self.assertEqual(rig.core.counts["EXECUTION_FAILED"], 1)
        self.assertEqual(rig.core.unfinished, 0)

    def test_snapshot_lists_unfinished_jobs_and_next_release(self):
        rig = Rig(cap=3, estimate=30)
        for index, at in enumerate((0, 20, 40)):
            rig.release(index, at, at=at)
        rig.core.start_next()                                              # job 0 starts at t=40
        snapshot = rig.core.snapshot(55, (140, 240))
        self.assertEqual(snapshot["sample_ns"], 55)
        by_release = {job["release_ns"]: job for job in snapshot["jobs"]}
        self.assertEqual(by_release[0], {"release_ns": 0, "deadline_ns": 100, "state": "running", "remaining_ns": 15})
        self.assertEqual(by_release[20], {"release_ns": 20, "deadline_ns": 120, "state": "queued", "remaining_ns": 30})
        self.assertEqual(by_release[40]["state"], "queued")
        self.assertEqual((snapshot["next_release_ns"], snapshot["next_deadline_ns"]), (140, 240))
        late = rig.core.snapshot(500)
        self.assertEqual(late["jobs"][0]["remaining_ns"], 0)               # never negative
        self.assertIsNone(late["next_release_ns"])
        self.assertLess(len(encode_snapshot(1, snapshot, "boot")), 2048)


class PublisherTests(unittest.TestCase):
    def test_snapshot_published_on_change_and_heartbeat(self):
        rig = Rig()
        sent = []
        publisher = StatePublisher(core=rig.core, send=sent.append, clock=lambda: rig.now, interval_ns=50,
                                   boot_id="boot", next_release=lambda sample: (sample + 10, sample + 110))
        rig.release(0, 0, at=1)
        self.assertTrue(publisher.on_change())
        rig.core.start_next()
        self.assertTrue(publisher.on_change())
        self.assertEqual([json.loads(data)["seq"] for data in sent], [1, 2])
        message = json.loads(sent[0])
        self.assertEqual((message["v"], message["boot_id"], message["sample_ns"], message["next_release_ns"],
                          len(message["jobs"])), (1, "boot", 1, 11, 1))
        rig.now = 40
        self.assertFalse(publisher.tick())                                 # 40 - 1 < 50: nothing due
        rig.now = 51
        self.assertTrue(publisher.tick())                                  # heartbeat after the interval
        self.assertTrue(publisher.tick() is False)
        self.assertEqual([json.loads(data)["seq"] for data in sent], [1, 2, 3])
        publisher.pause = (100, 200)                                       # test-only: no publication while paused
        rig.now = 150
        self.assertFalse(publisher.tick() or publisher.on_change())
        rig.now = 200
        self.assertTrue(publisher.tick())
        self.assertEqual(len(sent), 4)


class GateTests(unittest.TestCase):
    def args(self, **overrides):
        base = dict(script=None, pause_publish_ms=None, detector="tiny", fake_device=None, allow_fault_injection=False)
        return SimpleNamespace(**{**base, **overrides})

    def test_script_and_pause_hooks_require_fault_injection_flag(self):
        check_test_hooks(self.args())
        for overrides in (dict(script=Path("s.json")), dict(pause_publish_ms="0:10"), dict(detector="fake"),
                          dict(fake_device="127.0.0.1:1")):
            with self.assertRaises(ValueError, msg=overrides):
                check_test_hooks(self.args(**overrides))
            check_test_hooks(self.args(allow_fault_injection=True, **overrides))

    def test_stale_threshold_above_min_release_gap_refuses_to_start(self):
        jobs = [{"offset_ns": offset} for offset in (0, 100, 190, 400)]
        self.assertEqual(min_release_gap(jobs), 90)
        check_stale_bound(90, jobs)                                        # equal to the minimum gap is allowed
        check_stale_bound(1, jobs)
        with self.assertRaises(ValueError):
            check_stale_bound(91, jobs)
        check_stale_bound(10**9, [{"offset_ns": 0}])                       # a single release has no gap

    def test_script_offsets_are_relative_to_the_anchor(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "script.json"
            path.write_text(json.dumps([
                {"at_ms": 20, "jobs": [], "next_release_ms": 30, "next_deadline_ms": 130},
                {"at_ms": 10, "jobs": [{"release_ms": 5, "deadline_ms": 105, "remaining_ms": 30, "state": "running"}]}]))
            (first_at, first), (second_at, second) = load_script(path, 1_000_000_000)
        self.assertEqual((first_at, second_at), (1_010_000_000, 1_020_000_000))     # sorted by publish time
        self.assertEqual(first["jobs"][0], {"release_ns": 1_005_000_000, "deadline_ns": 1_105_000_000,
                                           "remaining_ns": 30_000_000, "state": "running"})
        self.assertIsNone(first["next_release_ns"])
        self.assertEqual((second["next_release_ns"], second["next_deadline_ns"]), (1_030_000_000, 1_130_000_000))


if __name__ == "__main__":
    unittest.main()
