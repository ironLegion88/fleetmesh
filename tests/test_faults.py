import json
import unittest

from fleetmesh.faults import FaultInjector, FaultPlanError, deterministic_request_id, parse_plan

AB, CD, FF = "ab" * 16, "cd" * 16, "ff" * 16
PLAN = json.dumps({"faults": [
    {"hook": "after_inference_delay", "select": {"request_id": AB}, "delay_ms": 30},
    {"hook": "before_commit_delay", "select": {"schedule_index": 3}, "delay_ms": 7},
    {"hook": "fail_execution", "select": {"request_id": CD}},
]}).encode()


class FaultTests(unittest.TestCase):
    def test_loading_requires_allow(self):
        with self.assertRaises(FaultPlanError):
            parse_plan(PLAN)
        with self.assertRaises(FaultPlanError):
            parse_plan(PLAN, allow=1)
        self.assertEqual(len(parse_plan(PLAN, allow=True).faults), 3)

    def test_selectors_hooks_and_events(self):
        events = []
        plan = parse_plan(PLAN, allow=True)
        helper = FaultInjector(plan, "helper", lambda event, **fields: events.append((event, fields)))
        self.assertEqual(helper.delay_ns("after_inference_delay", request_id=AB), 30_000_000)
        self.assertEqual(helper.delay_ns("after_inference_delay", request_id=FF), 0)
        self.assertEqual(helper.delay_ns("before_send_delay", request_id=AB), 0)
        self.assertTrue(helper.fail_execution(request_id=CD))
        self.assertFalse(helper.fail_execution(request_id=AB))
        self.assertEqual([e[1]["hook"] for e in events], ["after_inference_delay", "fail_execution"])
        pi = FaultInjector(plan, "pi")
        self.assertEqual(pi.delay_ns("before_commit_delay", schedule_index=3), 7_000_000)
        self.assertEqual(pi.delay_ns("before_commit_delay", schedule_index=4), 0)
        with self.assertRaises(ValueError):
            pi.delay_ns("after_inference_delay", request_id=AB)

    def test_bad_plans(self):
        one = {"hook": "before_send_delay", "select": {"request_id": AB}, "delay_ms": 1}
        bad = [
            {"faults": [{"hook": "nope", "select": {"schedule_index": 1}, "delay_ms": 1}]},
            {"faults": [{"hook": "before_send_delay", "select": {"schedule_index": 1}}]},
            {"faults": [{"hook": "before_send_delay", "select": {"schedule_index": -1}, "delay_ms": 1}]},
            {"faults": [{"hook": "before_send_delay", "select": {"request_id": "XY"}, "delay_ms": 1}]},
            {"faults": [{"hook": "before_send_delay", "select": {"request_id": "ab", "schedule_index": 1},
                         "delay_ms": 1}]},
            {"faults": [{"hook": "fail_execution", "select": {"request_id": AB}, "delay_ms": 1}]},
            {"faults": [one, one]},
            {"faults": [{"hook": "before_send_delay", "select": {"schedule_index": 1}, "delay_ms": 1}]},
            {"faults": [{"hook": "fail_execution", "select": {"schedule_index": 1}}]},
            {"faults": [{"hook": "before_send_delay", "select": {"request_id": "ab"}, "delay_ms": 1}]},
            {"faults": [{"hook": "before_send_delay", "select": {"request_id": "ab" * 17}, "delay_ms": 1}]},
            {"faults": [{"hook": "before_send_delay", "select": {"observation_id": -1}, "delay_ms": 1}]},
            {"other": []},
        ]
        for raw in bad:
            with self.assertRaises(FaultPlanError, msg=raw):
                parse_plan(json.dumps(raw).encode(), allow=True)


class ObservationSelectorTests(unittest.TestCase):
    def test_helper_selects_by_observation_id_and_requester_ids_are_deterministic(self):
        plan = parse_plan(json.dumps({"faults": [
            {"hook": "before_send_delay", "select": {"observation_id": 7}, "delay_ms": 5},
            {"hook": "fail_execution", "select": {"observation_id": 9}}]}).encode(), allow=True)
        helper = FaultInjector(plan, "helper")
        self.assertEqual(helper.delay_ns("before_send_delay", request_id=AB, observation_id=7), 5_000_000)
        self.assertEqual(helper.delay_ns("before_send_delay", request_id=AB, observation_id=8), 0)
        self.assertTrue(helper.fail_execution(request_id=AB, observation_id=9))
        first = deterministic_request_id("01" * 16, 7)
        self.assertEqual(first, deterministic_request_id("01" * 16, 7))
        self.assertNotEqual(first, deterministic_request_id("01" * 16, 8))
        self.assertEqual(len(first), 32)
        by_id = parse_plan(json.dumps({"faults": [{"hook": "before_send_delay", "select": {"request_id": first},
                                                   "delay_ms": 1}]}).encode(), allow=True)
        self.assertEqual(FaultInjector(by_id, "helper").delay_ns("before_send_delay", request_id=first), 1_000_000)


if __name__ == "__main__":
    unittest.main()
