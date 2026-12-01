"""Week 2 acceptance scenario catalog (data only; the drivers live in `acceptance.py`).

Every timing and limit below is a TEST-ONLY value for the workstation loopback run. Nothing here is an approved
setting: the board driver takes its profile from the deployment file and applies a `scale` factor instead.
Boundary margins here are 100 ms or more (test-only `BOUNDARY_MARGIN_MS`); exact boundaries are layer W.

Scenario fields: `id`, `covers` (failure-injection matrix rows), `spec` (specification rows), `board` (board
scenario ID, with its approved repeat count in `BOARD_REPEATS`), `kind` (`requester`, `probe` or `restart`),
`mode`, `offsets_ms`, `requester` and `helper` config overrides, `service_ms` (target helper service time: the fake detector's sleep, or on boards the measured service topped
up with `after_inference_delay`),
`late_send` (F21: margin, from which the driver derives `before_send_delay`), `helper_faults` (with `at`: {"offer": i} or {"probe": name}), `pi_faults`, `proxy` script, `steps` (probe),
`expect` (see `trace_check`).
"""

# Base profile (test-only, status test-provisional). Placeholders stay null in the committed template.
BASE_CONFIG = {
    "status": "test-provisional",
    "requester": {"deadline_ms": 1500, "freshness_ms": 1500, "inflight_cap": 4, "local_workers": 1,
                  "local_intra_op_threads": 1, "local_max_pending": 2, "local_service_estimate_ms": 50,
                  "validation_estimate_ms": 5, "handoff_estimate_ms": 100, "remote_attempt_estimate_ms": 60,
                  "connect_timeout_ms": 100, "reconnect_backoff_ms": 10},
    "helper": {"workers": 1, "provider": ["CPUExecutionProvider"], "intra_op_threads": 1, "max_pending": 4,
               "ingress_limit": 8, "ingress_headroom": 2, "waiter_limit": 2, "dedup_max_keys": 64,
               "cache_max_entries": 8, "cache_max_bytes": 100000, "max_detections": 100, "max_rpc_remaining_ms": 60000},
    "shared": {"max_jpeg_bytes": 100000, "max_pixels": 10000},
}

# Approved repeats are proposals pending Q3: x3 only for B07, B10 and B11.
BOARD_REPEATS = {f"B{n:02d}": (3 if n in (7, 10, 11) else 1) for n in range(1, 18)}
# The CORE board set (the default board run, about 90 minutes): the most evidence per helper start. B01 matched smoke
# (F0a/F0b feed the 1e-3 comparison, F0c the fallback mode), retry after UNAVAILABLE (refused connect F10a, tight
# profile F10b, reset after admission F11), duplicate attach (F13) and replay (F14), expiry at entry (F5) and the
# queue overflow refusal (F7a), the late-result F21 case, and the run gate with a closed-run restart (F18). F12a
# (timeout on a slow helper, then the local fallback) is core because `handoff_estimate_ms` is provisional and only
# F12a validates it end to end.
# The reconnect and handoff probes run in preflight. Everything else is the optional full set (`--full`).
CORE_IDS = ("F0a", "F0b", "F0c", "F5", "F7a", "F10a", "F10b", "F11", "F12a", "F13", "F14", "F18", "F21")
# Layer W rows with no workstation loopback run: their evidence is the named unit tests.
W_ONLY = {
    "F17": "tests/test_requester_core.py::test_candidate_after_a_commit_is_trace_only",
    "F20": "tests/test_requester_core.py::test_invalid_responses_never_retry",
}


def step(label, request, attempt, at, timeout, obs=1, **extra):
    return {"label": label, "request": request, "attempt": attempt, "at_ms": at, "timeout_ms": timeout,
            "observation": obs, **extra}


def rpc_end(count=None, **match):
    return {"node": "pi", "match": {"event_type": "rpc_end", **match}, "count": count}


def helper(count=None, event_type="admission", **match):
    return {"node": "jetson", "match": {"event_type": event_type, **match}, "count": count}


def count_of(event_type, count, **match):
    return {"node": "jetson", "match": {"event_type": event_type, **match}, "count": count}


def requester(sid, covers, spec, board, mode, offsets, expect, **kw):
    expect = {"offers": len(offsets), **expect}
    return {"id": sid, "covers": covers, "spec": spec, "board": board, "kind": "requester", "mode": mode,
            "offsets_ms": offsets, "expect": expect, **kw}


def probe(sid, covers, spec, board, steps, expect, **kw):
    return {"id": sid, "covers": covers, "spec": spec, "board": board, "kind": "probe", "steps": steps,
            "expect": expect, **kw}


def stretch(hook, delay_ms, **at):
    return {"hook": hook, "delay_ms": delay_ms, "at": at}


ALWAYS_REFUSE = {"default": {"mode": "refuse_window", "ms": 100000}}
# Refusal scenarios must see a refused connect while the requester is running, not a channel that waits to become
# ready: the requester's startup connect waits `connect_timeout_ms`, so a board profile value (5000) longer than the
# refusal window hides the refusal and attempt 1 succeeds. These scenarios override it to a short value.
FAST_CONNECT = {"connect_timeout_ms": 100}
TIGHT = {"deadline_ms": 700, "freshness_ms": 700, "remote_attempt_estimate_ms": 650, **FAST_CONNECT}
INFEASIBLE = {"deadline_ms": 300, "freshness_ms": 300, "local_service_estimate_ms": 400,
              "remote_attempt_estimate_ms": 400, **FAST_CONNECT}

SCENARIOS = [
    requester("F0a", ["success local"], ["S6"], "B01", "local", [0, 60, 120], {"terminal_reasons": {"SUCCESS": 3}}),
    requester("F0b", ["success remote"], ["S6"], "B01", "remote", [0, 60, 120], {"terminal_reasons": {"SUCCESS": 3}}),
    requester("F0c", ["success remote-fallback"], ["S6"], "B01", "remote-fallback", [0, 60, 120],
              {"terminal_reasons": {"SUCCESS": 3}}),
    probe("F1", ["F1"], ["S5"], "B04",
          [step("r1", "r1", 1, 0, 2500, 1), step("r2", "r2", 1, 100, 2500, 2, validity_ms=300)],
          {"require": [count_of("queue", 1, action="expire"), count_of("dispatch", 1),
                       rpc_end(1, failure_reason="REQUEST_EXPIRED")]},
          helper_faults=[stretch("after_inference_delay", 700, probe="r1")]),
    probe("F2", ["F2"], ["S8"], "B10",
          [step("a1", "r1", 1, 0, 1000, cancel_after_ms=100), step("a2", "r1", 2, 150, 1600)],
          {"require": [count_of("dispatch", 1), count_of("waiter_end", 0, outcome="sent_ok"),
                       count_of("work_end", 1, cache_published=False),
                       rpc_end(1, attempt_number=2, failure_reason="REQUEST_EXPIRED"),
                       rpc_end(1, attempt_number=1, status="CANCELLED")]},
          helper_faults=[stretch("after_inference_delay", 1300, probe="r1")]),
    probe("F3", ["F3"], ["S8"], "B10",
          [step("a1", "r1", 1, 0, 1000, cancel_after_ms=100), step("a2", "r1", 2, 150, 1600)],
          {"require": [count_of("dispatch", 1), count_of("waiter_end", 0, outcome="sent_ok"),
                       count_of("work_end", 1, cache_published=False),
                       rpc_end(1, attempt_number=2, failure_reason="REQUEST_EXPIRED")]},
          helper_faults=[stretch("before_publish_delay", 1100, probe="r1")]),
    probe("F4", ["F4"], ["S8"], "B10",
          [step("a1", "r1", 1, 0, 600), step("a2", "r1", 2, 900, 1000)],
          {"require": [count_of("dispatch", 1), count_of("waiter_end", 0, outcome="sent_ok"),
                       rpc_end(1, attempt_number=2, failure_reason="REQUEST_EXPIRED")]},
          service_ms=100, helper_faults=[stretch("before_send_delay", 700, probe="r1")]),
    probe("F5", ["F5"], ["S5"], "B13",
          [step("a", "r1", 1, 0, 2000, 1, validity_ms=300), step("b", "r2", 1, 0, 400, 2, validity_ms=2000)],
          {"require": [helper(2, action="accept"), rpc_end(2, status="OK")]}),
    requester("F6a", ["F6 freshness"], ["S6"], "B12", "remote", [0, 600],
              {"terminal_reasons": {"SUCCESS": 1, "LATE_FRESHNESS": 1}},
              requester={"deadline_ms": 1500, "freshness_ms": 600}, service_ms=50,
              pi_faults=[{"hook": "before_commit_delay", "delay_ms": 700, "schedule_index": 0}]),
    requester("F6b", ["F6 deadline"], ["S6"], "B12", "remote", [0, 600],
              {"terminal_reasons": {"SUCCESS": 1, "LATE_DEADLINE": 1}},
              requester={"deadline_ms": 600, "freshness_ms": 600}, service_ms=50,
              pi_faults=[{"hook": "before_commit_delay", "delay_ms": 700, "schedule_index": 0}]),
    probe("F7a", ["F7 queue"], ["S3", "S5"], "B04",
          [step(f"p{n}", f"r{n}", 1, 80 * (n - 1), 2500, n % 3 + 1) for n in range(1, 5)],
          {"require": [helper(2, action="refuse", failure_reason="QUEUE_LIMIT"), count_of("dispatch", 2)]},
          helper={"max_pending": 1}, service_ms=600),
    probe("F7b", ["F7 ingress"], ["S3", "S5"], "B04",
          [step("p1", "r1", 1, 0, 2500, 1), step("p2", "r1", 2, 60, 2500, 1), step("p3", "r2", 1, 120, 2500, 2),
           step("p4", "r3", 1, 180, 2500, 3)],
          {"require": [helper(1, action="refuse", failure_reason="INGRESS_LIMIT"), count_of("dispatch", 2)]},
          helper={"ingress_limit": 3, "ingress_headroom": 1, "max_pending": 2}, service_ms=600),
    probe("F7c", ["F7 worker capacity"], ["S3", "S5"], "B04",
          [step("p1", "r1", 1, 0, 2500, 1), step("p2", "r2", 1, 100, 2500, 2)],
          {"require": [helper(1, action="refuse", failure_reason="WORKER_CAPACITY"), count_of("dispatch", 1)]},
          helper={"max_pending": 0}, service_ms=600),
    requester("F8a", ["F8 overflow"], ["S5"], "B05", "local", [0, 10, 20, 30, 40],
              {"terminal_reasons": {"SUCCESS": 2, "REQUESTER_OVERFLOW": 3}},
              requester={"inflight_cap": 2, "local_max_pending": 1},
              pi_faults=[{"hook": "extend_local_service", "delay_ms": 300, "schedule_index": n} for n in (0, 1)]),
    requester("F8b", ["F8 local queue"], ["S5"], "B05", "local", [0, 10, 20, 30, 40],
              {"terminal_reasons": {"SUCCESS": 2, "LOCAL_QUEUE_LIMIT": 3}},
              requester={"inflight_cap": 4, "local_max_pending": 1},
              pi_faults=[{"hook": "extend_local_service", "delay_ms": 300, "schedule_index": n} for n in (0, 1)]),
    probe("F9a", ["F9 keys and cache"], ["S5"], "B15",
          [step("a", "r1", 1, 0, 3000, 1), step("b", "r2", 1, 300, 3000, 2), step("c", "r1", 2, 700, 3000, 1),
           step("d", "r3", 1, 800, 3000, 3)],
          {"require": [count_of("cache", 1, action="evict"), helper(1, failure_reason="PRIOR_WORK_CLOSED"),
                       helper(1, failure_reason="DEDUP_LIMIT"), count_of("dispatch", 2)]},
          helper={"dedup_max_keys": 2, "cache_max_entries": 1}, service_ms=50),
    probe("F9b", ["F9 waiter limit"], ["S5"], "B15",
          [step("a1", "r1", 1, 0, 2500), step("a2", "r1", 2, 80, 2500), step("a3", "r1", 2, 160, 2500)],
          {"require": [helper(1, failure_reason="DEDUP_LIMIT", attempt_reuse=True), count_of("dispatch", 1)]},
          service_ms=700),
    requester("F10a", ["F10 retry after refused connect"], ["S7"], "B06", "remote-fallback", [0],
              {"terminal_reasons": {"SUCCESS": 1},
               "require": [rpc_end(1, attempt_number=1, status="UNAVAILABLE", status_source="library"),
                           rpc_end(1, attempt_number=2, status="OK", disposition="EXECUTED", origin_attempt_number=2),
                           {"node": "pi", "match": {"event_type": "rpc_start", "attempt_number": 3}, "count": 0}]},
              requester=FAST_CONNECT, proxy={"default": {"mode": "refuse_window", "ms": 700}}),
    requester("F10b", ["F10 tight profile, feasible fallback"], ["S7"], "B06", "remote-fallback", [0],
              {"terminal_reasons": {"SUCCESS": 1},
               "require": [{"node": "pi", "match": {"event_type": "placement", "phase": "retry", "decision": "skip",
                                                    "reason": "RETRY_NOT_FIT"}, "count": 1},
                           {"node": "pi", "match": {"event_type": "rpc_start", "attempt_number": 2}, "count": 0},
                           {"node": "pi", "match": {"event_type": "app_terminal", "winner_route": "local",
                                                    "fallback_used": True}, "count": 1}]},
              requester=TIGHT, proxy=ALWAYS_REFUSE),
    requester("F10c", ["F10 exhausted budget"], ["S7"], "B06", "remote-fallback", [0],
              {"terminal_reasons": {"FALLBACK_INFEASIBLE": 1},
               "require": [{"node": "pi", "match": {"event_type": "rpc_start", "attempt_number": 2}, "count": 0}]},
              requester=INFEASIBLE, proxy=ALWAYS_REFUSE),
    requester("F11", ["F11 reset after admission"], ["S7", "S8"], "B07", "remote-fallback", [0],
              {"terminal_reasons": {"SUCCESS": 1},
               "require": [rpc_end(1, attempt_number=1, status="UNAVAILABLE", status_source="library"),
                           rpc_end(1, attempt_number=2, status="OK", disposition="ATTACHED", origin_attempt_number=1),
                           count_of("dispatch", 1)]},
              service_ms=400, proxy={"connections": [{"mode": "reset_after", "ms": 30}]}),
    requester("F12a", ["F12 timeout (slow helper)"], ["S7"], "B08", "remote-fallback", [0],
              {"terminal_reasons": {"SUCCESS": 1},
               "require": [rpc_end(1, attempt_number=1, status="DEADLINE_EXCEEDED", status_source="library"),
                           {"node": "pi", "match": {"event_type": "rpc_start", "attempt_number": 2}, "count": 0}]},
              helper_faults=[stretch("after_inference_delay", 2500, offer=0)]),
    requester("F12b", ["F12 execution failure"], ["S7"], "B08", "remote-fallback", [0],
              {"terminal_reasons": {"SUCCESS": 1},
               "require": [rpc_end(1, attempt_number=1, status="INTERNAL", failure_reason="WORK_EXECUTION_FAILED"),
                           {"node": "pi", "match": {"event_type": "rpc_start", "attempt_number": 2}, "count": 0}]},
              helper_faults=[{"hook": "fail_execution", "at": {"offer": 0}}]),
    probe("F13", ["F13"], ["S8"], "B09",
          [step("a1", "r1", 1, 0, 2000, cancel_after_ms=80), step("a2", "r1", 2, 120, 2000)],
          {"require": [helper(1, action="attach"), count_of("dispatch", 1),
                       rpc_end(1, attempt_number=2, status="OK", disposition="ATTACHED", origin_attempt_number=1)]},
          service_ms=400),
    probe("F14", ["F14"], ["S8"], "B11",
          [step("a1", "r1", 1, 0, 2000, 1, cancel_after_ms=20), step("a2", "r1", 2, 400, 2000, 1),
           step("b1", "r2", 1, 0, 2000, 2, validity_ms=500, cancel_after_ms=20), step("b2", "r2", 2, 800, 2000, 2)],
          {"require": [rpc_end(1, attempt_number=2, status="OK", disposition="REPLAYED", origin_attempt_number=1),
                       rpc_end(1, attempt_number=2, failure_reason="REQUEST_EXPIRED"),
                       helper(1, action="replay"), count_of("dispatch", 2)]},
          service_ms=150),
    probe("F15", ["F15"], ["S8"], "B03",
          [step("a1", "r1", 1, 0, 2000), step("c1", "r1", 2, 100, 2000, mutate="observation_id"),
           step("c2", "r1", 2, 150, 2000, mutate="payload")],
          {"require": [helper(2, action="conflict", failure_reason="IDENTITY_CONFLICT"),
                       rpc_end(1, attempt_number=1, status="OK"), count_of("dispatch", 1)]},
          service_ms=300),
    probe("F16", ["F16"], ["S7", "S8"], "B08",
          [step("a1", "r1", 1, 0, 2000), step("a2", "r1", 2, 400, 2000)],
          {"require": [rpc_end(2, failure_reason="WORK_EXECUTION_FAILED"), count_of("dispatch", 1)]},
          helper_faults=[{"hook": "fail_execution", "at": {"probe": "r1"}}]),
    {"id": "F18", "covers": ["F18 restart"], "spec": ["S5"], "board": "B14", "kind": "restart", "expect": {}},
    probe("F19", ["F19"], ["S3"], "B02",
          [step("zero", "z", 1, 0, 1000, mutate="zero_request_id"),
           step("noobs", "n", 1, 20, 1000, mutate="missing_observation"),
           step("noval", "v", 1, 40, 1000, mutate="missing_validity"),
           step("att3", "a3", 3, 60, 1000), step("att0", "a0", 0, 80, 1000),
           step("nojpeg", "j", 1, 100, 1000, mutate="nonjpeg"), step("pixels", "p", 1, 120, 1000, 4),
           step("digest", "d", 1, 140, 1000, mutate="bad_digest"),
           step("manifest", "m", 1, 160, 1000, mutate="manifest"),
           step("run", "w", 1, 180, 1000, mutate="wrong_run"),
           step("big", "o", 1, 200, 1000, mutate="oversized"),
           step("biglib", "l", 1, 220, 1000, mutate="oversized_library")],
          {"require": [count_of("dispatch", 0), helper(5, failure_reason="MALFORMED_REQUEST"),
                       helper(3, failure_reason="INVALID_IMAGE"), helper(1, failure_reason="DIGEST_MISMATCH"),
                       helper(1, failure_reason="MODEL_NOT_ALLOWED"), helper(1, failure_reason="RUN_NOT_ACTIVE"),
                       rpc_end(1, status="RESOURCE_EXHAUSTED", status_source="library")]}),
    requester("F21", ["F21"], ["S8"], "B16", "remote", [0],
              {"terminal_reasons": {"REMOTE_FAILED": 1}, "unobserved_send": 1,
               "require": [rpc_end(1, status="DEADLINE_EXCEEDED", status_source="library"),
                           count_of("waiter_end", 1, outcome="sent_ok")]},
              requester={"deadline_ms": 600, "freshness_ms": 600}, service_ms=100,
              proxy={"default": {"mode": "delay", "ms": 300}},
              # `before_send_delay` is derived by the driver (`derive_late_send`): the send lands d/2 after the Pi
              # deadline, at least `margin_ms` from both the deadline and the helper waiter deadline w = d + D.
              late_send={"margin_ms": 100},
              helper_faults=[stretch("before_send_delay", 350, offer=0)]),
    probe("F22", ["F22"], ["S8"], "B17",
          [step("r1", "r1", 1, 0, 2500, 1), step("a1", "r2", 1, 100, 2500, 2, validity_ms=500, cancel_after_ms=80),
           step("a2", "r2", 2, 250, 2500, 2)],
          {"require": [count_of("queue", 1, action="expire"), count_of("dispatch", 1),
                       rpc_end(1, attempt_number=2, failure_reason="REQUEST_EXPIRED")]},
          helper_faults=[stretch("after_inference_delay", 700, probe="r1")]),
]

CATALOG = {scenario["id"]: scenario for scenario in SCENARIOS}
assert len(CATALOG) == len(SCENARIOS), "duplicate scenario IDs"
