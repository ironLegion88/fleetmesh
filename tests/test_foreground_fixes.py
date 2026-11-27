import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

from fleetmesh import policy_scenarios as ps
from fleetmesh.clock_domain import clock_domain
from fleetmesh.foreground import (ForegroundCore, StatePublisher, check_snapshot_fits, make_next_release)
from fleetmesh.guards import ForegroundStateReceiver


class ScriptModeRuntimeTests(unittest.TestCase):
    def test_script_mode_sends_only_canned_snapshots_in_one_sequence(self):
        receiver = ForegroundStateReceiver(0, clock_domain()["boot_id"]).start()
        self.addCleanup(receiver.stop)
        seen = []
        original = receiver.accept

        def record(data, source):
            result = original(data, source)
            seen.append((json.loads(data), result))
            return result
        receiver.accept = record
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            runtime, policy = json.loads(json.dumps(ps.FIXTURE_RUNTIME)), json.loads(json.dumps(ps.FIXTURE_POLICY))
            policy["foreground"]["state_port"] = receiver.port
            (tmp / "config.json").write_text(json.dumps(runtime))
            (tmp / "policy.json").write_text(json.dumps(policy))
            job = {"release_ms": 5, "deadline_ms": 105, "remaining_ms": 30, "state": "running"}
            (tmp / "script.json").write_text(json.dumps([{"at_ms": 20 * n, "jobs": [job]} for n in range(1, 11)]))
            done = subprocess.run(
                [sys.executable, "-m", "fleetmesh.foreground", "--site", "workstation", "--revision", "t",
                 "--config", str(tmp / "config.json"), "--policy-config", str(tmp / "policy.json"),
                 "--run-id", "ab" * 16, "--script", str(tmp / "script.json"), "--script-hold-ms", "500",
                 "--start-delay-ms", "400", "--allow-fault-injection", "--fake-jitter-ms", "3",
                 "--pause-publish-ms", "5:50"], capture_output=True, text=True, cwd=tmp, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr[-300:])
        time.sleep(0.2)
        self.assertEqual(len(seen), 10)                                  # no heartbeat snapshots in script mode
        self.assertTrue(all(result is None for _, result in seen))      # one strictly increasing sequence
        self.assertTrue(all(message["jobs"] for message, _ in seen))     # none is an idle heartbeat snapshot
        self.assertEqual([m["seq"] for m, _ in seen], list(range(1, 11)))
        events = [json.loads(line) for line in done.stdout.splitlines() if line]
        limits = events[0]["limits"]                                     # run_start records the test hooks
        self.assertEqual((limits["script_snapshots"], limits["fault_injection_allowed"], limits["fake_jitter_ms"]),
                         (10, 1, 3))
        self.assertIn("pause_from_ns", limits)
        self.assertEqual(events[-1]["event_type"], "run_end")


class NextReleaseTests(unittest.TestCase):
    def test_next_release_is_the_first_unreleased_index_not_the_first_later_in_time(self):
        core = ForegroundCore(deadline_ns=100, cap=2, service_estimate_ns=30, clock=lambda: 0, emit=lambda *a, **k: None)
        releases = [1000, 1050, 1100]
        nxt = make_next_release(core, releases, 100)
        self.assertEqual(nxt(1010), (1000, 1100))        # sampled after release 0's time, before core.release(0)
        core.release(0, 1, "00" * 32, 1000)
        self.assertEqual(nxt(1010), (1050, 1150))
        core.release(1, 1, "00" * 32, 1050)
        core.release(2, 1, "00" * 32, 1100)
        self.assertIsNone(nxt(1200))


class SnapshotSizeTests(unittest.TestCase):
    def test_oversize_cap_fails_at_startup_and_a_failed_publish_is_recorded(self):
        check_snapshot_fits(2)
        with self.assertRaises(ValueError):
            check_snapshot_fits(100)
        core = ForegroundCore(deadline_ns=100, cap=100, service_estimate_ns=30, clock=lambda: 5, emit=lambda *a, **k: None)
        for index in range(60):
            core.release(index, 1, "00" * 32, index)
        sent = []
        publisher = StatePublisher(core=core, send=sent.append, clock=lambda: 5, interval_ns=10, boot_id="b")
        self.assertFalse(publisher.publish())
        self.assertIn("datagram", publisher.failed)
        self.assertEqual((sent, publisher.seq), ([], 0))


if __name__ == "__main__":
    unittest.main()
