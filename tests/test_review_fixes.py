from types import SimpleNamespace
import unittest

from fleetmesh.guards import FixedAllowanceGuard
from fleetmesh.policy import make_policy
from fleetmesh.requester import policy_estimator

from test_requester_core import PolicyEnv


class RouteViewTests(unittest.TestCase):
    def test_route_view_carries_the_dispatch_reserve_and_it_drives_the_remote_screen(self):
        env = PolicyEnv("B3")
        view = env.req.route_view(env.obs(), 0)
        self.assertEqual(view.reserve_ns, 130)                       # local reserve 110 + handoff 20, empty lane
        env = PolicyEnv("B3")
        env.at(700)                                                  # 700 + 200 reply is not < 1000 - 130
        env.run(env.obs())
        (initial,) = env.event("placement", phase="initial")
        self.assertEqual(initial["excluded"], {"remote": "REMOTE_ESTIMATE_LATE"})
        self.assertEqual(initial["decision"], "local")


class EstimatorWiringTests(unittest.TestCase):
    def test_nano_variants_price_the_lane_at_the_nano_estimate(self):
        estimator_config = SimpleNamespace(feedback_window=4, feedback_min_samples=1, feedback_quantile_permille=900,
                                           feedback_stale_ns=1000)
        policy_config = SimpleNamespace(estimator=estimator_config,
                                        variants=SimpleNamespace(nano_service_estimate_ns=60))
        settings = SimpleNamespace(validation_estimate_ns=5, local_workers=1, remote_attempt_estimate_ns=150,
                                   local_service_estimate_ns=110)
        for name, expected in (("seq-nano", 60), ("par-nano", 60), ("B2", 110), ("B0", 110)):
            estimator = policy_estimator(make_policy(name), policy_config, settings)
            self.assertEqual(estimator.local_service_ns, expected, name)


class AttachRaceTests(unittest.TestCase):
    def test_a_handle_attached_after_a_terminal_is_cancelled(self):
        env = PolicyEnv("par-nano")
        env.script = [(("OK", "ok", None), 10)]
        live = env.obs()
        attempt, cancelled = env.req._send(live, 1, 500, 500, False)     # no terminal yet: nothing is cancelled
        self.assertFalse(cancelled)
        self.assertEqual(attempt.outcome.status, "OK")
        env = PolicyEnv("par-nano")
        obs = env.obs()
        obs.terminal = "SUCCESS"                                     # a local result already won
        attempt, cancelled = env.req._send(obs, 1, 500, 500, False)
        self.assertTrue(cancelled)
        self.assertEqual(attempt.outcome.status, "CANCELLED")


class OutOfOrderChargeTests(unittest.TestCase):
    def test_b3_window_is_exact_when_charges_arrive_out_of_order(self):
        guard = FixedAllowanceGuard(window_ns=1000, estimate_ns=40, allowance_ns=100)
        guard.charges.extend([(500, 30), (100, 20), (700, 10)])      # a later completion was recorded first
        self.assertEqual(guard.usage(1050), 30 + 20 + 10)            # 100 is inside (50, 1050]
        self.assertEqual(guard.usage(1100), 30 + 10)
        self.assertEqual(guard.usage(1600), 10)


if __name__ == "__main__":
    unittest.main()
