"""Calibrated parameters. Every entry: value, kind (measured|derived|assumed), source."""
import bisect

RUN_CPU = "week1-cpu-warm-c0c22b3-20261126T205636Z"
RUN_CUDA = "week1-jetson-accel-3fea0df-20261126T212015Z"
RUN_CLOCK = "week1-clock-20261126T205355Z"


class QDist:
    """Piecewise-linear quantile function through (u, value) points; sample = Q(U)."""
    def __init__(self, vmin, p50, p95, p99, vmax):
        self.us = [0.0, 0.5, 0.95, 0.99, 1.0]
        self.vs = [vmin, p50, p95, p99, vmax]
        self.p50, self.p95, self.p99 = p50, p95, p99

    def q(self, u):
        i = min(max(bisect.bisect_right(self.us, u) - 1, 0), len(self.us) - 2)
        u0, u1 = self.us[i], self.us[i + 1]
        return self.vs[i] + (self.vs[i + 1] - self.vs[i]) * (u - u0) / (u1 - u0)

    def sample(self, rng):
        return self.q(rng.random())


# service_ms distributions (min, p50, p95, p99, max) in ms, from summary.json service_ms
SERVICE = {
    "pi_tiny_t4":   QDist(101.256704, 103.663513, 106.995507, 120.582565, 141.427935),
    "pi_nano_t4":   QDist(48.625792, 50.944732, 53.08027, 54.711236, 72.083151),
    "jetson_cuda_tiny": QDist(21.223003, 24.78112, 27.485148, 30.429946, 31.033504),
}

PARAMS = {
    "pi_tiny_t4_service_ms": dict(value="min 101.26 p50 103.66 p95 107.00 p99 120.58 max 141.43", kind="measured",
        source=RUN_CPU + " summary.json (pi tiny, 4 threads, service_ms)"),
    "pi_nano_t4_service_ms": dict(value="min 48.63 p50 50.94 p95 53.08 p99 54.71 max 72.08", kind="measured",
        source=RUN_CPU + " summary.json (pi nano, 4 threads, service_ms)"),
    "jetson_cuda_tiny_service_ms": dict(value="min 21.22 p50 24.78 p95 27.49 p99 30.43 max 31.03", kind="measured",
        source=RUN_CUDA + " profile-20261126T213339Z/summary.json (CUDAExecutionProvider, 1 thread config; 6-thread config p50 25.01 p95 27.74)"),
    "quantile_interpolation": dict(value="piecewise-linear between min,p50,p95,p99,max", kind="assumed",
        source="modelling choice; true distribution shape between quantiles not measured"),
    "wired_direct_link_rtt_ms": dict(value=0.29, kind="measured",
        source=RUN_CLOCK + " README (direct link, 0.25-0.5 ms noted; 0.29 ms ICMP figure supplied in task brief)"),
    "wired_bandwidth_mbps": dict(value=1000, kind="assumed", source="gigabit Ethernet assumed; link speed not read from the runs"),
    "wireless_base_oneway_ms": dict(value=4.0, kind="assumed", source="city wireless link; no wireless measurement exists"),
    "wireless_bandwidth_mbps": dict(value=100, kind="assumed", source="no measurement"),
    "latency_per_km_ms": dict(value=0.5, kind="assumed", source="no measurement"),
    "jitter_sigma": dict(value=0.3, kind="assumed", source="lognormal multiplicative one-way latency jitter"),
    "loss_model": dict(value="per-message loss prob; each loss adds RTO 50 ms (retransmit), max 4", kind="assumed",
        source="TCP-like behaviour abstracted; loss never silently drops a request"),
    "request_payload_bytes": dict(value=160000, kind="assumed", source="typical COCO val JPEG ~160 KB; sizes not taken from run"),
    "response_payload_bytes": dict(value=2000, kind="assumed", source="detections + telemetry"),
    "observation_period_ms": dict(value="80-200 per vehicle, uniform (5-12.5 Hz)", kind="assumed", source="workload design"),
    "deadline_ms": dict(value=140, kind="assumed", source="workload design; chosen between Nano and Tiny local latency"),
    "foreground_period_ms": dict(value=100, kind="assumed", source="Jetson foreground Tiny stream; regime values not final"),
    "foreground_deadline_ms": dict(value=60, kind="assumed", source="workload design"),
    "foreground_service": dict(value="same as jetson_cuda_tiny", kind="derived", source=RUN_CUDA),
    "helper_borrowed_queue_bound": dict(value=4, kind="assumed", source="bounded FIFO from design; size not yet approved"),
    "foreground_inflight_cap": dict(value=2, kind="assumed", source="FG_CAP value not final"),
    "local_waiting_cap": dict(value=1, kind="assumed", source="requester local FIFO"),
    "failure_detect_ms": dict(value=50, kind="assumed", source="time to see UNAVAILABLE for work lost mid-failure"),
    "suspect_window_ms": dict(value=2000, kind="assumed", source="requester avoids helper after UNAVAILABLE"),
    "stale_telemetry_estimate": dict(value="1 job ahead at Jetson p95 service", kind="assumed", source="conservative default when no reply within telemetry_fresh_ms"),
    "telemetry_fresh_ms": dict(value=1000, kind="assumed", source="older reports replaced by conservative estimate"),
    "fallback_reserve_ms": dict(value="Nano p95 + 2 = 55.1", kind="derived", source=RUN_CPU),
    "b3_depth_allowance": dict(value=2, kind="assumed", source="fixed reserve setting; not tuned on calibration data"),
    "vehicle_speed_mps": dict(value="6-14", kind="assumed", source="Manhattan-grid walk, 250 m blocks"),
    "all_core_cpu_tails": dict(value="Pi Tiny t4 p99 120.6 / max 141.4 (heavier tail than Nano)", kind="measured", source=RUN_CPU),
}
