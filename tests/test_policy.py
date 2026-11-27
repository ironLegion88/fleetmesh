from itertools import product
from types import SimpleNamespace
import unittest

from fleetmesh.policy import (ALL_POLICIES, Placement, ReplyTimingTracker, RouteCostEstimator, RouteView,
                              make_policy, nearest_rank)
from fleetmesh.requester_core import Requester
from fleetmesh.runtime_config import RequesterConfig

C = 1000


def view(**overrides):
    base = dict(t=0, cutoff_ns=C, lane_pending=0, lane_active=0, lane_has_capacity=True, local_estimate_ns=110,
                reply_estimate_ns=200, remote_estimate_ns=210, estimate_source="missing", estimate_age_ns=None,
                feedback_samples=0, reserve_ns=0, remote_available=True)
    return RouteView(**{**base, **overrides})


def estimator(workers=1, service=100, validation=10, remote=200, **tracker):
    settings = dict(window=5, min_samples=2, quantile_permille=1000, stale_ns=500) | tracker
    return RouteCostEstimator(ReplyTimingTracker(settings["window"], settings["min_samples"],
                                                 settings["quantile_permille"], settings["stale_ns"]),
                              local_service_ns=service, validation_ns=validation, local_workers=workers,
                              remote_attempt_estimate_ns=remote)


class TrackerTests(unittest.TestCase):
    def test_tracker_nearest_rank_quantile_over_last_k_ok_replies(self):
        for permille, expected in ((1, 30), (500, 50), (600, 50), (601, 60), (950, 70), (1000, 70)):
            tracker = ReplyTimingTracker(5, 1, permille, 10_000)
            for index, rpc in enumerate((10, 20, 30, 40, 50, 60, 70)):      # the first two fall out of the window
                tracker.record(100 + index, rpc)
            self.assertEqual(tracker.snapshot(200)[0], expected, permille)
        self.assertEqual(nearest_rank([3, 1, 2], 1000), 3)
        self.assertEqual(nearest_rank([3, 1, 2], 334), 2)

    def test_tracker_ignores_non_ok_and_reports_stale_and_missing(self):
        # Only OK replies are ever recorded (the requester feeds the tracker on OK only); this checks the states.
        tracker = ReplyTimingTracker(5, 2, 1000, 500)
        self.assertEqual(tracker.snapshot(0), (None, "missing", None, 0))
        tracker.record(100, 40)
        self.assertEqual(tracker.snapshot(120), (None, "stale", 20, 1))          # one fresh sample < min_samples
        tracker.record(110, 60)
        self.assertEqual(tracker.snapshot(120), (60, "recent", 10, 2))
        self.assertEqual(tracker.snapshot(10_000), (None, "stale", 9890, 0))     # OK samples exist, none fresh
        tracker.record(105, 50)                                                  # late arrival, out of order
        self.assertEqual(tracker.snapshot(120)[3], 3)

    def test_tracker_freshness_boundary_is_strict(self):
        tracker = ReplyTimingTracker(5, 1, 1000, 50)
        tracker.record(100, 30)
        self.assertEqual(tracker.snapshot(149)[1], "recent")
        self.assertEqual(tracker.snapshot(150)[1], "stale")                       # age == stale is stale


class EstimatorTests(unittest.TestCase):
    def test_local_estimate_counts_queue_waves_and_validation(self):
        est = estimator(workers=2)
        self.assertEqual([est.local_estimate(p, a) for p, a in ((0, 0), (1, 0), (1, 1), (2, 2))],
                         [110, 110, 210, 310])

    def test_remote_estimate_uses_conservative_value_when_stale_or_missing(self):
        est = estimator(min_samples=1)
        missing = est.remote_estimate(0)
        self.assertEqual((missing.reply_ns, missing.remote_ns, missing.source, missing.age_ns), (200, 210, "missing", None))
        est.record_reply(100, 40)
        recent = est.remote_estimate(120)
        self.assertEqual((recent.reply_ns, recent.remote_ns, recent.source, recent.samples), (40, 50, "recent", 1))
        stale = est.remote_estimate(10_000)
        self.assertEqual((stale.reply_ns, stale.source, stale.age_ns), (200, "stale", 9900))


class PolicyTests(unittest.TestCase):
    def test_b0_always_local_b1_always_remote(self):
        for v in (view(), view(t=C + 5), view(remote_available=False), view(lane_has_capacity=False)):
            self.assertEqual(make_policy("B0").initial(v).decision, "local")
            self.assertEqual(make_policy("B1").initial(v).decision, "remote")

    def test_b2_picks_lower_estimate_and_ties_go_local(self):
        b2 = make_policy("B2")
        self.assertEqual(b2.initial(view(local_estimate_ns=100, remote_estimate_ns=101)).decision, "local")
        self.assertEqual(b2.initial(view(local_estimate_ns=101, remote_estimate_ns=100)).decision, "remote")
        self.assertEqual(b2.initial(view(local_estimate_ns=100, remote_estimate_ns=100)).decision, "local")
        only_remote = b2.initial(view(local_estimate_ns=1, lane_has_capacity=False))
        self.assertEqual((only_remote.decision, only_remote.excluded), ("remote", {"local": "LOCAL_QUEUE_LIMIT"}))

    def test_b2_does_not_screen_against_cutoff(self):
        placement = make_policy("B2").initial(view(local_estimate_ns=5000, reply_estimate_ns=5000,
                                                   remote_estimate_ns=5010))
        self.assertEqual((placement.decision, placement.eligible), ("local", ("local", "remote")))
        gone = make_policy("B2").initial(view(t=C, remote_available=False))
        self.assertEqual((gone.decision, gone.reason), ("skip", "NO_FEASIBLE_ROUTE"))
        self.assertEqual(gone.excluded, {"local": "CUTOFF_PASSED", "remote": "REMOTE_UNAVAILABLE"})

    def test_b3_b4_local_screen_is_strict_at_cutoff(self):
        for name in ("B3", "B4"):
            policy = make_policy(name)
            at = policy.initial(view(t=C - 110, local_estimate_ns=110, remote_available=False))
            self.assertEqual((at.decision, at.excluded["local"]), ("skip", "LOCAL_ESTIMATE_LATE"), name)
            before = policy.initial(view(t=C - 111, local_estimate_ns=110, remote_available=False))
            self.assertEqual(before.decision, "local", name)

    def test_b3_b4_remote_screen_uses_caller_wait_limit(self):
        for name in ("B3", "B4"):
            policy = make_policy(name)
            # reserve 130 -> W = 1000 - 130 - 0 = 870; the screen is reply < W
            equal = policy.initial(view(reserve_ns=130, reply_estimate_ns=870, remote_estimate_ns=880,
                                        local_estimate_ns=5000))
            self.assertEqual(equal.excluded["remote"], "REMOTE_ESTIMATE_LATE", name)
            fits = policy.initial(view(reserve_ns=130, reply_estimate_ns=869, remote_estimate_ns=879,
                                       local_estimate_ns=5000))
            self.assertEqual(fits.decision, "remote", name)
            wait_gone = policy.initial(view(reserve_ns=C, local_estimate_ns=5000))
            self.assertEqual(wait_gone.excluded["remote"], "CALLER_WAIT_EXHAUSTED", name)

    def test_b3_and_b4_decisions_are_identical_over_a_view_grid(self):
        b3, b4 = make_policy("B3"), make_policy("B4")
        self.assertEqual((b3.rule, b4.rule), ("shared-placement", "shared-placement"))
        self.assertEqual((b3.guard, b4.guard), ("fixed-allowance", "foreground"))
        count = 0
        for t, local, reply, reserve, capacity, available in product(
                (0, 400, 890, 999, 1000), (50, 110, 600), (30, 200, 870, 900), (0, 130), (True, False), (True, False)):
            v = view(t=t, local_estimate_ns=local, reply_estimate_ns=reply, remote_estimate_ns=reply + 10,
                     reserve_ns=reserve, lane_has_capacity=capacity, remote_available=available)
            self.assertEqual(b3.initial(v), b4.initial(v))
            count += 1
        self.assertEqual(count, 5 * 3 * 4 * 2 * 2 * 2)

    def test_b5_prefers_remote_then_screened_local_else_no_feasible_route(self):
        b5 = make_policy("B5")
        self.assertEqual(b5.initial(view(local_estimate_ns=1)).decision, "remote")        # remote wins even if slower
        local = b5.initial(view(remote_available=False))
        self.assertEqual((local.decision, local.excluded), ("local", {"remote": "REMOTE_UNAVAILABLE"}))
        late = b5.initial(view(remote_available=False, t=C - 110))
        self.assertEqual((late.decision, late.reason), ("skip", "NO_FEASIBLE_ROUTE"))
        past = b5.initial(view(remote_available=False, t=C))
        self.assertEqual(past.excluded["local"], "CUTOFF_PASSED")
        full = b5.initial(view(remote_available=False, lane_has_capacity=False))
        self.assertEqual(full.excluded["local"], "LOCAL_QUEUE_LIMIT")
        gate = b5.initial(view(t=C - 1, reserve_ns=0))      # remote base: caller wait 1 > 0
        self.assertEqual(gate.decision, "remote")

    def test_remote_unavailable_only_without_channel_or_on_shutdown(self):
        config = RequesterConfig(deadline_ns=1000, freshness_ns=1000, inflight_cap=4, local_workers=1,
                                 local_intra_op_threads=1, local_max_pending=1, local_service_estimate_ns=100,
                                 validation_estimate_ns=10, handoff_estimate_ns=20, remote_attempt_estimate_ns=200,
                                 connect_timeout_ns=1, reconnect_backoff_ns=1)

        def available(transport):
            req = Requester(config, "B2", clock=lambda: 0, emit=lambda *a, **k: None, transport=transport,
                            policy=make_policy("B2"), estimator=estimator())
            obs = req.new_observation(index=0, observation_id=1, request_id=b"\x01" * 16, jpeg=b"j", release_ns=0)
            return req.route_view(obs, 0).remote_available

        self.assertFalse(available(None))
        self.assertTrue(available(SimpleNamespace()))                                   # no state probe: assume up
        for state in ("IDLE", "CONNECTING", "READY", "TRANSIENT_FAILURE"):
            self.assertTrue(available(SimpleNamespace(channel_state=lambda s=state: s)), state)
        self.assertFalse(available(SimpleNamespace(channel_state=lambda: "SHUTDOWN")))

    def test_policy_flags_fallback_reserve_parallel_and_model(self):
        expected = {  # name: (fallback, reserve, parallel, model, guard)
            "B0": (False, False, False, "tiny", "none"), "B1": (False, False, False, "tiny", "common"),
            "B2": (True, True, False, "tiny", "common"), "B3": (True, True, False, "tiny", "fixed-allowance"),
            "B4": (True, True, False, "tiny", "foreground"), "B5": (True, True, False, "tiny", "common"),
            "seq-nano": (True, True, False, "nano", "common"), "par-nano": (False, False, True, "nano", "common")}
        self.assertEqual(set(expected), set(ALL_POLICIES))
        for name, flags in expected.items():
            policy = make_policy(name)
            self.assertEqual((policy.fallback_allowed, policy.uses_reserve, policy.parallel, policy.local_model,
                              policy.guard), flags, name)
            self.assertEqual(policy.name, name)
        with self.assertRaises(ValueError):
            make_policy("B6")
        self.assertIsInstance(make_policy("B2").initial(view()), Placement)


if __name__ == "__main__":
    unittest.main()
