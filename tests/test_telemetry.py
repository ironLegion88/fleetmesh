import io
import json
import threading
import unittest

from fleetmesh.telemetry import EVENTS, TraceWriter

RUN = "0a" * 16


def writer(clock=None):
    stream = io.StringIO()
    return TraceWriter("pi", RUN, stream, clock or (lambda: 5)), stream


class TraceWriterTests(unittest.TestCase):
    def test_common_fields_and_omitted_absent_values(self):
        trace, stream = writer()
        trace.emit("queue", request_id="ab", action="enqueue", reason=None, pending=1, active=0)
        record = json.loads(stream.getvalue())
        self.assertEqual(record, {"schema_version": 1, "event_type": "queue", "run_id": RUN, "node": "pi",
                                  "event_seq": 0, "monotonic_ns": 5, "request_id": "ab", "action": "enqueue",
                                  "pending": 1, "active": 0})
        self.assertNotIn("reason", record)

    def test_event_seq_strictly_increasing_under_threads(self):
        counter = iter(range(10_000))
        trace, stream = writer(lambda: next(counter))

        def work():
            for _ in range(100):
                trace.emit("cache", request_id="ab", action="evict", entries=1, bytes=2)

        threads = [threading.Thread(target=work) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        records = [json.loads(line) for line in stream.getvalue().splitlines()]
        self.assertEqual([r["event_seq"] for r in records], list(range(800)))
        times = [r["monotonic_ns"] for r in records]
        self.assertEqual(times, sorted(times))

    def test_rejects_negative_and_non_integer_counters(self):
        trace, stream = writer()
        for field, value in (("work_expiry_ns", -1), ("pending", -1), ("pending", 1.5), ("pending", True),
                             ("pending", "1")):
            with self.assertRaises(ValueError, msg=(field, value)):
                trace.emit("queue", request_id="ab", **{field: value})
        with self.assertRaises(ValueError):
            trace.emit("rpc_end", request_id="ab", response_proto_bytes=-1)
        self.assertEqual(stream.getvalue(), "")

    def test_rejects_non_hex_ids_and_digests(self):
        trace, _ = writer()
        for value in ("AB", "xyz", "", 5):
            with self.assertRaises(ValueError, msg=value):
                trace.emit("queue", request_id=value)
        with self.assertRaises(ValueError):
            trace.emit("offer", request_id="ab", jpeg_sha256="ABCD")
        with self.assertRaises(ValueError):
            TraceWriter("pi", "RUN", io.StringIO(), lambda: 0)

    def test_rejects_bad_node_unknown_event_field_and_negative_clock(self):
        with self.assertRaises(ValueError):
            TraceWriter("laptop", RUN, io.StringIO(), lambda: 0)
        trace, _ = writer()
        with self.assertRaises(ValueError):
            trace.emit("nonsense")
        with self.assertRaises(ValueError):
            trace.emit("queue", surprise=1)
        with self.assertRaises(ValueError):
            trace.emit("queue", event_seq=3)
        with self.assertRaises(ValueError):
            trace.emit("run_end", counters={"a": None})
        negative, _ = writer(lambda: -1)
        with self.assertRaises(ValueError):
            negative.emit("queue", request_id="ab")

    def test_limits_and_counters_are_nested_nonnegative_integers(self):
        trace, _ = writer()
        trace.emit("run_start", limits={"helper": {"workers": 1}, "max_pixels": 5})
        trace.emit("run_end", counters={"offered": 0})
        for bad in ({"a": -1}, {"a": 1.5}, {"a": True}, {"a": "1"}, {"a": {"b": -2}}, {"": 1}, [1], 3):
            for event, field in (("run_start", "limits"), ("run_end", "counters")):
                with self.assertRaises(ValueError, msg=bad):
                    trace.emit(event, **{field: bad})

    def test_week3_events_and_fields_validate(self):
        trace, stream = writer()
        trace.emit("run_start", role="foreground", policy="B3", rule="shared-placement", guard="fixed-allowance",
                   local_model="tiny", policy_config_sha256="ab" * 32, policy_settings_status="test-provisional",
                   foreground_schedule_sha256="cd" * 32)
        trace.emit("placement", request_id="ab", phase="initial", decision="parallel", reason="NO_FEASIBLE_ROUTE",
                   policy="par-nano", local_estimate_ns=1, estimate_age_ns=2, feedback_samples=3,
                   eligible=["local", "remote"], excluded={"remote": "REMOTE_UNAVAILABLE"}, estimate_source="stale")
        trace.emit("rpc_end", request_id="ab", requester_cancelled=True, status="CANCELLED")
        trace.emit("queue", request_id="ab", action="withdraw", pending=0, active=0)
        trace.emit("dispatch", request_id="ab", model="nano")
        trace.emit("work_end", request_id="ab", model="nano")
        trace.emit("app_terminal", request_id="ab", winner_model_manifest_sha256="ef" * 32,
                   reason="ALL_ROUTES_FAILED")
        trace.emit("guard", request_id="ab", guard="foreground", action="recheck_refuse", reason="FOREGROUND_RISK",
                   decision_ns=9, usage_ns=1, allowance_ns=2, window_ns=3, estimate_ns=4, service_ns=5, overrun_ns=0,
                   committed_ns=6, min_slack_ns=7, deficit_ns=8, binding_release_ns=9, binding_deadline_ns=10,
                   sample_ns=11, sample_age_ns=12, fg_backlog=1, snapshot_seq=4)
        trace.emit("foreground_release", schedule_index=0, observation_id=7, jpeg_sha256="ab" * 32, release_ns=1,
                   deadline_ns=2, handled_ns=3, backlog=1, admitted=True)
        trace.emit("foreground_terminal", schedule_index=0, outcome="missed", reason="LATE", release_ns=1,
                   deadline_ns=2, dispatch_ns=3, physical_done_ns=4, service_ns=1, response_ns=3, decode_ns=0,
                   preprocess_ns=0, onnx_ns=1, postprocess_ns=0)
        trace.emit("resource_sample", source="sysfs", values={"gpu_util": 5, "nested": {"x": 1}})
        self.assertEqual(len(stream.getvalue().splitlines()), 11)
        for bad in ({"backlog": -1}, {"admitted": True, "schedule_index": -1}):
            with self.assertRaises(ValueError, msg=bad):
                trace.emit("foreground_release", **bad)
        for bad in ({"gpu": -1}, {"gpu": 1.5}, {"gpu": True}, {"gpu": None}):
            with self.assertRaises(ValueError, msg=bad):
                trace.emit("resource_sample", source="x", values=bad)
        with self.assertRaises(ValueError):
            trace.emit("placement", eligible=["local"], excluded={"remote": None})
        with self.assertRaises(ValueError):
            trace.emit("run_start", policy_config_sha256="XYZ")

    def test_signed_quantities_use_split_nonnegative_fields(self):
        trace, stream = writer()
        trace.emit("guard", min_slack_ns=5)                       # slack when every job fits
        trace.emit("guard", deficit_ns=7)                         # deficit when one fails
        for field in ("min_slack_ns", "deficit_ns", "overrun_ns", "sample_age_ns"):
            with self.assertRaises(ValueError, msg=field):
                trace.emit("guard", **{field: -1})
        with self.assertRaises(ValueError):
            trace.emit("guard", slack_ns=-1)                      # no signed field exists
        self.assertEqual(len(stream.getvalue().splitlines()), 2)

    def test_every_event_type_is_writable(self):
        trace, _ = writer()
        for event_type in EVENTS:
            trace.emit(event_type)


if __name__ == "__main__":
    unittest.main()
