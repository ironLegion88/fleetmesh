"""Week 3 workstation scenario catalog (data only; the driver is `policy_runs.py`).

Every value here is a TEST-ONLY fixture for the workstation loopback run with the fake-service model, following
the precedent of the Week 2 `BASE_CONFIG`. None of it is a setting, none is approved, and nothing is a result:
the fake device serializes foreground and borrowed work on purpose, the detections are fake, and a point on a
curve from this layer shows only that the harness was exercised.

An arm is a dict: `id`, `policy` (None for a helper-only control), `guard` (helper guard), `requester`
(`offsets_ms`, `local_service_ms`, config overrides), `helper` (config overrides, `service_ms`, `jitter_ms`),
`foreground` (None, `{"period_ms", "jobs"}` or a canned `{"script", "hold_ms"}` monitor), `policy_config`
(overrides per section), `expect` (trace expectations for the checker; `require` entries match event fields).
The requester schedule is bursty on purpose: two requests 10 ms apart every 250 ms (still 8 offers per second), so
the second of each pair finds the Pi lane busy and the remote route is actually exercised (without it the local
lane is idle at every release and B2 to B5 never learn a reply time, the no-probing limit).
"""

import copy
import hashlib

from .acceptance_scenarios import BASE_CONFIG
from .fake_detector import NANO_MANIFEST_DIGEST

NANO_DIGEST_HEX = NANO_MANIFEST_DIGEST.hex()

FIXTURE_RUNTIME = copy.deepcopy(BASE_CONFIG)
# Deviation from the plan's fixture values, recorded here: remote attempt estimate 60 ms (plan 150) and handoff
# estimate 50 ms (Week 2 base 100). With 150/100 the idle Pi lane always estimates local (115 ms) below remote
# (155 ms), and the reserve (local estimate + handoff) leaves a caller wait under the remote estimate whenever the
# lane is busy, so B3 and B4 would never borrow and the guards would never be exercised.
FIXTURE_RUNTIME["requester"].update(deadline_ms=400, freshness_ms=400, local_service_estimate_ms=110,
                                    remote_attempt_estimate_ms=60, handoff_estimate_ms=50)

FIXTURE_POLICY = {
    "status": "test-provisional",
    "estimator": {"feedback_window": 8, "feedback_min_samples": 3, "feedback_quantile_permille": 900,
                  "feedback_stale_ms": 1000},
    "variants": {"nano_service_estimate_ms": 60},
    "b3": {"window_ms": 1000, "service_estimate_ms": 30, "allowance_ms": 200},
    "b4": {"service_estimate_ms": 30, "stale_ms": 40, "foreground_service_estimate_ms": 30, "margin_ms": 5},
    "foreground": {"deadline_ms": 100, "publish_interval_ms": 10, "in_flight_cap": 2, "state_port": 1},
}

FAKE = {"pi_tiny_ms": 100, "pi_nano_ms": 50, "helper_ms": 25, "foreground_ms": 25, "jitter_ms": 5}
# Foreground period (ms); both gaps are at least STALE4 (40 ms). Deviation from the plan (heavy 50 ms), recorded here:
# at 50 ms the B4 guard never saw a risk with the fixture services, so P4 could not show FOREGROUND_RISK refusals.
LIGHT_FG, HEAVY_FG = 100, 40
SWEEP_GRID_MS = (0, 100, 200, 400)           # B3 allowance per 1000 ms window (fixture, not an OD1 grid)
HELPER_GUARD = {"B3": "fixed-allowance", "B4": "foreground"}

REQUESTER_RATE = 8
DEFAULT_SECONDS = 10                         # P and V scenarios; C1 and C2 use 30 s (the plan's window)
SWEEP_SECONDS = 30


def burst_offsets(seconds, pair_gap_ms=10, period_ms=250, start_ms=0):
    """Pairs of requests every `period_ms` (8 per second at 250 ms), starting at `start_ms`."""
    return [start_ms + n * period_ms + k * pair_gap_ms for n in range(seconds * 1000 // period_ms) for k in (0, 1)]


def steady_offsets(period_ms, seconds):
    return list(range(0, seconds * 1000, period_ms))


def foreground(period_ms, seconds):
    return {"period_ms": period_ms, "jobs": seconds * 1000 // period_ms}


def dedup_keys_for(offers):
    """The helper dedup ledger must hold every offer of an arm with room to spare: at least twice the offers, never
    below the base fixture limit. A smaller ledger silently refuses the tail of the arm with DEDUP_LIMIT."""
    return max(FIXTURE_RUNTIME["helper"]["dedup_max_keys"], 2 * offers)


def arm(arm_id, policy, *, seconds=DEFAULT_SECONDS, fg=HEAVY_FG, offsets=None, local_ms=None, helper=None,
        helper_ms=None, helper_jitter=None, guard=None, policy_config=None, requester=None, expect=None, fg_spec=None, **extra):
    """One arm. `policy` None builds the helper-only control (no requester process)."""
    offsets = offsets if offsets is not None else burst_offsets(seconds)
    helper = {"dedup_max_keys": dedup_keys_for(len(offsets)), **(helper or {})}
    local = local_ms if local_ms is not None else (FAKE["pi_nano_ms"] if policy in ("seq-nano", "par-nano")
                                                   else FAKE["pi_tiny_ms"])
    return {"id": arm_id, "policy": policy, "guard": guard or HELPER_GUARD.get(policy, "common"),
            "seconds": seconds,
            "requester": {"offsets_ms": offsets,
                          "local_service_ms": local, "config": requester or {}},
            "helper": {"service_ms": helper_ms if helper_ms is not None else FAKE["helper_ms"],
                       "jitter_ms": FAKE["jitter_ms"] if helper_jitter is None else helper_jitter, "config": helper},
            "foreground": fg_spec if fg_spec is not None else (foreground(fg, seconds) if fg else None),
            "policy_config": policy_config or {}, "expect": expect or {}, **extra}


def req(count=None, node="pi", **match):
    return {"node": node, "match": match, "count": count}


def jet(count=None, **match):
    return req(count, "jetson", **match)


def idle_snapshots(start_ms, end_ms, every_ms=10):
    return [{"at_ms": at, "jobs": []} for at in range(start_ms, end_ms, every_ms)]


def tight_snapshots(start_ms, end_ms, every_ms=10):
    """A running job released at `start_ms` with a 5 ms deadline: any 30 ms borrowed job would breach it."""
    return [{"at_ms": at, "jobs": [{"release_ms": start_ms, "deadline_ms": start_ms + 5, "remaining_ms": 30,
                                    "state": "running"}]} for at in range(start_ms, end_ms, every_ms)]


def build_scenarios(seconds=DEFAULT_SECONDS):
    s = seconds
    refusing = {"max_pending": 0}
    scenarios = [
        arm("P0", "B0", seconds=s, expect={"require": [req(0, event_type="rpc_start"),
                                                         jet(0, event_type="admission")]}),
        arm("P1", "B1", seconds=s, helper=refusing,
            expect={"require": [jet(action="refuse", failure_reason="WORKER_CAPACITY"),
                                req(event_type="app_terminal", reason="REMOTE_FAILED"),
                                req(event_type="rpc_end", status="RESOURCE_EXHAUSTED"),
                                req(0, event_type="queue", action="enqueue")]}),
        arm("P2a", "B2", seconds=s, expect={"require": [req(event_type="placement", phase="initial",
                                                              estimate_source="recent", decision="remote")]}),
        # helper 120 ms (plan 300): the attempt timeout is 130 to 235 ms (cutoff minus the fallback reserve), so a
        # 300 ms helper never returns an OK reply and B2 never learns anything (the no-probing limit); 120 ms
        # replies feed the estimator and then move placements to local
        arm("P2b", "B2", seconds=s, helper_ms=120,
            expect={"require": [req(event_type="placement", phase="initial", estimate_source="recent",
                                    decision="local")]}),
        arm("P3", "B3", seconds=s, policy_config={"b3": {"allowance_ms": 100}},
            expect={"require": [jet(failure_reason="FIXED_ALLOWANCE", event_type="admission"),
                                jet(event_type="guard", action="reserve"),
                                req(event_type="placement", phase="fallback", decision="local")]}),
        arm("P4", "B4", seconds=s, fg=HEAVY_FG,
            expect={"require": [jet(event_type="guard", action="refuse", reason="FOREGROUND_RISK"),
                                req(event_type="placement", phase="fallback", decision="local")]}),
        arm("P4s", "B4", seconds=s, fg=None, expect={"stale_ns": 40_000_000, "foreground_scripted": True,
                                                       "require": [jet(failure_reason="STALE_FOREGROUND_STATE",
                                                                       event_type="admission")]},
            fg_spec={"script": idle_snapshots(0, 1500), "hold_ms": s * 1000}),
        arm("P4d", "B4", seconds=3, fg=None, offsets=[0, 150, 160], helper_ms=100, helper_jitter=0,
            expect={"foreground_scripted": True,
                    "require": [jet(1, event_type="guard", action="recheck_refuse"),
                                jet(1, event_type="queue", action="guard_refuse"),
                                jet(event_type="admission", action="accept")]},
            fg_spec={"script": idle_snapshots(0, 230) + tight_snapshots(230, 2000), "hold_ms": 3000}),
        arm("P5a", "B5", seconds=s, helper=refusing,
            expect={"require": [req(event_type="placement", phase="fallback", decision="local"),
                                req(event_type="placement", phase="initial", decision="remote")]}),
        # Deviation: 150 ms deadline and freshness (fixture base 400 ms) so B5's idle estimate exceeds the budget.
        arm("P5b", "B5", seconds=s, requester={"deadline_ms": 150, "freshness_ms": 150},
            expect={"require": [req(event_type="placement", phase="initial", decision="local")]}),
        arm("VS", "seq-nano", seconds=s, helper=refusing,
            expect={"require": [req(event_type="app_terminal", winner_model="nano",
                                    winner_model_manifest_sha256=NANO_DIGEST_HEX),
                                req(event_type="placement", phase="fallback", decision="local")]}),
        arm("VP1", "par-nano", seconds=s, helper_ms=300,
            expect={"require": [req(event_type="app_terminal", winner_route="local", winner_model="nano"),
                                req(event_type="rpc_end", requester_cancelled=True),
                                jet(event_type="work_end")]}),
        arm("VP2", "par-nano", seconds=s, local_ms=350,
            expect={"require": [req(event_type="app_terminal", winner_route="remote"),
                                req(event_type="queue", action="withdraw")]}),
        arm("VP3", "par-nano", seconds=s, helper=refusing,
            expect={"unobserved_send_max": 4, "require": [req(event_type="app_terminal", winner_route="local"),
                                req(event_type="rpc_end", status="RESOURCE_EXHAUSTED")]}),
    ]
    return scenarios


def sweep_points():
    """C1: B3 allowance grid plus the no-allowance reference (B3 requester rule with the common guard)."""
    points = [{"point": f"A{ms}", "allowance_ms": ms, "reference": ("no-borrowing" if ms == 0 else None)}
              for ms in SWEEP_GRID_MS]
    points.append({"point": "REF", "allowance_ms": None, "reference": "no-allowance (common guard)"})
    return points


def sweep_arms(point, seconds=SWEEP_SECONDS):
    """(treatment, control) for one C1 point. The control has the same helper guard and configs, no requester."""
    reference = point["allowance_ms"] is None
    guard = "common" if reference else "fixed-allowance"
    overrides = {} if reference else {"b3": {"allowance_ms": point["allowance_ms"]}}
    expect = {"foreground_jobs": seconds * 1000 // HEAVY_FG}
    if reference:
        expect["guard_pairing_override"] = "common"
    treatment = arm(f"C1-{point['point']}", "B3", seconds=seconds, guard=guard, policy_config=overrides,
                    expect=expect, point=point)
    control = arm(f"C1-{point['point']}-control", None, seconds=seconds, guard=guard, policy_config=overrides,
                  expect={"foreground_jobs": expect["foreground_jobs"]}, point=point)
    return treatment, control


def guard_check_arms(seconds=SWEEP_SECONDS):
    """C2 pairs: B4 and B0, each with its helper-only control, heavy foreground."""
    pairs = []
    for policy in ("B4", "B0"):
        guard = HELPER_GUARD.get(policy, "common")
        jobs = seconds * 1000 // HEAVY_FG
        treatment = arm(f"C2-{policy}", policy, seconds=seconds, guard=guard, expect={"foreground_jobs": jobs})
        control = arm(f"C2-{policy}-control", None, seconds=seconds, guard=guard, expect={"foreground_jobs": jobs})
        pairs.append((policy, treatment, control))
    return pairs


def catalog_digest():
    return hashlib.sha256(repr((FIXTURE_RUNTIME, FIXTURE_POLICY, FAKE, build_scenarios(2))).encode()).hexdigest()
