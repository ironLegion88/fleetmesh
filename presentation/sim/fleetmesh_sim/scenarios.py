"""Named scenarios (all SIMULATED)."""
from dataclasses import dataclass


@dataclass
class Scenario:
    name: str
    description: str
    n_veh: int = 40
    n_helpers: int = 5
    duration_s: float = 120.0
    map_m: float = 2000.0
    period_ms: tuple = (80.0, 200.0)
    load_profile: tuple = ((0.0, 1.0),)      # (t_s, rate multiplier)
    deadline_ms: float = 140.0
    local_wait_cap: int = 1
    # link
    base_ms: float = 4.0
    per_km_ms: float = 0.5
    jitter_sigma: float = 0.3
    bw_mbps: float = 100.0
    range_m: float = 1500.0
    loss: float = 0.01
    rto_ms: float = 50.0
    req_bytes: int = 160000
    resp_bytes: int = 2000
    # helper
    bq_bound: int = 4
    fg_period_ms: float = 100.0
    fg_deadline_ms: float = 60.0
    fg_cap: int = 2
    max_cands: int = 3
    detect_ms: float = 50.0
    suspect_ms: float = 2000.0
    # timeline events: dicts {t, kind: fail|degrade, helper|scope, dur, lat_mult, bw_mult, loss_add}
    events: tuple = ()


SCENARIOS = {}


def _add(s):
    SCENARIOS[s.name] = s


_add(Scenario("city-rush-hour",
    "City fleet, 40 vehicles, 5 helpers, load ramps to rush hour (1.5x) between 60 and 100 s.",
    load_profile=((0, 0.8), (30, 1.0), (60, 1.5), (100, 0.8))))
_add(Scenario("helper-failure-t60",
    "40 vehicles, 5 helpers, nominal load; helpers 0 and 1 fail at t=60 s and recover at t=100 s.",
    events=({"t": 60, "kind": "fail", "helper": 0, "dur": 40}, {"t": 60, "kind": "fail", "helper": 1, "dur": 40})))
_add(Scenario("link-degradation",
    "40 vehicles, 5 helpers, nominal load; all links degrade 40-80 s (latency x4, bandwidth x0.25, +3% loss).",
    events=({"t": 40, "kind": "degrade", "scope": "all", "dur": 40, "lat_mult": 4.0, "bw_mult": 0.25, "loss_add": 0.03},)))
_add(Scenario("lab-pair",
    "Testbed-like pair: 1 Pi-like requester, 1 Jetson-like helper over a wired direct link (0.29 ms RTT), 10 Hz.",
    n_veh=1, n_helpers=1, duration_s=60.0, map_m=10.0, period_ms=(100.0, 100.0), base_ms=0.145, per_km_ms=0.0,
    jitter_sigma=0.15, bw_mbps=1000.0, range_m=1e6, loss=0.0, max_cands=1))
