import json
import unittest

from fleetmesh.faults import FaultInjector, FaultPlanError, parse_plan

PLAN = json.dumps({"faults": [
    {"hook": "after_inference_delay", "select": {"request_id": "ab12"}, "delay_ms": 30},
    {"hook": "before_commit_delay", "select": {"schedule_index": 3}, "delay_ms": 7},
    {"hook": "fail_execution", "select": {"request_id": "cd"}},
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
        self.assertEqual(helper.delay_ns("after_inference_delay", request_id="ab12"), 30_000_000)
        self.assertEqual(helper.delay_ns("after_inference_delay", request_id="ff"), 0)
        self.assertEqual(helper.delay_ns("before_send_delay", request_id="ab12"), 0)
        self.assertTrue(helper.fail_execution(request_id="cd"))
        self.assertFalse(helper.fail_execution(request_id="ab12"))
        self.assertEqual([e[1]["hook"] for e in events], ["after_inference_delay", "fail_execution"])
        pi = FaultInjector(plan, "pi")
        self.assertEqual(pi.delay_ns("before_commit_delay", schedule_index=3), 7_000_000)
        self.assertEqual(pi.delay_ns("before_commit_delay", schedule_index=4), 0)
        with self.assertRaises(ValueError):
            pi.delay_ns("after_inference_delay", request_id="ab12")

    def test_bad_plans(self):
        one = {"hook": "before_send_delay", "select": {"request_id": "ab"}, "delay_ms": 1}
        bad = [
            {"faults": [{"hook": "nope", "select": {"schedule_index": 1}, "delay_ms": 1}]},
            {"faults": [{"hook": "before_send_delay", "select": {"schedule_index": 1}}]},
            {"faults": [{"hook": "before_send_delay", "select": {"schedule_index": -1}, "delay_ms": 1}]},
            {"faults": [{"hook": "before_send_delay", "select": {"request_id": "XY"}, "delay_ms": 1}]},
            {"faults": [{"hook": "before_send_delay", "select": {"request_id": "ab", "schedule_index": 1},
                         "delay_ms": 1}]},
            {"faults": [{"hook": "fail_execution", "select": {"request_id": "ab"}, "delay_ms": 1}]},
            {"faults": [one, one]},
            {"other": []},
        ]
        for raw in bad:
            with self.assertRaises(FaultPlanError, msg=raw):
                parse_plan(json.dumps(raw).encode(), allow=True)


if __name__ == "__main__":
    unittest.main()
