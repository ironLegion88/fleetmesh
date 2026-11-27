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

    def test_every_event_type_is_writable(self):
        trace, _ = writer()
        for event_type in EVENTS:
            trace.emit(event_type)


if __name__ == "__main__":
    unittest.main()
