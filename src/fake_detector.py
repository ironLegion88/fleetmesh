"""Deterministic detector for workstation loopback tests. It needs no weights.

The output depends only on the JPEG digest, so every node sees identical results. `service_ms` sleeps
to stand in for inference time. It never decodes the image: the helper runtime checks the JPEG header
before admission, so the body only has to be hashed.
"""

import hashlib
from time import monotonic_ns, sleep

from .detector import Detection
from .fake_device import serve_on_device

MANIFEST_DIGEST = hashlib.sha256(b"fleetmesh-fake-detector-manifest").digest()
NANO_MANIFEST_DIGEST = hashlib.sha256(b"fleetmesh-fake-detector-nano-manifest").digest()
LABELS = tuple(f"class{index}" for index in range(80))


class FakeDetector:
    """`jitter_ms` adds a deterministic per-JPEG extra: service = service_ms + digest[0] % (jitter_ms + 1).
    `device=(host, port)` runs the service on a shared fake device (fake_device.py) instead of sleeping locally."""

    def __init__(self, *, service_ms=0, manifest_digest=MANIFEST_DIGEST, labels=LABELS, jitter_ms=0, device=None):
        self.service_ms = service_ms
        self.jitter_ms, self.device = jitter_ms, device
        self.manifest_digest = manifest_digest
        self.labels = list(labels)
        self.calls = 0

    def environment(self):
        return {"onnxruntime_version": "none", "manifest_sha256": self.manifest_digest.hex(),
                "weights_sha256": "0" * 64, "session_providers": ["FakeProvider"]}

    def service_ms_for(self, jpeg):
        return self.service_ms + hashlib.sha256(jpeg).digest()[0] % (self.jitter_ms + 1)

    def infer(self, jpeg, max_pixels):
        started = monotonic_ns()
        self.calls += 1
        digest = hashlib.sha256(jpeg).digest()
        service_ms = self.service_ms + digest[0] % (self.jitter_ms + 1)
        if self.device is not None:
            serve_on_device(self.device, service_ms)
        elif service_ms:
            sleep(service_ms / 1000)
        count = digest[0] % 4
        detections = []
        for index in range(count):
            a, b, c, d, e = digest[1 + 5 * index:6 + 5 * index]
            xmin, ymin = a / 512, b / 512
            detections.append(Detection(class_id=e % len(self.labels), confidence=0.25 + (c % 70) / 100,
                                        xmin=xmin, ymin=ymin, xmax=xmin + 0.1 + (d % 64) / 200,
                                        ymax=ymin + 0.1 + (d % 64) / 200))
        done = monotonic_ns()
        return detections, {"decode_ns": 0, "preprocess_ns": 0, "onnx_ns": done - started, "postprocess_ns": 0,
                            "service_ns": done - started}
