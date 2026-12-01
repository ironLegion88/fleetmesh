import os
from pathlib import Path
import tempfile
import unittest

from fleetmesh import helper_admission
from fleetmesh.helper_admission import (AdmissionGuard, Coordinator, RunClosedError, RunGate, Submission,
                                        WorkOutcome)

RUN = b"\x01" * 16
MODEL = b"\x09" * 32
BIG = 2 ** 62


def rid(n):
    return n.to_bytes(16, "big")


class Guard(AdmissionGuard):
    name = "test"

    def __init__(self):
        self.reserve_refusal = self.recheck_refusal = None
        self.reserved, self.released, self.charges = [], [], []

    def reserve(self, key):
        if self.reserve_refusal:
            return self.reserve_refusal
        self.reserved.append(key)

    def recheck(self, key):
        return self.recheck_refusal

    def charge(self, key, dispatch_ns, physical_done_ns):
        self.charges.append((key, dispatch_ns, physical_done_ns))

    def release(self, key):
        self.released.append(key)


class Harness:
    """Fake clock at `base` plus relative time t; the detector advances the clock by a per-key service."""

    def __init__(self, base=0, **overrides):
        self.base, self.now = base, base
        self.events, self.service, self.fail, self.calls = [], {}, {}, []
        self.guard = Guard()
        config = dict(workers=1, max_pending=2, waiter_limit=2, dedup_max_keys=16, cache_max_entries=4,
                      cache_max_bytes=1000)
        config.update(overrides)
        self.coord = Coordinator(clock=lambda: self.now, detector=self.detect, guard=self.guard,
                                 emit=lambda event, **fields: self.events.append((event, fields)), **config)

    def at(self, t):
        self.now = self.base + t

    def key(self, n):
        return (RUN, rid(n))

    def detect(self, work):
        n = int.from_bytes(work.key[1], "big")
        self.calls.append(n)
        self.now += self.service.get(n, 10)
        if n in self.fail:
            return WorkOutcome(failure=self.fail[n])
        return WorkOutcome(result=("det", n), size=50)

    def sub(self, n, attempt, obs=None, jpeg_digest=None, model=MODEL):
        return Submission(RUN, rid(n), attempt, n if obs is None else obs,
                          bytes([n]) * 32 if jpeg_digest is None else jpeg_digest, model, b"jpeg")

    def submit(self, n, attempt, w, t_in=None, **kw):
        return self.coord.submit(self.sub(n, attempt, **kw), self.base + w,
                                 t_in=self.now if t_in is None else self.base + t_in)

    def finish(self, work, done, publish_at=None, size=50):
        self.at(done)
        physical = self.now
        if publish_at is not None:
            self.at(publish_at)
        self.coord.complete(work.key, physical, ("det", int.from_bytes(work.key[1], "big")), size)

    def event(self, name, **match):
        return [f for e, f in self.events if e == name and all(f.get(k) == v for k, v in match.items())]

    def dispatches(self, n):
        return self.coord.dispatch_count.get(self.key(n), 0)


class AdmissionTableTests(unittest.TestCase):
    def test_new_key_accepts_queues_and_reserves(self):
        h = Harness()
        h.at(5)
        result = h.submit(1, 1, 100)
        self.assertEqual((result.action, result.waiter.created), ("accept", True))
        self.assertEqual((h.coord.pending, h.coord.active, len(h.coord.ledger)), (1, 0, 1))
        self.assertEqual(h.guard.reserved, [h.key(1)])
        entry = h.coord.ledger.get(h.key(1))
        self.assertEqual((entry.expiry, entry.origin, entry.state), (h.base + 100, 1, "QUEUED"))
        self.assertEqual(h.event("queue", action="enqueue")[0]["pending"], 1)
        self.assertEqual(h.event("admission")[0]["action"], "accept")

    def test_first_observed_attempt_two_may_create_the_entry(self):
        h = Harness()
        result = h.submit(1, 2, 100)
        self.assertEqual(result.action, "accept")
        h.coord.step_worker()
        out = h.coord.check_send(result.waiter)
        self.assertEqual((out.ok, out.disposition, out.origin), (True, "EXECUTED", 2))

    def test_attempt_other_than_one_or_two_is_a_caller_error(self):
        h = Harness()
        with self.assertRaises(ValueError):
            h.coord.submit(h.sub(1, 3), 100, t_in=0)

    def test_conflict_leaves_entry_unchanged(self):
        for kw in ({"obs": 99}, {"jpeg_digest": b"\xee" * 32}, {"model": b"\x0a" * 32}):
            h = Harness()
            first = h.submit(1, 1, 100)
            entry = h.coord.ledger.get(h.key(1))
            snapshot = (entry.state, entry.expiry, entry.origin, list(entry.waiters), set(entry.attempts_seen))
            result = h.submit(1, 2, 120, **kw)
            self.assertEqual((result.action, result.reason), ("conflict", "IDENTITY_CONFLICT"), kw)
            self.assertEqual(snapshot, (entry.state, entry.expiry, entry.origin, entry.waiters,
                                        entry.attempts_seen))
            self.assertEqual(h.coord.pending, 1)
            h.coord.step_worker()
            out = h.coord.check_send(first.waiter)
            self.assertTrue(out.ok)
            self.assertEqual(h.dispatches(1), 1)

    def test_dedup_limit_keeps_tombstones(self):
        h = Harness(dedup_max_keys=2)
        h.submit(1, 1, 1000)
        h.submit(2, 1, 1000)
        h.coord.step_worker()
        h.coord.step_worker()
        result = h.submit(3, 1, 1000)
        self.assertEqual((result.action, result.reason), ("refuse", "DEDUP_LIMIT"))
        self.assertEqual(len(h.coord.ledger), 2)
        self.assertIsNone(h.coord.ledger.get(h.key(3)))
        self.assertEqual(h.coord.ledger.get(h.key(1)).state, "SUCCEEDED")
        self.assertEqual(h.event("admission", failure_reason="DEDUP_LIMIT")[0]["status"], "RESOURCE_EXHAUSTED")

    def test_worker_capacity_when_no_pending_slots(self):
        h = Harness(max_pending=0)
        self.assertEqual(h.submit(1, 1, 100).action, "accept")
        result = h.submit(2, 1, 100)
        self.assertEqual((result.action, result.reason), ("refuse", "WORKER_CAPACITY"))
        self.assertIsNone(h.coord.ledger.get(h.key(2)))
        h.coord.pop_for_dispatch()
        self.assertEqual(h.submit(2, 1, 100).reason, "WORKER_CAPACITY")

    def test_queue_limit_and_occupancy_bounds(self):
        h = Harness(max_pending=1)
        self.assertEqual(h.submit(1, 1, 1000).action, "accept")
        self.assertEqual(h.submit(2, 1, 1000).action, "accept")
        self.assertEqual(h.submit(3, 1, 1000).reason, "QUEUE_LIMIT")
        work = h.coord.pop_for_dispatch()
        self.assertEqual((h.coord.pending, h.coord.active), (1, 1))
        self.assertEqual(h.submit(3, 1, 1000).reason, "QUEUE_LIMIT")
        h.finish(work, 20)
        self.assertEqual(h.coord.active, 0)
        self.assertEqual(h.submit(3, 1, 1000).action, "accept")
        self.assertTrue(h.coord.active <= 1 and h.coord.pending + h.coord.active <= 2)
        self.assertEqual(h.guard.reserved, [h.key(1), h.key(2), h.key(3)])

    def test_guard_reserve_refusal(self):
        h = Harness()
        h.guard.reserve_refusal = "FIXED_ALLOWANCE"
        result = h.submit(1, 1, 100)
        self.assertEqual((result.action, result.reason), ("refuse", "FIXED_ALLOWANCE"))
        self.assertEqual((len(h.coord.ledger), h.coord.pending), (0, 0))

    def test_attach_expired_and_waiter_limit(self):
        h = Harness(waiter_limit=2)
        first = h.submit(1, 1, 100)
        h.at(10)
        second = h.submit(1, 2, 120)
        self.assertEqual((second.action, second.waiter.created), ("attach", False))
        self.assertEqual(h.submit(1, 2, 120).reason, "DEDUP_LIMIT")
        self.assertEqual(len(h.coord.ledger.get(h.key(1)).waiters), 2)
        h.coord.leave(first.waiter, "cancelled")
        self.assertEqual(h.submit(1, 2, 120).action, "attach")
        h.at(100)
        result = h.submit(1, 2, 120)
        self.assertEqual((result.action, result.reason), ("refuse", "REQUEST_EXPIRED"))
        self.assertEqual(h.coord.pending, 1)

    def test_attempt_reuse_is_a_matching_waiter_and_traced(self):
        h = Harness()
        h.submit(1, 1, 100)
        again = h.submit(1, 1, 100)
        self.assertEqual(again.action, "attach")
        flags = [f["attempt_reuse"] for f in h.event("admission")]
        self.assertEqual(flags, [False, True])
        self.assertEqual(h.coord.pending, 1)
        h.coord.step_worker()
        self.assertEqual(h.calls, [1])

    def test_replay_conditions(self):
        h = Harness()
        first = h.submit(1, 1, 100)
        h.coord.step_worker()
        h.coord.check_send(first.waiter)
        h.at(30)
        replay = h.submit(1, 2, 120)
        self.assertEqual((replay.action, replay.disposition, replay.origin, replay.result),
                         ("replay", "REPLAYED", 1, ("det", 1)))
        h.at(40)
        self.assertEqual(h.submit(1, 2, 40).reason, "REQUEST_EXPIRED")
        near = h.submit(1, 2, 41)
        self.assertEqual(near.action, "replay")
        self.assertEqual(h.dispatches(1), 1)
        # the send check is the in-lock read and carries the entry's original E, so a replay one tick
        # before E is judged by the same time the coordinator used
        self.assertEqual((replay.send_check_ns, replay.work_expiry_ns), (h.base + 30, h.base + 100))
        self.assertEqual((near.send_check_ns, near.work_expiry_ns), (h.base + 40, h.base + 100))

    def test_evicted_before_expiry_is_prior_work_closed(self):
        h = Harness(cache_max_entries=1)
        h.submit(1, 1, 100)
        h.submit(2, 1, 100)
        h.coord.step_worker()
        h.coord.step_worker()
        self.assertEqual(h.coord.ledger.get(h.key(1)).state, "SUCCEEDED_EVICTED")
        self.assertEqual(h.event("cache", action="evict")[0]["entries"], 1)
        result = h.submit(1, 2, 100)
        self.assertEqual((result.action, result.reason), ("refuse", "PRIOR_WORK_CLOSED"))
        self.assertEqual(h.submit(2, 2, 100).action, "replay")
        h.at(100)
        self.assertEqual(h.submit(1, 2, 120).reason, "REQUEST_EXPIRED")
        self.assertEqual((h.dispatches(1), h.dispatches(2)), (1, 1))

    def test_oversize_result_reaches_live_waiter_then_evicts(self):
        h = Harness(cache_max_bytes=40)
        waiter = h.submit(1, 1, 100).waiter
        h.coord.step_worker()
        out = h.coord.check_send(waiter)
        self.assertTrue(out.ok)
        self.assertEqual(h.coord.ledger.get(h.key(1)).state, "SUCCEEDED_EVICTED")
        self.assertEqual(len(h.coord.cache), 0)
        self.assertEqual(h.submit(1, 2, 100).reason, "PRIOR_WORK_CLOSED")

    def test_closed_entry_returns_stored_reason_without_redispatch(self):
        h = Harness()
        h.fail[1] = "WORK_EXECUTION_FAILED"
        waiter = h.submit(1, 1, 100).waiter
        h.coord.step_worker()
        out = h.coord.check_send(waiter)
        self.assertEqual((out.ok, out.outcome, out.reason), (False, "refused", "WORK_EXECUTION_FAILED"))
        retry = h.submit(1, 2, 120)
        self.assertEqual((retry.action, retry.reason), ("refuse", "WORK_EXECUTION_FAILED"))
        self.assertEqual(h.dispatches(1), 1)
        self.assertEqual(h.event("work_end")[0]["outcome"], "failed")

    def test_invalid_image_after_dispatch_and_detector_exception(self):
        h = Harness()
        h.fail[1] = "INVALID_IMAGE"
        first = h.submit(1, 1, 100).waiter
        h.coord.step_worker()
        self.assertEqual(h.coord.check_send(first).reason, "INVALID_IMAGE")

        def boom(work):
            raise RuntimeError("detector crashed")

        h.coord.detector = boom
        second = h.submit(2, 1, 100).waiter
        h.coord.step_worker()
        self.assertEqual(h.coord.check_send(second).reason, "WORK_EXECUTION_FAILED")
        self.assertEqual(h.coord.active, 0)

    def test_run_gate_in_coordinator_and_drain(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = Harness()
            h.coord.gate = RunGate(RUN, Path(tmp) / "closed.txt")
            queued = h.submit(1, 1, 1000)
            self.assertEqual(queued.action, "accept")
            h.coord.gate.close()
            self.assertEqual(h.submit(2, 1, 1000).reason, "RUN_NOT_ACTIVE")
            h.coord.step_worker()
            self.assertEqual(h.dispatches(1), 1)
            self.assertTrue(h.coord.check_send(queued.waiter).ok)
            other = h.coord.submit(Submission(b"\x02" * 16, rid(5), 1, 5, b"\x05" * 32, MODEL, b"j"), 1000, t_in=0)
            self.assertEqual(other.reason, "RUN_NOT_ACTIVE")


class BoundaryTests(unittest.TestCase):
    def test_dequeue_at_exactly_expiry_expires_and_one_before_dispatches(self):
        for now, dispatched in ((99, 1), (100, 0), (101, 0)):
            h = Harness()
            h.submit(1, 1, 100)
            h.at(now)
            work = h.coord.step_worker()
            self.assertEqual((h.dispatches(1), work is not None), (dispatched, bool(dispatched)), now)
            if not dispatched:
                self.assertEqual(h.coord.ledger.get(h.key(1)).close_reason, "REQUEST_EXPIRED")
                self.assertEqual(h.event("queue", action="expire")[0]["work_expiry_ns"], 100)

    def test_send_at_exactly_waiter_deadline_is_refused_and_one_before_is_sent(self):
        for now, ok in ((59, True), (60, False), (61, False)):
            h = Harness()
            h.submit(1, 1, 100)
            waiter = h.submit(1, 2, 60).waiter
            h.coord.step_worker()
            h.at(now)
            out = h.coord.check_send(waiter)
            self.assertEqual((out.ok, out.outcome), (ok, "sent_ok" if ok else "deadline"), now)

    def test_new_and_attach_refuse_when_t_is_at_or_after_w(self):
        h = Harness()
        h.at(50)
        result = h.submit(1, 1, 50)
        self.assertEqual((result.action, result.reason), ("refuse", "REQUEST_EXPIRED"))
        self.assertEqual(h.coord.pending, 0)
        self.assertEqual(len(h.coord.ledger), 0)
        self.assertEqual(h.submit(1, 1, 51).action, "accept")
        self.assertEqual(h.submit(1, 2, 50).reason, "REQUEST_EXPIRED")
        self.assertEqual(h.submit(1, 2, 49).reason, "REQUEST_EXPIRED")
        self.assertEqual(h.submit(1, 2, 51).action, "attach")
        self.assertEqual(len(h.coord.ledger.get(h.key(1)).waiters), 2)

    def test_admission_records_caller_entry_and_pipeline_fields(self):
        h = Harness()
        h.at(30)
        sub = h.sub(1, 1)
        w = h.base + 30 + min(40, 25)
        h.now += 3
        h.coord.submit(sub, w, t_in=h.base + 30, rpc_remaining_ns=25, remaining_validity_ns=40,
                       ingress_active=2, jpeg_bytes=4)
        event = h.event("admission")[0]
        self.assertEqual((event["entry_ns"], event["waiter_deadline_ns"]), (30, 55))
        self.assertEqual(event["work_expiry_ns"] - event["entry_ns"], min(event["rpc_remaining_ns"],
                                                                         event["remaining_validity_ns"]))
        self.assertEqual((event["ingress_active"], event["jpeg_bytes"]), (2, 4))

    def test_close_gate_drain_and_notify_hook(self):
        with tempfile.TemporaryDirectory() as tmp:
            notified = []
            h = Harness()
            h.coord.on_notify = notified.append
            h.coord.gate = RunGate(RUN, Path(tmp) / "closed.txt")
            waiter = h.submit(1, 1, 1000).waiter
            self.assertFalse(h.coord.drained)
            h.coord.close_gate()
            self.assertFalse(h.coord.gate.is_active(RUN))
            self.assertEqual(h.submit(2, 1, 1000).reason, "RUN_NOT_ACTIVE")
            h.coord.step_worker()
            self.assertEqual(notified, [waiter])
            self.assertTrue(h.coord.drained)

    def test_byte_cap_evicts_several_oldest_entries_at_once(self):
        h = Harness(cache_max_entries=10, cache_max_bytes=100, max_pending=4)
        for n in (1, 2, 3):
            h.submit(n, 1, 1000)
            work = h.coord.pop_for_dispatch()
            h.finish(work, 10 * n, size=30)
        self.assertEqual((len(h.coord.cache), h.coord.cache.bytes), (3, 90))
        h.submit(4, 1, 1000)
        work = h.coord.pop_for_dispatch()
        h.finish(work, 50, size=80)
        self.assertEqual([h.coord.ledger.get(h.key(n)).state for n in (1, 2, 3, 4)],
                         ["SUCCEEDED_EVICTED"] * 3 + ["SUCCEEDED"])
        self.assertEqual((len(h.coord.cache), h.coord.cache.bytes), (1, 80))
        self.assertEqual(len(h.event("cache", action="evict")), 3)


class RunGateTests(unittest.TestCase):
    def test_registry_refuses_a_closed_run_and_persists_new_ones(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "closed.txt"
            first = RunGate(RUN, path)
            self.assertTrue(first.is_active(RUN))
            self.assertFalse(first.is_active(b"\x02" * 16))
            self.assertEqual(path.read_text().split(), [RUN.hex()])
            with self.assertRaises(RunClosedError):
                RunGate(RUN, path)
            second = RunGate(b"\x02" * 16, path)
            self.assertEqual(path.read_text().split(), [RUN.hex(), (b"\x02" * 16).hex()])
            first.close()
            self.assertFalse(first.is_active(RUN))
            self.assertTrue(second.is_active(b"\x02" * 16))
            with self.assertRaises(RunClosedError):
                RunGate(RUN, path)


class WorkerStepTests(unittest.TestCase):
    def test_fifo_order_and_dispatch_event(self):
        h = Harness()
        h.submit(1, 1, 1000)
        h.at(3)
        h.submit(2, 1, 1000)
        h.at(7)
        h.coord.step_worker()
        h.coord.step_worker()
        self.assertEqual(h.calls, [1, 2])
        first = h.event("dispatch")[0]
        self.assertEqual((first["queue_wait_ns"], first["active"], first["guard"]), (7, 1, "test"))

    def test_queued_expiry_zero_dispatch_and_reservation_released(self):
        h = Harness()
        h.submit(1, 1, 1000)
        gone = h.submit(2, 1, 50)
        h.coord.leave(gone.waiter, "cancelled")
        h.service[1] = 60
        h.coord.step_worker()
        self.assertIsNone(h.coord.step_worker())
        self.assertEqual(h.calls, [1])
        self.assertEqual(h.coord.ledger.get(h.key(2)).close_reason, "REQUEST_EXPIRED")
        self.assertIn(h.key(2), h.guard.released)
        self.assertEqual(h.event("queue", action="expire")[0]["reason"], "REQUEST_EXPIRED")
        self.assertEqual(h.submit(2, 2, 200).reason, "REQUEST_EXPIRED")

    def test_attached_retry_expires_while_queued(self):
        h = Harness()
        h.submit(1, 1, 1000)
        first = h.submit(2, 1, 100)
        h.at(10)
        h.coord.leave(first.waiter, "cancelled")
        h.at(20)
        retry = h.submit(2, 2, 120)
        self.assertEqual(retry.action, "attach")
        h.at(105)
        h.service[1] = 20
        h.coord.step_worker()
        self.assertIsNone(h.coord.step_worker())
        out = h.coord.check_send(retry.waiter)
        self.assertEqual((out.ok, out.reason, out.outcome), (False, "REQUEST_EXPIRED", "expired"))
        self.assertEqual((h.calls, h.dispatches(2)), ([1], 0))

    def test_guard_recheck_refusal_releases_reservation(self):
        h = Harness()
        waiter = h.submit(1, 1, 100).waiter
        h.guard.recheck_refusal = "FOREGROUND_RISK"
        self.assertIsNone(h.coord.step_worker())
        self.assertEqual(h.calls, [])
        self.assertEqual(h.guard.released, [h.key(1)])
        self.assertEqual(h.event("queue", action="guard_refuse")[0]["reason"], "FOREGROUND_RISK")
        out = h.coord.check_send(waiter)
        self.assertEqual((out.ok, out.outcome, out.reason), (False, "refused", "FOREGROUND_RISK"))
        self.assertEqual(h.submit(1, 2, 120).reason, "FOREGROUND_RISK")
        self.assertEqual((h.coord.active, h.dispatches(1)), (0, 0))

    def test_complete_requires_a_running_entry_and_sane_times(self):
        h = Harness()
        h.submit(1, 1, 100)
        with self.assertRaises(ValueError):
            h.coord.complete(h.key(1), 5)
        h.at(10)
        work = h.coord.pop_for_dispatch()
        with self.assertRaises(ValueError):
            h.coord.complete(work.key, h.base + 9)

    def test_cache_retention_ends_at_expiry(self):
        h = Harness()
        waiter = h.submit(1, 1, 100).waiter
        h.coord.step_worker()
        h.coord.check_send(waiter)
        self.assertEqual(len(h.coord.cache), 1)
        h.at(99)
        h.submit(2, 1, 1000)
        self.assertEqual(len(h.coord.cache), 1)
        h.at(100)
        h.submit(3, 1, 1000)
        self.assertEqual(len(h.coord.cache), 0)
        self.assertEqual(h.event("cache", action="expire")[0]["request_id"], rid(1).hex())


class WaiterTests(unittest.TestCase):
    def test_check_send_not_ready_deadline_and_cancel(self):
        h = Harness()
        waiter = h.submit(1, 1, 100).waiter
        self.assertIsNone(h.coord.check_send(waiter))
        h.coord.step_worker()
        h.at(100)
        h.submit(2, 1, 1000)
        out = h.coord.check_send(waiter)
        self.assertEqual((out.ok, out.outcome), (False, "expired"))
        with self.assertRaises(ValueError):
            h.coord.check_send(waiter)
        late = Harness()
        a = late.submit(1, 1, 50).waiter
        late.coord.step_worker()
        late.at(60)
        self.assertEqual(late.coord.check_send(a).outcome, "expired")
        c = Harness()
        wait = c.submit(1, 1, 100).waiter
        c.coord.step_worker()
        out = c.coord.check_send(wait, context_active=False)
        self.assertEqual((out.ok, out.outcome, out.reason), (False, "cancelled", "CALL_CANCELLED"))

    def test_waiter_deadline_before_work_expiry_is_a_deadline_outcome(self):
        h = Harness()
        first = h.submit(1, 1, 100).waiter
        second = h.submit(1, 2, 30).waiter
        h.coord.step_worker()
        h.at(40)
        self.assertEqual(h.coord.check_send(second).outcome, "deadline")
        self.assertEqual(h.coord.check_send(first).disposition, "EXECUTED")

    def test_leave_removes_only_that_waiter_and_work_continues(self):
        h = Harness()
        first = h.submit(1, 1, 100).waiter
        second = h.submit(1, 2, 120).waiter
        self.assertEqual(h.coord.leave(first, "deadline").reason, "REQUEST_EXPIRED")
        self.assertEqual(h.coord.leave(second, "cancelled").reason, "CALL_CANCELLED")
        with self.assertRaises(ValueError):
            h.coord.leave(second, "cancelled")
        with self.assertRaises(ValueError):
            h.coord.leave(first, "other")
        h.coord.step_worker()
        self.assertEqual(h.coord.ledger.get(h.key(1)).state, "SUCCEEDED")
        self.assertEqual(h.dispatches(1), 1)


def e4_case_1(h):
    """Cancel attempt 1 while work runs, attach attempt 2 before E, finish and send before E."""
    first = h.submit(1, 1, 100)
    h.at(5)
    work = h.coord.pop_for_dispatch()
    h.at(10)
    h.coord.leave(first.waiter, "cancelled")
    h.at(20)
    retry = h.submit(1, 2, 120)
    h.finish(work, 50)
    out = h.coord.check_send(retry.waiter)
    return (retry.action, out.ok, out.disposition, out.origin, h.dispatches(1))


def e4_case_2(h, done, publish_at):
    first = h.submit(1, 1, 100)
    h.at(5)
    work = h.coord.pop_for_dispatch()
    h.at(10)
    h.coord.leave(first.waiter, "cancelled")
    h.at(20)
    retry = h.submit(1, 2, 120)
    h.finish(work, done, publish_at)
    out = h.coord.check_send(retry.waiter)
    end = h.event("work_end")[0]
    return (out.ok, out.outcome, out.reason, h.dispatches(1), len(h.coord.cache),
            end["cache_published"], end["outcome"], end["service_ns"], h.guard.charges[0][1:] == (
                h.base + 5, h.base + done), h.coord.ledger.get(h.key(1)).state)


def e4_case_2c(h):
    first = h.submit(1, 1, 100)
    h.at(5)
    work = h.coord.pop_for_dispatch()
    h.at(10)
    h.coord.leave(first.waiter, "cancelled")
    h.at(20)
    retry = h.submit(1, 2, 120)
    h.finish(work, 90)
    h.at(100)
    out = h.coord.check_send(retry.waiter)
    again = h.submit(1, 2, 120)
    return (out.ok, out.outcome, out.reason, again.action, again.reason, h.dispatches(1),
            h.coord.ledger.get(h.key(1)).state, len(h.coord.cache))


def e4_case_3(h, retry_at):
    first = h.submit(1, 1, 100)
    h.at(5)
    work = h.coord.pop_for_dispatch()
    h.at(10)
    h.coord.leave(first.waiter, "cancelled")
    h.finish(work, 50)
    h.at(retry_at)
    retry = h.submit(1, 2, 120)
    entry = h.coord.ledger.get(h.key(1))
    return (retry.action, retry.reason, retry.disposition, retry.origin, h.dispatches(1), len(h.coord.ledger),
            entry.state, h.coord.pending)


E4_CASES = {
    "1": (lambda h: e4_case_1(h), ("attach", True, "ATTACHED", 1, 1)),
    "2a": (lambda h: e4_case_2(h, 110, None),
           (False, "expired", "REQUEST_EXPIRED", 1, 0, False, "expired", 105, True, "CLOSED")),
    "2b-complete-at-100": (lambda h: e4_case_2(h, 100, None),
                           (False, "expired", "REQUEST_EXPIRED", 1, 0, False, "expired", 95, True, "CLOSED")),
    "2b-publish-at-100": (lambda h: e4_case_2(h, 99, 100),
                          (False, "expired", "REQUEST_EXPIRED", 1, 0, False, "expired", 94, True, "CLOSED")),
    "2b-publish-at-99": (lambda h: e4_case_2(h, 98, 99),
                         (True, "sent_ok", None, 1, 1, True, "succeeded", 93, True, "SUCCEEDED")),
    "2c": (lambda h: e4_case_2c(h),
           (False, "expired", "REQUEST_EXPIRED", "refuse", "REQUEST_EXPIRED", 1, "SUCCEEDED_EVICTED", 0)),
    "3a": (lambda h: e4_case_3(h, 60), ("replay", None, "REPLAYED", 1, 1, 1, "SUCCEEDED", 0)),
    "3b-100": (lambda h: e4_case_3(h, 100),
               ("refuse", "REQUEST_EXPIRED", None, None, 1, 1, "SUCCEEDED_EVICTED", 0)),
    "3b-101": (lambda h: e4_case_3(h, 101),
               ("refuse", "REQUEST_EXPIRED", None, None, 1, 1, "SUCCEEDED_EVICTED", 0)),
}


class ExpiryBoundaryTests(unittest.TestCase):
    def run_case(self, name, base):
        scenario, expected = E4_CASES[name]
        result = scenario(Harness(base))
        self.assertEqual(result, expected, name)
        return result

    def test_e4_cases_at_base_zero(self):
        for name in E4_CASES:
            self.run_case(name, 0)

    def test_helper_clock_at_two_to_the_sixty_two_gives_identical_outcomes(self):
        self.assertLess(BIG + 200, 2 ** 63 - 1)
        for name in E4_CASES:
            self.assertEqual(self.run_case(name, BIG), self.run_case(name, 0), name)

    def test_service_charged_after_cancellation_with_zero_waiters(self):
        h = Harness()
        first = h.submit(1, 1, 100)
        h.at(5)
        work = h.coord.pop_for_dispatch()
        h.coord.leave(first.waiter, "cancelled")
        h.finish(work, 40)
        self.assertEqual(h.guard.charges, [(h.key(1), 5, 40)])
        self.assertEqual(h.event("work_end")[0]["service_ns"], 35)
        self.assertEqual(h.coord.ledger.get(h.key(1)).state, "SUCCEEDED")

    def test_event_fields_for_publication_check(self):
        h = Harness()
        h.submit(1, 1, 100)
        h.at(5)
        work = h.coord.pop_for_dispatch()
        h.finish(work, 30, 31)
        end = h.event("work_end")[0]
        self.assertEqual((end["publish_check_ns"], end["physical_done_ns"], end["dispatch_ns"],
                          end["work_expiry_ns"]), (31, 30, 5, 100))


class StaticContractTests(unittest.TestCase):
    def test_module_has_no_wall_time_or_unavailable(self):
        source = Path(helper_admission.__file__).read_text(encoding="utf-8")
        for banned in ("import time", "from time", "datetime", "UNAVAILABLE", "monotonic_ns", "time.time"):
            self.assertNotIn(banned, source)
        self.assertEqual(source.count("self.detector("), 1)



class TimedGuard(AdmissionGuard):
    """A Week 3 style guard: it receives the coordinator's in-lock time and the dispatch time."""

    name = "timed"
    timed = True

    def __init__(self):
        self.calls, self.refuse_recheck = [], None

    def reserve(self, key, t):
        self.calls.append(("reserve", key, t))

    def recheck(self, key, t):
        self.calls.append(("recheck", key, t))
        return self.refuse_recheck

    def on_dispatch(self, key, dispatch_ns):
        self.calls.append(("dispatch", key, dispatch_ns))

    def charge(self, key, dispatch_ns, physical_done_ns):
        self.calls.append(("charge", key, dispatch_ns, physical_done_ns))

    def release(self, key):
        self.calls.append(("release", key))

    def detail(self):
        return {"estimate_ns": 7}


class TimedGuardTests(unittest.TestCase):
    def test_guard_receives_in_lock_time_and_dispatch_time(self):
        h = Harness(base=1000)
        h.coord.guard = guard = TimedGuard()
        h.at(5)
        h.submit(1, 1, 100, t_in=0)                                   # the entry read is older than the in-lock read
        self.assertEqual(guard.calls, [("reserve", h.key(1), h.base + 5)])
        h.at(8)
        work = h.coord.step_worker()
        self.assertEqual(guard.calls[1:3], [("recheck", h.key(1), h.base + 8), ("dispatch", h.key(1), h.base + 8)])
        self.assertEqual(guard.calls[3], ("charge", h.key(1), h.base + 8, h.base + 18))     # detector took 10
        self.assertEqual(work.dispatch_ns, h.base + 8)
        events = [(f["action"], f["decision_ns"], f.get("reason")) for f in h.event("guard")]
        self.assertEqual(events, [("reserve", h.base + 5, None), ("recheck", h.base + 8, None),
                                  ("dispatch", h.base + 8, None), ("charge", h.base + 18, None)])
        self.assertTrue(all(f["guard"] == "timed" and f["estimate_ns"] == 7 and f["request_id"] == rid(1).hex()
                            for f in h.event("guard")))
        self.assertEqual(h.event("dispatch")[0]["guard"], "timed")

    def test_guard_refusal_at_dispatch_closes_without_dispatch_and_releases(self):
        h = Harness()
        h.coord.guard = guard = TimedGuard()
        waiter = h.submit(1, 1, 100).waiter
        guard.refuse_recheck = "FOREGROUND_RISK"
        self.assertIsNone(h.coord.step_worker())
        self.assertEqual((h.calls, h.dispatches(1), h.event("dispatch"), h.coord.active), ([], 0, [], 0))
        self.assertEqual([c[0] for c in guard.calls], ["reserve", "recheck", "release"])      # never dispatched
        self.assertEqual(h.event("queue", action="guard_refuse")[0]["reason"], "FOREGROUND_RISK")
        self.assertEqual([(f["action"], f.get("reason")) for f in h.event("guard")],
                         [("reserve", None), ("recheck_refuse", "FOREGROUND_RISK"), ("release", None)])
        out = h.coord.check_send(waiter)
        self.assertEqual((out.ok, out.outcome, out.reason), (False, "refused", "FOREGROUND_RISK"))

    def test_guard_refusal_at_admission_traces_a_refuse_event_and_expiry_releases(self):
        h = Harness()
        h.coord.guard = guard = TimedGuard()
        guard.reserve = lambda key, t: "FIXED_ALLOWANCE"
        self.assertEqual(h.submit(1, 1, 100).reason, "FIXED_ALLOWANCE")
        self.assertEqual([(f["action"], f["reason"]) for f in h.event("guard")], [("refuse", "FIXED_ALLOWANCE")])
        self.assertEqual((h.coord.pending, len(h.coord.ledger), h.event("dispatch")), (0, 0, []))
        h2 = Harness()
        h2.coord.guard = guard2 = TimedGuard()
        h2.submit(1, 1, 20)
        h2.at(50)                                                     # the head expired before dispatch
        self.assertIsNone(h2.coord.step_worker())
        self.assertEqual([c[0] for c in guard2.calls], ["reserve", "release"])
        self.assertEqual([f["action"] for f in h2.event("guard")], ["reserve", "release"])


if __name__ == "__main__":
    unittest.main()
