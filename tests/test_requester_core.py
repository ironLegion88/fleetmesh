import json
import threading
from types import SimpleNamespace
import unittest
from unittest import mock

from fleetmesh.faults import FaultInjector, parse_plan
from fleetmesh.policy import ReplyTimingTracker, RouteCostEstimator, make_policy
from fleetmesh.requester_core import Candidate, LocalLane, Observation, Requester, RoutePolicy
from fleetmesh.runtime_config import RequesterConfig
from fleetmesh.wire_status import AttemptOutcome

# Units are arbitrary ns. With these settings and an empty lane: local_reserve = 1*100 + 10 = 110,
# reserve_dispatch = 110 + 20 = 130, so W = C - 130 = 870 and the retry gate is t + 200 < 870.
CONFIG = dict(deadline_ns=1000, freshness_ns=1000, inflight_cap=4, local_workers=1, local_intra_op_threads=1,
              local_max_pending=1, local_service_estimate_ns=100, validation_estimate_ns=10,
              handoff_estimate_ns=20, remote_attempt_estimate_ns=200, connect_timeout_ns=1, reconnect_backoff_ns=1)
OK = ("OK", "ok", None)


def status(code, source="application", reason=None):
    return (code, source, reason)


class Env:
    """Fake clock, scripted transport and local executor."""

    def __init__(self, mode="remote-fallback", base=0, faults=None, **overrides):
        self.base, self.now = base, base
        self.events, self.calls, self.script, self.executed = [], [], [], []
        self.exec_duration, self.exec_error = 10, False
        self.config = RequesterConfig(**{**CONFIG, **overrides})
        self.req = Requester(self.config, mode, clock=lambda: self.now, emit=self.emit,
                             transport=SimpleNamespace(attempt=self.attempt, request_size=self.request_size), validate=self.validate,
                             executor=self.execute, sleep=self.sleep, faults=faults)

    def emit(self, event_type, **fields):
        self.events.append((event_type, fields))

    def sleep(self, ns):
        self.now += ns

    @staticmethod
    def request_size(obs, k, remaining_validity_ns):
        return 40 + k

    def attempt(self, obs, k, *, timeout_ns, remaining_validity_ns, wait_for_ready):
        self.calls.append(dict(k=k, timeout=timeout_ns, validity=remaining_validity_ns, wfr=wait_for_ready,
                               start=self.now - self.base, obs=obs))
        (code, source, reason), duration, *payload = self.script.pop(0)
        start = self.now
        self.now += duration
        response = payload[0] if payload else ["det"]
        return SimpleNamespace(outcome=AttemptOutcome(code, source, reason), response=response if code == "OK" else None,
                               start_ns=start, end_ns=self.now, request_proto_bytes=10, response_proto_bytes=5)

    @staticmethod
    def validate(response, obs, k):
        if response == "bad":
            raise ValueError("bad response")
        return response

    def execute(self, obs):
        self.executed.append(obs.index)
        self.now += self.exec_duration
        if self.exec_error:
            raise RuntimeError("local failure")
        return ["local-det"]

    def at(self, t):
        self.now = self.base + t

    def obs(self, index=0, release=0):
        return self.req.new_observation(index=index, observation_id=100 + index, request_id=bytes([index + 1]) * 16,
                                        jpeg=b"j", release_ns=self.base + release)

    def run(self, obs, steps=0):
        """Offer and route one observation, then run queued local items."""
        if self.req.offer(obs):
            self.req.handle(obs)
        while self.req.step_local():
            pass
        return obs

    def event(self, name, **match):
        return [f for e, f in self.events if e == name and all(f.get(k) == v for k, v in match.items())]

    def terminal(self, obs):
        found = self.event("app_terminal", request_id=obs.request_hex)
        assert len(found) == 1, found
        return found[0]["reason"]

    def assert_one_terminal_per_offer(self, test):
        offers = [f["request_id"] for e, f in self.events if e == "offer"]
        terminals = [f["request_id"] for e, f in self.events if e == "app_terminal"]
        test.assertEqual(sorted(offers), sorted(terminals))
        test.assertEqual(len(set(terminals)), len(terminals))


class RetryTests(unittest.TestCase):
    def test_retry_only_for_unavailable_on_attempt_one(self):
        others = ["CANCELLED", "UNKNOWN", "INVALID_ARGUMENT", "DEADLINE_EXCEEDED", "NOT_FOUND", "ALREADY_EXISTS",
                  "PERMISSION_DENIED", "RESOURCE_EXHAUSTED", "FAILED_PRECONDITION", "ABORTED", "OUT_OF_RANGE",
                  "UNIMPLEMENTED", "INTERNAL", "DATA_LOSS", "UNAUTHENTICATED"]
        for code in others:
            for source in ("application", "library"):
                env = Env("remote")
                env.script = [(status(code, source), 5)]
                obs = env.run(env.obs())
                self.assertEqual(len(env.calls), 1, code)
                self.assertEqual(env.terminal(obs), "REMOTE_FAILED")
        for source in ("application", "library", "application_invalid"):
            env = Env("remote")
            env.script = [(status("UNAVAILABLE", source), 5), (OK, 5)]
            obs = env.run(env.obs())
            self.assertEqual([c["k"] for c in env.calls], [1, 2])
            self.assertEqual(env.terminal(obs), "SUCCESS")
            self.assertTrue(obs.retry_used)

    def test_invalid_responses_never_retry(self):
        env = Env("remote")
        env.script = [(OK, 5, "bad")]
        obs = env.run(env.obs())
        self.assertEqual((len(env.calls), env.terminal(obs)), (1, "INVALID_RESULT"))
        self.assertEqual(env.event("result_validation")[0]["outcome"], "invalid")
        env = Env("remote-fallback")
        env.script = [(OK, 5, "bad")]
        obs = env.run(env.obs())
        self.assertEqual((len(env.calls), env.executed, env.terminal(obs)), (1, [0], "SUCCESS"))
        self.assertEqual(env.event("app_terminal")[0]["winner_route"], "local")

    def test_attempt_two_reuses_the_observation_and_waits_for_ready(self):
        env = Env("remote")
        env.script = [(status("UNAVAILABLE", "library"), 3), (OK, 5)]
        obs = env.run(env.obs())
        first, second = env.calls
        self.assertIs(first["obs"], second["obs"])
        self.assertEqual((first["wfr"], second["wfr"]), (False, True))
        self.assertEqual(env.event("rpc_start", attempt_number=2)[0]["wait_for_ready"], True)
        self.assertEqual(env.event("app_terminal")[0]["winner_attempt"], 2)

    def test_retry_fit_at_strict_equality_keeps_and_recomputes_the_reserve(self):
        # C = 1000, reserve 130, W = 870. The gate is t + 200 < 870, so t = 669 retries and 670 does not.
        for failed_at, retries in ((669, True), (670, False)):
            env = Env()
            env.script = [(status("UNAVAILABLE"), failed_at)] + ([(OK, 5)] if retries else [])
            obs = env.run(env.obs())
            self.assertEqual(len(env.calls), 2 if retries else 1, failed_at)
            self.assertEqual(env.calls[0]["timeout"], 870)
            self.assertEqual(env.calls[0]["validity"], 1000)
            if retries:
                self.assertEqual((env.calls[1]["timeout"], env.calls[1]["validity"]), (870 - 669, 1000 - 669))
            else:
                self.assertEqual(env.event("placement", phase="retry")[0]["reason"], "RETRY_NOT_FIT")
                self.assertEqual(env.executed, [0])  # fell back locally
            self.assertEqual(env.terminal(obs), "SUCCESS")

    def test_retry_gate_uses_zero_reserve_in_remote_mode(self):
        for failed_at, retries in ((799, True), (800, False)):   # t + 200 < 1000
            env = Env("remote")
            env.script = [(status("UNAVAILABLE"), failed_at)] + ([(OK, 1)] if retries else [])
            env.run(env.obs())
            self.assertEqual(len(env.calls), 2 if retries else 1, failed_at)
            self.assertEqual(env.event("placement", phase="initial")[0]["reserve_ns"], 0)
            self.assertEqual(env.calls[0]["timeout"], 1000)

    def test_no_third_attempt(self):
        env = Env("remote")
        env.script = [(status("UNAVAILABLE"), 1), (status("UNAVAILABLE"), 1), (OK, 1)]
        obs = env.run(env.obs())
        self.assertEqual(len(env.calls), 2)
        self.assertEqual(env.terminal(obs), "REMOTE_FAILED")
        self.assertEqual(len(env.script), 1)

    def test_skip_when_timeout_is_not_positive(self):
        env = Env("remote")
        env.at(1000)
        obs = env.run(env.obs())
        self.assertEqual((env.calls, env.terminal(obs)), ([], "CALLER_WAIT_EXHAUSTED"))
        placement = env.event("placement")[0]
        self.assertEqual((placement["decision"], placement["reason"]), ("skip", "CALLER_WAIT_EXHAUSTED"))
        env = Env()   # fallback mode: W = 870, so t_s = 870 skips and the fallback recheck follows
        env.at(870)
        obs = env.run(env.obs())
        self.assertEqual(env.calls, [])
        self.assertEqual((env.executed, env.terminal(obs)), ([0], "SUCCESS"))


class FallbackTests(unittest.TestCase):
    def test_fallback_feasible_infeasible_and_lane_full(self):
        # feasible iff t + local_reserve(110) < C = 1000, so 889 passes and 890 does not
        for failed_at, reason in ((889, "SUCCESS"), (890, "FALLBACK_INFEASIBLE")):
            env = Env()
            env.script = [(status("INTERNAL"), failed_at)]
            obs = env.run(env.obs())
            self.assertEqual(env.terminal(obs), reason, failed_at)
            self.assertEqual(env.executed, [0] if reason == "SUCCESS" else [])
        env = Env()
        env.req.lane.offer("x"), env.req.lane.offer("y")        # lane full: no capacity, reserve 0
        env.script = [(status("INTERNAL"), 5)]
        obs = env.obs()
        env.req.offer(obs)
        env.req.handle(obs)
        self.assertEqual(env.calls[0]["timeout"], 1000)
        self.assertEqual(env.terminal(obs), "FALLBACK_INFEASIBLE")

    def test_blackhole_ends_at_w_and_handoff_estimate_keeps_the_fallback_feasible(self):
        # A8: a wait that runs to W = 870 (plus H = 20 of overshoot at most) still falls back, since the
        # recheck is t + 110 < 1000, i.e. t < W + H = 890.
        for overshoot, reason in ((0, "SUCCESS"), (19, "SUCCESS"), (20, "FALLBACK_INFEASIBLE")):
            env = Env()
            env.script = [(status("DEADLINE_EXCEEDED", "library"), 870 + overshoot)]
            obs = env.run(env.obs())
            self.assertEqual(env.terminal(obs), reason, overshoot)
            self.assertEqual(len(env.calls), 1)

    def test_remote_mode_has_no_fallback(self):
        env = Env("remote")
        env.script = [(status("INTERNAL"), 5)]
        obs = env.run(env.obs())
        self.assertEqual((env.executed, env.terminal(obs)), ([], "REMOTE_FAILED"))
        env.assert_one_terminal_per_offer(self)


class LocalLaneTests(unittest.TestCase):
    def test_enqueue_cutoff_and_queue_limit(self):
        env = Env("local")
        env.at(1000)
        self.assertEqual(env.terminal(env.run(env.obs())), "CUTOFF_PASSED")
        env = Env("local")
        a, b, c = env.obs(0), env.obs(1), env.obs(2)
        for obs in (a, b, c):
            env.req.offer(obs)
            env.req.handle(obs)
        self.assertEqual(env.terminal(c), "LOCAL_QUEUE_LIMIT")
        while env.req.step_local():
            pass
        self.assertEqual((env.terminal(a), env.terminal(b), env.executed), ("SUCCESS", "SUCCESS", [0, 1]))
        env.assert_one_terminal_per_offer(self)

    def test_dequeue_at_c_expires_and_one_before_runs(self):
        for now, reason, ran in ((999, "SUCCESS", [0]), (1000, "LOCAL_EXPIRED", [])):
            env = Env("local")
            obs = env.obs()
            env.req.offer(obs)
            env.req.handle(obs)
            env.at(now)
            env.exec_duration = 0
            env.req.step_local()
            self.assertEqual((env.terminal(obs), env.executed), (reason, ran), now)

    def test_running_work_holds_its_slot_through_physical_completion(self):
        env = Env("local")
        a, b = env.obs(0), env.obs(1)
        for obs in (a, b):
            env.req.offer(obs)
            env.req.handle(obs)
        seen = []
        original = env.execute

        def spy(obs):
            seen.append(env.req.lane.counts())
            return original(obs)

        env.req.executor = spy
        env.req.step_local()
        self.assertEqual(seen, [(1, 1)])
        self.assertEqual(env.req.lane.counts(), (1, 0))

    def test_local_execution_failure(self):
        env = Env("local")
        env.exec_error = True
        self.assertEqual(env.terminal(env.run(env.obs())), "LOCAL_EXECUTION_FAILED")


class TraceEventTests(unittest.TestCase):
    def test_local_item_emits_dispatch_and_work_end(self):
        env = Env("local")
        env.at(10)
        obs = env.obs()
        env.req.offer(obs)
        env.req.handle(obs)
        env.at(30)
        env.req.step_local()
        dispatch, = env.event("dispatch")
        self.assertEqual((dispatch["request_id"], dispatch["origin_attempt_number"], dispatch["queue_wait_ns"],
                          dispatch["pending"], dispatch["active"]), (obs.request_hex, 1, 20, 0, 1))
        end, = env.event("work_end")
        self.assertEqual((end["dispatch_ns"], end["physical_done_ns"], end["service_ns"], end["outcome"],
                          end["work_expiry_ns"]), (30, 40, 10, "succeeded", obs.cutoff_ns))
        names = [e for e, _ in env.events]
        self.assertLess(names.index("dispatch"), names.index("work_end"))
        self.assertLess(names.index("work_end"), names.index("result_validation"))

    def test_failed_and_expired_local_items(self):
        env = Env("local")
        env.exec_error = True
        env.run(env.obs())
        end, = env.event("work_end")
        self.assertEqual((end["outcome"], end["reason"]), ("failed", "LOCAL_EXECUTION_FAILED"))
        self.assertEqual(len(env.event("dispatch")), 1)
        env = Env("local")
        obs = env.obs()
        env.req.offer(obs)
        env.req.handle(obs)
        env.at(1000)
        env.req.step_local()
        self.assertEqual((env.event("dispatch"), env.event("work_end")), ([], []))
        self.assertEqual(env.event("queue", action="expire")[0]["reason"], "LOCAL_EXPIRED")

    def test_fallback_item_traces_like_a_local_item_and_stretch_is_recorded(self):
        env = Env()
        env.script = [(status("INTERNAL"), 5)]
        env.run(env.obs())
        self.assertEqual(len(env.event("dispatch")), 1)
        self.assertEqual(env.event("work_end")[0]["outcome"], "succeeded")

    def test_rpc_start_carries_the_request_size(self):
        env = Env("remote")
        env.script = [(status("UNAVAILABLE", "library"), 3), (OK, 5)]
        env.run(env.obs())
        self.assertEqual([e["request_proto_bytes"] for e in env.event("rpc_start")], [41, 42])


class CommitTests(unittest.TestCase):
    def test_the_winner_detections_are_traced_for_local_and_remote_wins(self):
        box = {"class_id": 1, "confidence": 0.5, "xmin": 0.1, "ymin": 0.1, "xmax": 0.2, "ymax": 0.2}
        env = Env("local")
        env.req.executor = lambda obs: [box]
        obs = env.run(env.obs())
        self.assertEqual(env.event("app_terminal", request_id=obs.request_hex)[0]["winner_detections"], [box])
        env = Env("remote")
        env.script = [(("OK", "ok", None), 20, [box])]
        obs = env.run(env.obs())
        self.assertEqual(env.event("app_terminal", request_id=obs.request_hex)[0]["winner_detections"], [box])
        failed = Env("remote")
        failed.script = [(("INTERNAL", "application", "WORK_EXECUTION_FAILED"), 20)]
        obs = failed.run(failed.obs())
        self.assertIsNone(failed.event("app_terminal", request_id=obs.request_hex)[0].get("winner_detections"))

    def test_commit_at_c_minus_one_and_c(self):
        for duration, reason in ((999, "SUCCESS"), (1000, "LATE_DEADLINE")):
            env = Env("local")
            env.exec_duration = duration
            self.assertEqual(env.terminal(env.run(env.obs())), reason, duration)

    def test_late_deadline_versus_late_freshness(self):
        # F = R + 500 < D = R + 1000. A commit in [F, D) is late for freshness, at or after D for the deadline.
        for duration, reason in ((499, "SUCCESS"), (500, "LATE_FRESHNESS"), (999, "LATE_FRESHNESS"),
                                 (1000, "LATE_DEADLINE")):
            env = Env("local", freshness_ns=500)
            env.exec_duration = duration
            env.req.lane.workers = 1
            obs = env.obs()
            env.req.offer(obs)
            env.req.handle(obs)
            env.req.step_local()
            self.assertEqual(env.terminal(obs), reason, duration)
            self.assertEqual(obs.cutoff_ns, 500)
            self.assertEqual(env.event("result_validation")[0]["committed"], reason == "SUCCESS")

    def test_candidate_after_a_commit_is_trace_only(self):
        env = Env("local")
        obs = env.run(env.obs())
        self.assertEqual(env.terminal(obs), "SUCCESS")
        again = env.req._commit(obs, Candidate("remote", 1, "tiny", ("late-remote",)), 3)
        self.assertEqual((again.outcome, again.committed, again.final), ("trace_only", False, False))
        late = env.event("result_validation")[-1]
        self.assertEqual((late["route"], late["committed"], late["outcome"]), ("remote", False, "valid"))
        self.assertEqual(len(env.event("app_terminal")), 1)
        self.assertEqual(obs.winner.route, "local")

    def test_observation_commit_is_single_and_thread_safe_in_shape(self):
        clock = [0]
        obs = Observation(index=0, observation_id=1, request_id=b"\x01" * 16, jpeg=b"", release_ns=0,
                          deadline_ns=100, freshness_ns=100, clock=lambda: clock[0])
        results = [obs.commit(Candidate("remote", 1, "m")), obs.commit(Candidate("local", 1, "m"))]
        self.assertEqual([r.outcome for r in results], ["committed", "trace_only"])
        self.assertFalse(obs.terminate("failed", "REMOTE_FAILED"))
        self.assertEqual(obs.winner.route, "remote")


class OfferTests(unittest.TestCase):
    def test_overflow_and_one_terminal_per_offer(self):
        env = Env("remote", inflight_cap=2)
        held = [env.obs(0), env.obs(1)]
        for obs in held:
            self.assertTrue(env.req.offer(obs))
        extra = env.obs(2)
        self.assertFalse(env.req.offer(extra))
        self.assertEqual(env.terminal(extra), "REQUESTER_OVERFLOW")
        self.assertEqual(env.req.in_flight, 2)
        env.script = [(OK, 1), (OK, 1)]
        for obs in held:
            env.req.handle(obs)
        self.assertEqual(env.req.in_flight, 0)
        self.assertTrue(env.req.wait_idle(0))
        env.assert_one_terminal_per_offer(self)
        self.assertEqual(env.req.counters, {"SUCCESS": 2, "REQUESTER_OVERFLOW": 1})

    def test_terminal_carries_last_remote_fields_and_times(self):
        env = Env("remote")
        env.script = [(status("RESOURCE_EXHAUSTED", "application", "QUEUE_LIMIT"), 7)]
        obs = env.run(env.obs(release=0))
        terminal = env.event("app_terminal")[0]
        self.assertEqual((terminal["last_remote_status"], terminal["last_remote_reason"]),
                         ("RESOURCE_EXHAUSTED", "QUEUE_LIMIT"))
        self.assertEqual((terminal["terminal_ns"], terminal["latency_ns"], terminal["cutoff_ns"]), (7, 7, 1000))
        self.assertEqual(env.event("offer")[0]["cutoff_ns"], 1000)

    def test_route_policy_modes(self):
        self.assertEqual(RoutePolicy("local").initial(), "local")
        self.assertEqual(RoutePolicy("remote").initial(), "remote")
        self.assertFalse(RoutePolicy("remote").fallback_allowed)
        self.assertTrue(RoutePolicy("remote-fallback").fallback_allowed)
        with self.assertRaises(ValueError):
            RoutePolicy("other")


class ClockTests(unittest.TestCase):
    def scenario(self, base):
        env = Env(base=base)
        env.script = [(status("UNAVAILABLE"), 100), (status("DEADLINE_EXCEEDED", "library"), 700)]
        first = env.run(env.obs(0))
        env.at(2000)
        env.script = [(OK, 10)]
        second = env.run(env.obs(1, release=2000))
        return [(env.terminal(first), env.terminal(second)), [(c["k"], c["timeout"], c["validity"]) for c in env.calls],
                [(e, {k: v for k, v in f.items() if not k.endswith("_ns") or k in ("reserve_ns", "caller_wait_ns")})
                 for e, f in env.events if e in ("placement", "rpc_start")]]

    def test_pi_clock_base_and_wall_clock_jumps_change_nothing(self):
        expected = self.scenario(0)
        jumps = iter(range(10 ** 18, 10 ** 19, 10 ** 15))

        def forbidden(*args):
            raise AssertionError("wall clock read")

        with mock.patch("time.time", side_effect=lambda: next(jumps)), mock.patch("time.time_ns", side_effect=forbidden):
            self.assertEqual(self.scenario(2 ** 61), expected)
            self.assertEqual(self.scenario(2 ** 61 + 12345), expected)
        self.assertEqual(expected[0], ("SUCCESS", "SUCCESS"))


class ReserveRecomputeTests(unittest.TestCase):
    def test_attempt_two_recomputes_the_reserve_from_the_current_lane(self):
        # C13: the lane gains an item during attempt 1, so local_reserve grows from 110 to 210 and the
        # reserve from 130 to 230. Attempt 2 must start at t = 5 with timeout C - 230 - 5, not a stale 130.
        env = Env()
        env.script = [(status("UNAVAILABLE"), 5), (OK, 5)]
        original = env.req.transport.attempt

        def attempt(obs, k, **kw):
            if k == 1:
                env.req.lane.offer("queued elsewhere")
            return original(obs, k, **kw)

        env.req.transport = SimpleNamespace(attempt=attempt, request_size=env.request_size)
        obs = env.obs()
        env.req.offer(obs)
        env.req.handle(obs)
        self.assertEqual(env.calls[0]["timeout"], 870)
        self.assertEqual((env.calls[1]["timeout"], env.calls[1]["validity"]), (1000 - 230 - 5, 1000 - 5))
        self.assertEqual(env.event("placement", phase="retry")[0]["reserve_ns"], 230)

    def test_local_reserve_rounds_waves_up_with_several_workers(self):
        # C14: waves = ceil((pending + active + 1) / workers); one service estimate is 100, validation 10.
        env = Env(local_workers=2, local_max_pending=3)
        seen = []
        for _ in range(4):
            seen.append(env.req.local_reserve(0))
            env.req.lane.offer("x")
        self.assertEqual(seen, [110, 110, 210, 210])
        env = Env(local_workers=2, local_max_pending=3)
        env.req.lane.offer("x"), env.req.lane.offer("y")        # two items queued: two waves, reserve 210 + 20
        env.script = [(OK, 5)]
        obs = env.obs()
        env.req.offer(obs)
        env.req.handle(obs)
        self.assertEqual(env.calls[0]["timeout"], 1000 - 230)


class FaultHookTests(unittest.TestCase):
    def test_before_commit_delay_by_schedule_index_makes_the_result_late(self):
        plan = parse_plan(json.dumps({"faults": [{"hook": "before_commit_delay", "select": {"schedule_index": 1},
                                                  "delay_ms": 1}]}).encode(), allow=True)
        env = Env("remote", faults=FaultInjector(plan, "pi", lambda *a, **k: None))
        # one millisecond is 1_000_000 ns here, far above C, so the targeted observation is late
        env.script = [(OK, 1), (OK, 1)]
        first, second = env.obs(0), env.obs(1)
        env.run(first)
        env.run(second)
        self.assertEqual((env.terminal(first), env.terminal(second)), ("SUCCESS", "LATE_DEADLINE"))

    def test_extend_local_service_stretches_the_item(self):
        plan = parse_plan(json.dumps({"faults": [{"hook": "extend_local_service",
                                                  "select": {"observation_id": 100}, "delay_ms": 1}]}).encode(),
                          allow=True)
        env = Env("local", faults=FaultInjector(plan, "pi"))
        self.assertEqual(env.terminal(env.run(env.obs(0))), "LATE_DEADLINE")


NANO_HEX, TINY_HEX = "ab" * 32, "cd" * 32


class FakeHandle:
    """A cancellable attempt. `during` runs while the call is in flight, as another thread would."""

    def __init__(self, env, k, timeout, validity, wfr):
        self.env, self.cancel_requested = env, False
        env.calls.append(dict(k=k, timeout=timeout, validity=validity, wfr=wfr, start=env.now - env.base))

    def cancel(self):
        self.cancel_requested = True

    def result(self):
        env = self.env
        if env.during:
            env.during()
        start = env.now
        if self.cancel_requested:
            return SimpleNamespace(outcome=AttemptOutcome("CANCELLED", "library"), response=None, start_ns=start,
                                   end_ns=env.now, request_proto_bytes=10, response_proto_bytes=None)
        (code, source, reason), duration, *payload = env.script.pop(0)
        env.now += duration
        return SimpleNamespace(outcome=AttemptOutcome(code, source, reason),
                               response=(payload[0] if payload else ["det"]) if code == "OK" else None,
                               start_ns=start, end_ns=env.now, request_proto_bytes=10, response_proto_bytes=5)


class PolicyEnv(Env):
    """Env with a Week 3 policy, estimator and a transport offering a cancellable `start_attempt`."""

    def __init__(self, policy, base=0, state="READY", local_service=100, **overrides):
        self.base, self.now = base, base
        self.events, self.calls, self.script, self.executed = [], [], [], []
        self.exec_duration, self.exec_error, self.during, self.state = 10, False, None, state
        self.config = RequesterConfig(**{**CONFIG, **overrides})
        self.estimator = RouteCostEstimator(ReplyTimingTracker(5, 1, 1000, 10_000), local_service_ns=local_service,
                                            validation_ns=self.config.validation_estimate_ns,
                                            local_workers=self.config.local_workers,
                                            remote_attempt_estimate_ns=self.config.remote_attempt_estimate_ns)
        self.policy = make_policy(policy)
        transport = SimpleNamespace(attempt=self.attempt, request_size=self.request_size,
                                    channel_state=lambda: self.state,
                                    start_attempt=lambda obs, k, *, timeout_ns, remaining_validity_ns,
                                    wait_for_ready: FakeHandle(self, k, timeout_ns, remaining_validity_ns,
                                                               wait_for_ready))
        self.req = Requester(self.config, policy, clock=lambda: self.now, emit=self.emit, transport=transport,
                             validate=self.validate, executor=self.execute, sleep=self.sleep, policy=self.policy,
                             estimator=self.estimator, local_model_name=self.policy.local_model,
                             remote_manifest_sha256=TINY_HEX,
                             local_manifest_sha256=NANO_HEX if self.policy.local_model == "nano" else TINY_HEX)


class PolicyPlacementTests(unittest.TestCase):
    def test_initial_placement_carries_estimates_eligible_and_excluded(self):
        env = PolicyEnv("B2")
        env.run(env.obs())
        (initial,) = env.event("placement", phase="initial")
        self.assertEqual((initial["policy"], initial["decision"], initial["estimate_source"]), ("B2", "local", "missing"))
        self.assertEqual((initial["local_estimate_ns"], initial["remote_estimate_ns"]), (110, 210))
        self.assertEqual((initial["eligible"], initial["excluded"], initial["feedback_samples"]),
                         (["local", "remote"], {}, 0))
        self.assertIsNone(initial["estimate_age_ns"])      # absent when missing (the writer drops None)
        env = PolicyEnv("B3", state="SHUTDOWN")
        env.run(env.obs())
        (initial,) = env.event("placement", phase="initial")
        self.assertEqual((initial["decision"], initial["eligible"], initial["excluded"]),
                         ("local", ["local"], {"remote": "REMOTE_UNAVAILABLE"}))

    def test_rpc_end_feeds_tracker_only_on_ok(self):
        env = PolicyEnv("B1")
        env.script = [(status("RESOURCE_EXHAUSTED"), 5), (status("INTERNAL"), 6), (OK, 40)]
        env.run(env.obs(0))
        env.run(env.obs(1))
        self.assertEqual(env.estimator.tracker.snapshot(env.now)[1], "missing")
        env.run(env.obs(2))
        reply, source, _, samples = env.estimator.tracker.snapshot(env.now)
        self.assertEqual((reply, source, samples), (40, "recent", 1))

    def test_local_first_choice_is_terminal_for_b2_to_b5(self):
        for name in ("B2", "B3", "B4", "B5"):
            env = PolicyEnv(name, state="SHUTDOWN" if name == "B5" else "READY")
            env.exec_error = True
            obs = env.run(env.obs())
            self.assertEqual(env.event("placement", phase="initial")[0]["decision"], "local", name)
            self.assertEqual((env.terminal(obs), len(env.calls), len(env.event("rpc_start"))),
                             ("LOCAL_EXECUTION_FAILED", 0, 0), name)
            env.assert_one_terminal_per_offer(self)

    def test_no_feasible_route_emits_one_terminal(self):
        for name in ("B2", "B3", "B4", "B5", "par-nano"):
            env = PolicyEnv(name, state="SHUTDOWN")
            env.at(1000)                                        # t >= C: local is past the cutoff too
            obs = env.run(env.obs())
            self.assertEqual(env.terminal(obs), "NO_FEASIBLE_ROUTE", name)
            (skip,) = env.event("placement", decision="skip")
            self.assertEqual((skip["phase"], skip["reason"], skip["eligible"]), ("initial", "NO_FEASIBLE_ROUTE", []))
            self.assertEqual(len(env.event("app_terminal")), 1)
            self.assertEqual((len(env.calls), len(env.executed)), (0, 0))
        env = PolicyEnv("B3")                                   # both routes screened out by their estimates
        env.at(900)
        self.assertEqual(env.terminal(env.run(env.obs())), "NO_FEASIBLE_ROUTE")
        self.assertEqual(env.event("placement")[0]["excluded"],
                         {"local": "LOCAL_ESTIMATE_LATE", "remote": "REMOTE_ESTIMATE_LATE"})

    def test_seq_nano_reserve_uses_nano_estimate_and_records_manifest(self):
        env = PolicyEnv("seq-nano", local_service=50)
        env.script = [(status("RESOURCE_EXHAUSTED"), 5)]
        obs = env.run(env.obs())
        (initial,) = env.event("placement", phase="initial")
        self.assertEqual((initial["decision"], initial["reserve_ns"]), ("remote", 50 + 10 + 20))   # nano + handoff
        self.assertEqual(env.calls[0]["timeout"], 1000 - 80)
        (terminal,) = env.event("app_terminal")
        self.assertEqual((terminal["reason"], terminal["winner_route"], terminal["winner_model"]),
                         ("SUCCESS", "local", "nano"))
        self.assertEqual(terminal["winner_model_manifest_sha256"], NANO_HEX)
        self.assertEqual(env.event("dispatch")[0]["model"], "nano")
        self.assertEqual(env.event("work_end")[0]["model"], "nano")
        self.assertTrue(env.req.policy.fallback_allowed and obs.fallback_used)

    def test_remote_winner_records_the_remote_manifest(self):
        env = PolicyEnv("B1")
        env.script = [(OK, 10)]
        env.run(env.obs())
        self.assertEqual(env.event("app_terminal")[0]["winner_model_manifest_sha256"], TINY_HEX)


class ParallelTests(unittest.TestCase):
    def test_parallel_local_wins_and_cancels_rpc_without_retry(self):
        env = PolicyEnv("par-nano", local_service=50)
        env.during = lambda: env.req.step_local()                 # the local worker finishes while the RPC runs
        obs = env.obs()
        env.req.offer(obs)
        env.req.handle(obs)
        (initial,) = env.event("placement", phase="initial")
        self.assertEqual((initial["decision"], initial["eligible"]), ("parallel", ["local", "remote"]))
        (terminal,) = env.event("app_terminal")
        self.assertEqual((terminal["reason"], terminal["winner_route"], terminal["winner_model"]),
                         ("SUCCESS", "local", "nano"))
        (end,) = env.event("rpc_end")
        self.assertEqual((end["status"], end["status_source"], end["requester_cancelled"]), ("CANCELLED", "library", True))
        self.assertEqual(len(env.event("rpc_start")), 1)          # a cancel never retries
        self.assertFalse(terminal["retry_used"])
        self.assertEqual(env.event("placement", phase="parallel", decision="local")[0]["reserve_ns"], 0)
        env.assert_one_terminal_per_offer(self)

    def test_parallel_remote_wins_and_withdraws_queued_local(self):
        env = PolicyEnv("par-nano")
        env.script = [(OK, 20)]
        obs = env.obs()
        env.req.offer(obs)
        env.req.handle(obs)
        (terminal,) = env.event("app_terminal")
        self.assertEqual((terminal["reason"], terminal["winner_route"], terminal["winner_model"]),
                         ("SUCCESS", "remote", "tiny"))
        (withdraw,) = env.event("queue", action="withdraw")
        self.assertEqual((withdraw["pending"], withdraw["active"]), (0, 0))
        self.assertFalse(env.req.step_local())
        self.assertEqual(env.executed, [])
        self.assertEqual(env.event("rpc_end")[0]["requester_cancelled"], False)

    def test_parallel_remote_wins_while_local_runs_local_is_trace_only(self):
        env = PolicyEnv("par-nano", local_service=50)
        env.script = [(OK, 20)]
        started, release = threading.Event(), threading.Event()
        inner = env.execute

        def blocking(obs):
            started.set()
            self.assertTrue(release.wait(5))
            return inner(obs)

        env.req.executor = blocking
        env.during = lambda: self.assertTrue(started.wait(5))     # the remote reply lands once local is running
        ready = threading.Semaphore(0)
        env.req.on_local_ready = ready.release
        worker = threading.Thread(target=lambda: (ready.acquire(), env.req.step_local()))
        worker.start()
        obs = env.obs()
        env.req.offer(obs)
        env.req.handle(obs)
        self.assertEqual(env.event("app_terminal")[0]["winner_route"], "remote")
        self.assertEqual(env.event("queue", action="withdraw"), [])    # already running: not withdrawn
        release.set()
        worker.join(5)
        (local,) = env.event("result_validation", route="local")
        self.assertEqual((local["outcome"], local["committed"]), ("valid", False))
        self.assertEqual(len(env.event("work_end")), 1)
        self.assertEqual(len(env.event("app_terminal")), 1)
        self.assertEqual(env.req.lane.counts(), (0, 0))

    def test_parallel_remote_refusal_leaves_local_running(self):
        env = PolicyEnv("par-nano", local_service=50)
        env.script = [(status("RESOURCE_EXHAUSTED"), 5)]
        obs = env.obs()
        env.req.offer(obs)
        env.req.handle(obs)
        self.assertFalse(obs.done)
        self.assertEqual(env.req.lane.counts(), (1, 0))
        self.assertEqual(env.event("rpc_end")[0]["status"], "RESOURCE_EXHAUSTED")
        env.req.step_local()
        (terminal,) = env.event("app_terminal")
        self.assertEqual((terminal["reason"], terminal["winner_route"]), ("SUCCESS", "local"))
        self.assertEqual(terminal["last_remote_status"], "RESOURCE_EXHAUSTED")

    def test_parallel_both_fail_gives_all_routes_failed_once(self):
        for local_first in (False, True):
            env = PolicyEnv("par-nano", local_service=50)
            env.exec_error = True
            env.script = [(status("RESOURCE_EXHAUSTED"), 5)]
            if local_first:
                env.during = lambda: env.req.step_local()
            obs = env.obs()
            env.req.offer(obs)
            env.req.handle(obs)
            while env.req.step_local():
                pass
            self.assertEqual(env.terminal(obs), "ALL_ROUTES_FAILED", local_first)
            self.assertEqual(len(env.event("app_terminal")), 1)
            env.assert_one_terminal_per_offer(self)
        env = PolicyEnv("par-nano", state="SHUTDOWN", local_service=50)      # only the local branch exists
        env.exec_error = True
        self.assertEqual(env.terminal(env.run(env.obs())), "ALL_ROUTES_FAILED")

    def test_withdraw_races_pop_without_slot_leak(self):
        lane = LocalLane(workers=2, max_pending=200)
        items = [object() for _ in range(200)]
        for item in items:
            self.assertTrue(lane.offer(item))
        popped, withdrawn = [], []

        def popper():
            while True:
                item = lane.pop()
                if item is None:
                    return
                popped.append(item)
                lane.done()

        thread = threading.Thread(target=popper)
        thread.start()
        for item in items:
            if lane.withdraw(item):
                withdrawn.append(item)
        thread.join(5)
        self.assertEqual(len(popped) + len(withdrawn), 200)
        self.assertEqual(len({id(i) for i in popped + withdrawn}), 200)           # each item exactly once
        self.assertEqual(lane.counts(), (0, 0))
        self.assertTrue(lane.has_capacity and lane.wait_idle(0))
        self.assertFalse(lane.withdraw(items[0]))

    def test_drain_waits_for_losing_local_work(self):
        env = PolicyEnv("par-nano")
        env.req.lane.offer(object())
        env.req.lane.pop()                                       # a losing local item is still running
        self.assertEqual(env.req.in_flight, 0)
        self.assertFalse(env.req.drain(0.05))
        timer = threading.Timer(0.05, env.req.lane.done)
        timer.start()
        self.assertTrue(env.req.drain(5))
        timer.join()


if __name__ == "__main__":
    unittest.main()
