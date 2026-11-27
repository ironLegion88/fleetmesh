"""Layer L: the fault proxy modes against an in-process fake-detector helper, and the dedup probe."""

from io import BytesIO
import random
import time
import unittest
import uuid

from PIL import Image

from fleetmesh.dedup_probe import ProbeError, parse_steps, run_probe
from fleetmesh.fake_detector import MANIFEST_DIGEST
from fleetmesh.fault_proxy import FaultProxy, ScriptError, parse_script
from fleetmesh.rpc import call_attempt, new_identity, open_channel
from test_rpc_loopback import PI, RUN, S, Rig

MAX_JPEG = 100_000


def noisy(n):
    rng = random.Random(n)
    image = Image.new("RGB", (40, 40))
    image.putdata([(rng.randrange(256), rng.randrange(256), rng.randrange(256)) for _ in range(1600)])
    buffer = BytesIO()
    image.save(buffer, "JPEG", quality=95)
    return buffer.getvalue()


class ProxyRig(Rig):
    def __init__(self, test, script, **kw):
        super().__init__(test, **kw)
        self.faults = []
        self.proxy = FaultProxy((PI, self.port), script, emit=lambda e, **f: self.faults.append(f)).start()
        test.addCleanup(self.proxy.stop)
        self.via = open_channel(PI, self.proxy.port, MAX_JPEG)
        test.addCleanup(self.via.close)

    def call_via(self, n=1, attempt=1, timeout=3 * S, wait_for_ready=False):
        data = noisy(n)
        identity = new_identity(RUN, n, data, MANIFEST_DIGEST, request_id=uuid.UUID(int=n), attempt_number=attempt)
        return call_attempt(self.via, data, identity, timeout_ns=timeout, remaining_validity_ns=timeout,
                            wait_for_ready=wait_for_ready)


class ScriptTests(unittest.TestCase):
    def test_script_validation(self):
        parse_script({"connections": [{"mode": "refuse"}, {"mode": "delay", "ms": 5}]})
        for bad in ({"connections": [{"mode": "delay"}]}, {"connections": [{"mode": "pass", "ms": 1}]},
                    {"connections": [{"mode": "nope"}]}, {"extra": 1}, {"default": {"mode": "reset_after", "ms": -1}}):
            with self.assertRaises(ScriptError):
                parse_script(bad)

    def test_probe_step_validation(self):
        step = {"at_ms": 0, "label": "a", "request": "r", "attempt": 1, "timeout_ms": 100, "observation": 1}
        parse_steps({"steps": [step]})
        for bad in ({"steps": []}, {"steps": [dict(step, mutate="bogus")]}, {"steps": [step, step]},
                    {"steps": [{"label": "x"}]}):
            with self.assertRaises(ProbeError):
                parse_steps(bad)


class ProxyModeTests(unittest.TestCase):
    def test_pass_forwards_and_traces_a_fault_event(self):
        rig = ProxyRig(self, {"connections": [{"mode": "pass"}]})
        attempt = rig.call_via()
        self.assertEqual((attempt.outcome.status, attempt.disposition), ("OK", "EXECUTED"))
        self.assertEqual(rig.faults, [{"hook": "proxy", "action": "pass#1", "delay_ns": None}])

    def test_refuse_gives_unavailable_with_no_admission(self):
        rig = ProxyRig(self, {"connections": [{"mode": "refuse"}]})
        attempt = rig.call_via()
        self.assertEqual((attempt.outcome.status, attempt.outcome.status_source), ("UNAVAILABLE", "library"))
        self.assertEqual(rig.events_of("admission"), [])
        retry = rig.call_via(attempt=2, wait_for_ready=True)     # connection 2 passes
        self.assertEqual(retry.outcome.status, "OK")

    def test_refuse_window_refuses_then_passes(self):
        rig = ProxyRig(self, {"default": {"mode": "refuse_window", "ms": 300}})
        self.assertEqual(rig.call_via().outcome.status, "UNAVAILABLE")
        time.sleep(0.4)
        self.assertEqual(rig.call_via(attempt=2, wait_for_ready=True).outcome.status, "OK")
        self.assertEqual(rig.faults[0]["action"], "refuse#1")
        self.assertTrue(rig.faults[-1]["action"].startswith("pass#"))

    def test_reset_after_admission_gives_unavailable_then_attach(self):
        rig = ProxyRig(self, {"connections": [{"mode": "reset_after", "ms": 20}]}, service_ms=400)
        attempt = rig.call_via()
        self.assertEqual((attempt.outcome.status, attempt.outcome.status_source), ("UNAVAILABLE", "library"))
        self.assertEqual(len(rig.events_of("admission", action="accept")), 1)
        retry = rig.call_via(attempt=2, wait_for_ready=True)
        self.assertEqual((retry.outcome.status, retry.disposition, retry.origin_attempt), ("OK", "ATTACHED", 1))
        self.assertEqual(len(rig.events_of("dispatch")), 1)

    def test_blackhole_times_out_as_library_deadline(self):
        rig = ProxyRig(self, {"connections": [{"mode": "blackhole"}]})
        attempt = rig.call_via(timeout=S // 2)
        self.assertEqual((attempt.outcome.status, attempt.outcome.status_source), ("DEADLINE_EXCEEDED", "library"))
        self.assertEqual(rig.events_of("admission"), [])

    def test_delay_shifts_the_helpers_view_of_the_deadline(self):
        # The timeout header is relative, so a delayed request still shows the helper the full timeout:
        # its deadline lags the Pi's by d. Service 500 ms finishes inside the helper's window but after the
        # Pi's 600 ms deadline (d = 300 ms): the Pi times out while the helper sends OK (cross-clock late result).
        d_ms = 300
        rig = ProxyRig(self, {"default": {"mode": "delay", "ms": d_ms}}, service_ms=500)
        attempt = rig.call_via(timeout=600_000_000)
        self.assertEqual((attempt.outcome.status, attempt.outcome.status_source), ("DEADLINE_EXCEEDED", "library"))
        (accepted,) = rig.events_of("admission", action="accept")
        self.assertGreater(accepted["rpc_remaining_ns"], 550_000_000)
        deadline = time.monotonic() + 3
        while not rig.events_of("waiter_end") and time.monotonic() < deadline:
            time.sleep(0.02)
        (ended,) = rig.events_of("waiter_end")
        self.assertEqual(ended["outcome"], "sent_ok")
        self.assertEqual(rig.faults[0]["delay_ns"], d_ms * 1_000_000)


class ProbeTests(unittest.TestCase):
    def test_cancel_then_attempt_two_attaches_with_one_dispatch(self):
        rig = Rig(self, service_ms=300)
        events = []
        steps = parse_steps({"steps": [
            {"at_ms": 0, "label": "a1", "request": "r1", "attempt": 1, "timeout_ms": 2000, "observation": 1,
             "cancel_after_ms": 80},
            {"at_ms": 120, "label": "a2", "request": "r1", "attempt": 2, "timeout_ms": 2000, "observation": 1}]})
        # the probe builds identities from its own run hex, so the gate must name the same run
        run_probe(steps, channel=rig.channel, run_hex=RUN.hex, jpegs={1: noisy(1)}, manifest_digest=MANIFEST_DIGEST,
                  max_jpeg_bytes=MAX_JPEG, emit=lambda e, **f: events.append((e, f)))
        ends = {f["attempt_number"]: f for e, f in events if e == "rpc_end"}
        self.assertEqual(ends[1]["status"], "CANCELLED")
        self.assertEqual((ends[2]["status"], ends[2]["disposition"], ends[2]["origin_attempt_number"]),
                         ("OK", "ATTACHED", 1))
        self.assertEqual(len(rig.events_of("dispatch")), 1)

    def test_mutations_are_refused_without_dispatch(self):
        rig = Rig(self)
        events = []
        steps = parse_steps({"steps": [
            {"at_ms": 0, "label": "m", "request": "r1", "attempt": 1, "timeout_ms": 1000, "observation": 1,
             "mutate": "manifest"},
            {"at_ms": 0, "label": "n", "request": "r2", "attempt": 1, "timeout_ms": 1000, "observation": 1,
             "mutate": "nonjpeg"},
            {"at_ms": 0, "label": "d", "request": "r3", "attempt": 1, "timeout_ms": 1000, "observation": 1,
             "mutate": "bad_digest"}]})
        run_probe(steps, channel=rig.channel, run_hex=RUN.hex, jpegs={1: noisy(1)}, manifest_digest=MANIFEST_DIGEST,
                  max_jpeg_bytes=MAX_JPEG, emit=lambda e, **f: events.append((e, f)))
        reasons = sorted(f["failure_reason"] for e, f in events if e == "rpc_end")
        self.assertEqual(reasons, ["DIGEST_MISMATCH", "INVALID_IMAGE", "MODEL_NOT_ALLOWED"])
        self.assertEqual(rig.events_of("dispatch"), [])


class DelayedCloseTests(unittest.TestCase):
    def test_a_delayed_client_close_still_reaches_the_upstream_after_the_client_and_the_stop(self):
        """A cancel or close sent by a client that is already gone, or by a proxy stop, keeps its delay (F21)."""
        import socket
        import threading
        upstream = socket.socket()
        upstream.bind((PI, 0))
        upstream.listen()
        seen = {}

        def serve():
            conn, _ = upstream.accept()
            while True:
                data = conn.recv(100)
                seen.setdefault("data", time.monotonic())
                if not data:
                    seen["eof"] = time.monotonic()
                    return
        threading.Thread(target=serve, daemon=True).start()
        proxy = FaultProxy((PI, upstream.getsockname()[1]), {"default": {"mode": "delay", "ms": 400}},
                           drain_s=3.0).start()
        client = socket.create_connection((PI, proxy.port))
        started = time.monotonic()
        client.send(b"x" * 400)
        time.sleep(0.1)
        client.close()                       # the client is gone at ~0.1 s
        proxy.stop()                         # and the proxy is told to stop at once
        time.sleep(0.2)
        upstream.close()
        self.assertGreaterEqual(seen["eof"] - started, 0.4)          # close delivered no earlier than its delay


if __name__ == "__main__":
    unittest.main()
