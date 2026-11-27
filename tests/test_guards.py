import json
import socket
import time
import unittest

from fleetmesh.guards import FixedAllowanceGuard, ForegroundGuard, ForegroundStateReceiver

RUN = b"\x01" * 16
E, A, W = 40, 100, 1000


def key(n):
    return (RUN, n.to_bytes(16, "big"))


def b3(allowance=A, window=W, estimate=E):
    return FixedAllowanceGuard(window_ns=window, estimate_ns=estimate, allowance_ns=allowance)


class B3Tests(unittest.TestCase):
    def test_b3_usage_counts_queued_active_and_window_charges(self):
        guard = b3()
        self.assertIsNone(guard.reserve(key(1), 0))
        self.assertEqual(guard.detail(), {"usage_ns": 0, "allowance_ns": A, "window_ns": W, "estimate_ns": E})
        self.assertIsNone(guard.reserve(key(2), 0))
        self.assertEqual(guard.detail()["usage_ns"], 40)                   # key 1 queued
        guard.on_dispatch(key(1), 10)
        self.assertEqual(guard.usage(20), 40 + 40)                         # key 2 queued, key 1 active at max(E, 10)
        guard.charge(key(1), 10, 60)                                       # actual service 50
        self.assertEqual(guard.usage(70), 40 + 50)                         # key 2 queued + the window charge
        self.assertEqual(guard.detail()["service_ns"], 50)

    def test_b3_window_excludes_start_boundary_and_includes_t(self):
        guard = b3()
        guard.charges.append((100, 30))
        self.assertEqual(guard.usage(100), 30)                              # done == t is inside
        self.assertEqual(guard.usage(1099), 30)
        self.assertEqual(guard.usage(1100), 0)                              # done == t - W is outside
        self.assertEqual(guard.usage(1101), 0)

    def test_b3_running_reservation_grows_with_overrun(self):
        guard = b3()
        guard.reserve(key(1), 0)
        guard.on_dispatch(key(1), 0)
        self.assertEqual([guard.usage(t) for t in (0, 30, 40, 41, 75)], [40, 40, 40, 41, 75])

    def test_b3_charge_replaces_reservation_with_actual_service(self):
        guard = b3()
        guard.reserve(key(1), 0)
        guard.on_dispatch(key(1), 0)
        guard.charge(key(1), 0, 25)                                         # faster than the estimate
        self.assertEqual((guard.usage(25), guard.detail()["overrun_ns"]), (25, 0))
        guard.reserve(key(2), 30)
        guard.on_dispatch(key(2), 30)
        guard.charge(key(2), 30, 100)                                       # 70 ns against an estimate of 40
        self.assertEqual((guard.usage(100), guard.detail()["overrun_ns"]), (25 + 70, 30))
        self.assertEqual(guard.active, {})

    def test_b3_equality_admits_and_excess_refuses(self):
        guard = b3(allowance=80)
        self.assertIsNone(guard.reserve(key(1), 0))                         # 0 + 40 <= 80
        self.assertIsNone(guard.reserve(key(2), 0))                         # 40 + 40 == 80: admitted
        self.assertEqual(guard.reserve(key(3), 0), "FIXED_ALLOWANCE")      # 80 + 40 > 80
        self.assertEqual(guard.detail()["usage_ns"], 80)
        self.assertNotIn(key(3), guard.queued)                              # a refused key holds nothing

    def test_b3_release_on_expiry_or_guard_refusal_frees_allowance(self):
        guard = b3(allowance=80)
        guard.reserve(key(1), 0)
        guard.reserve(key(2), 0)
        self.assertEqual(guard.reserve(key(3), 0), "FIXED_ALLOWANCE")
        guard.release(key(1))
        self.assertIsNone(guard.reserve(key(3), 0))
        guard.release(key(99))                                              # unknown keys are ignored
        self.assertEqual(sorted(guard.queued), [key(2), key(3)])

    def test_b3_dispatch_recheck_refuses_when_budget_exceeded(self):
        guard = b3()
        guard.reserve(key(1), 0)
        guard.reserve(key(2), 0)
        guard.on_dispatch(key(1), 0)
        self.assertIsNone(guard.recheck(key(2), 20))                        # 40 queued + 40 active == 80
        self.assertIsNone(guard.recheck(key(2), 60))                        # 40 + 60 == 100 == A: allowed
        self.assertEqual(guard.recheck(key(2), 61), "FIXED_ALLOWANCE")     # 40 + 61 > A
        self.assertEqual(guard.detail()["usage_ns"], 101)

    def test_b3_zero_allowance_refuses_every_new_key(self):
        guard = b3(allowance=0)
        for n in range(1, 4):
            self.assertEqual(guard.reserve(key(n), n * 1000), "FIXED_ALLOWANCE")
        self.assertEqual(guard.queued, {})


class FakeReceiver:
    def __init__(self, snapshot=None):
        self.snapshot = snapshot

    def latest(self):
        return self.snapshot


def snap(sample_ns=100, jobs=(), next_release=None, seq=1):
    return {"seq": seq, "sample_ns": sample_ns,
            "jobs": [{"release_ns": r, "deadline_ns": d, "remaining_ns": m, "state": s} for r, d, m, s in jobs],
            "next_release_ns": None if next_release is None else next_release[0],
            "next_deadline_ns": None if next_release is None else next_release[1]}


def b4(receiver, margin=5, stale=80):
    return ForegroundGuard(receiver, estimate_ns=E, margin_ns=margin, stale_ns=stale, foreground_service_ns=30)


class B4Tests(unittest.TestCase):
    def test_b4_fit_walks_jobs_in_release_order_counting_candidate_once(self):
        # cursor = 100 + 0 + 40 + 5 = 145. The jobs are listed out of release order on purpose: the running job
        # (r90, d190, 20 left) ends at 165, the queued one (r150, d400, 30) at 195, the next release (r500,
        # d700) at 530.
        guard = b4(FakeReceiver(snap(100, [(150, 400, 30, "queued"), (90, 190, 20, "running")], (500, 700))))
        self.assertIsNone(guard.reserve(key(1), 100))
        detail = guard.detail()
        self.assertEqual((detail["min_slack_ns"], detail["binding_release_ns"], detail["binding_deadline_ns"]),
                         (25, 90, 190))                                            # slack 190-165 is the tightest
        self.assertEqual(detail["committed_ns"], 0)
        # a second key sees the first one committed (queued ahead), the candidate still counted once
        self.assertEqual(guard.reserve(key(2), 100), "FOREGROUND_RISK")           # cursor 185 + 20 = 205 >= 190
        detail = guard.detail()
        self.assertEqual((detail["committed_ns"], detail["deficit_ns"], detail["binding_release_ns"]), (40, 15, 90))
        self.assertNotIn(key(2), guard.queued)

    def test_b4_completion_equal_to_deadline_refuses(self):
        for deadline, expected in ((165, "FOREGROUND_RISK"), (166, None), (164, "FOREGROUND_RISK")):
            guard = b4(FakeReceiver(snap(100, [(90, deadline, 20, "running")])))
            self.assertEqual(guard.reserve(key(1), 100), expected, deadline)
        guard = b4(FakeReceiver(snap(100, [(90, 165, 20, "running")])))
        guard.reserve(key(1), 100)
        self.assertEqual(guard.detail()["deficit_ns"], 0)                          # cursor == deadline: refused at zero

    def test_b4_committed_work_includes_queued_ahead_and_active_remaining(self):
        guard = b4(FakeReceiver(snap(100, [], (10_000, 20_000))))
        self.assertIsNone(guard.reserve(key(1), 100))
        guard.on_dispatch(key(1), 100)
        self.assertIsNone(guard.reserve(key(2), 110))
        self.assertEqual(guard.detail()["committed_ns"], 30)                       # active: 40 - (110 - 100)
        self.assertIsNone(guard.reserve(key(3), 110))
        self.assertEqual(guard.detail()["committed_ns"], 30 + 40)                  # plus key 2 queued ahead
        self.assertIsNone(guard.recheck(key(2), 150))
        self.assertEqual(guard.detail()["committed_ns"], 0)                        # active work finished its estimate

    def test_b4_dispatch_recheck_uses_active_only_and_sees_new_snapshot(self):
        receiver = FakeReceiver(snap(100, [], (400, 500), seq=1))
        guard = b4(receiver)
        self.assertIsNone(guard.reserve(key(1), 100))
        self.assertIsNone(guard.reserve(key(2), 100))
        self.assertIsNone(guard.recheck(key(1), 110))
        self.assertEqual(guard.detail()["committed_ns"], 0)                        # key 2 queued behind is not counted
        receiver.snapshot = snap(115, [(100, 160, 30, "queued")], (400, 500), seq=2)   # a fresh, tight snapshot
        self.assertEqual(guard.recheck(key(1), 120), "FOREGROUND_RISK")            # 120+40+5 = 165, +30 = 195 >= 160
        detail = guard.detail()
        self.assertEqual((detail["snapshot_seq"], detail["sample_ns"], detail["sample_age_ns"]), (2, 115, 5))
        self.assertEqual(detail["deficit_ns"], 195 - 160)

    def test_b4_stale_and_missing_snapshot_refuse_stale_reason(self):
        self.assertEqual(b4(FakeReceiver(None)).reserve(key(1), 100), "STALE_FOREGROUND_STATE")
        guard = b4(FakeReceiver(snap(100, [], (10_000, 20_000))))
        self.assertIsNone(guard.reserve(key(1), 179))                              # age 79 < 80
        self.assertEqual(guard.reserve(key(2), 180), "STALE_FOREGROUND_STATE")     # age == stale is stale
        self.assertEqual(guard.detail()["sample_age_ns"], 80)
        self.assertEqual(guard.recheck(key(1), 200), "STALE_FOREGROUND_STATE")
        self.assertIsNone(b4(FakeReceiver(snap(500, [], (10_000, 20_000)))).reserve(key(1), 400))   # sample after t: age 0

    def test_b4_trace_reports_binding_release_slack_and_deficit(self):
        guard = b4(FakeReceiver(snap(100, [(90, 190, 20, "running"), (150, 400, 30, "queued")], (500, 700))))
        self.assertIsNone(guard.reserve(key(1), 100))
        detail = guard.detail()
        self.assertEqual({k: detail[k] for k in ("min_slack_ns", "binding_release_ns", "binding_deadline_ns",
                                                 "fg_backlog", "snapshot_seq", "sample_ns", "sample_age_ns")},
                         {"min_slack_ns": 25, "binding_release_ns": 90, "binding_deadline_ns": 190, "fg_backlog": 2,
                          "snapshot_seq": 1, "sample_ns": 100, "sample_age_ns": 0})
        self.assertNotIn("deficit_ns", detail)
        refusing = b4(FakeReceiver(snap(100, [(90, 150, 20, "running")])))
        self.assertEqual(refusing.reserve(key(1), 100), "FOREGROUND_RISK")
        detail = refusing.detail()
        self.assertEqual((detail["deficit_ns"], detail["binding_release_ns"], detail["binding_deadline_ns"]), (15, 90, 150))
        self.assertNotIn("min_slack_ns", detail)
        for value in list(detail.values()) + list(guard.detail().values()):
            self.assertGreaterEqual(value, 0)                                      # every traced value is nonnegative


def message(**overrides):
    base = {"v": 1, "seq": 1, "sample_ns": 100, "boot_id": "boot", "jobs": [], "next_release_ns": 200,
            "next_deadline_ns": 300}
    base.update(overrides)
    return json.dumps(base).encode()


class ReceiverTests(unittest.TestCase):
    def test_receiver_drops_old_seq_foreign_boot_oversize_and_non_loopback(self):
        receiver = ForegroundStateReceiver(0, "boot")
        self.assertIsNone(receiver.accept(message(seq=5), "127.0.0.1"))
        self.assertEqual(receiver.latest()["seq"], 5)
        self.assertEqual(receiver.accept(message(seq=5, sample_ns=1), "127.0.0.1"), "old_seq")
        self.assertEqual(receiver.accept(message(seq=4), "127.0.0.1"), "old_seq")
        self.assertEqual(receiver.accept(message(seq=6, boot_id="other"), "127.0.0.1"), "foreign_boot")
        self.assertEqual(receiver.accept(message(seq=6), "192.168.1.5"), "non_loopback")
        self.assertEqual(receiver.accept(message(seq=6), "not-an-address"), "non_loopback")
        self.assertEqual(receiver.accept(message(seq=6, pad="x" * 2100), "127.0.0.1"), "oversize")
        for bad in (b"{", b"[]", b"\xff\xfe", message(v=2), message(seq=-1), message(seq=True), message(jobs=[1]),
                    message(jobs=[{"release_ns": 1, "deadline_ns": 2, "remaining_ns": 3, "state": "done"}]),
                    message(next_deadline_ns=None), message(sample_ns="1")):
            self.assertEqual(receiver.accept(bad, "127.0.0.1"), "malformed", bad)
        self.assertEqual(receiver.latest()["seq"], 5)                            # nothing dropped replaced the snapshot
        self.assertEqual(receiver.dropped["old_seq"], 2)
        self.assertIsNone(receiver.accept(message(seq=6, next_release_ns=None, next_deadline_ns=None), "127.0.0.1"))
        self.assertIsNone(receiver.latest()["next_release_ns"])
        self.assertIsNone(receiver.accept(message(seq=7), "127.0.0.2"))           # any 127.0.0.0/8 source

    def test_receiver_socket_delivers_latest_snapshot(self):
        receiver = ForegroundStateReceiver(0, "boot").start()
        self.addCleanup(receiver.stop)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
            sender.sendto(message(seq=1), ("127.0.0.1", receiver.port))
            sender.sendto(message(seq=2, sample_ns=222), ("127.0.0.1", receiver.port))
            sender.sendto(b"junk", ("127.0.0.1", receiver.port))
        for _ in range(100):
            snapshot = receiver.latest()
            if snapshot and snapshot["seq"] == 2 and receiver.dropped["malformed"]:
                break
            time.sleep(0.02)
        self.assertEqual(receiver.latest()["sample_ns"], 222)
        self.assertEqual(receiver.dropped["malformed"], 1)


if __name__ == "__main__":
    unittest.main()
