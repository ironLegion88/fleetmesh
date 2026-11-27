import threading
import time
import unittest

from fleetmesh.fake_detector import FakeDetector
from fleetmesh.fake_device import FakeDevice, serve_on_device


def run_clients(device, count, service_ms, stagger_s=0.03):
    finished = []
    threads = []

    def client(n):
        serve_on_device(device.address, service_ms)
        finished.append(n)

    for n in range(count):
        thread = threading.Thread(target=client, args=(n,))
        thread.start()
        threads.append(thread)
        time.sleep(stagger_s)           # fixes the arrival order
    for thread in threads:
        thread.join(10)
    return finished


class FakeDeviceTests(unittest.TestCase):
    def test_concurrency_one_serializes_fifo(self):
        device = FakeDevice(0, 1).start()
        self.addCleanup(device.stop)
        started = time.monotonic()
        finished = run_clients(device, 4, 80)
        self.assertEqual(finished, [0, 1, 2, 3])                           # FIFO completion order
        self.assertGreaterEqual(time.monotonic() - started, 4 * 0.08 * 0.95)
        log = sorted(device.log, key=lambda row: row[1])
        self.assertEqual([row[0] for row in log], [0, 1, 2, 3])
        for earlier, later in zip(log, log[1:]):
            self.assertGreaterEqual(later[1], earlier[2])                  # no overlap with one slot
        two = FakeDevice(0, 2).start()
        self.addCleanup(two.stop)
        run_clients(two, 4, 80)
        spans = sorted(two.log, key=lambda row: row[1])
        overlaps = sum(later[1] < earlier[2] for earlier, later in zip(spans, spans[1:]))
        self.assertGreaterEqual(overlaps, 1)                               # two slots run work concurrently

    def test_service_time_is_deterministic_per_digest(self):
        detector = FakeDetector(service_ms=10, jitter_ms=20)
        jpegs = [bytes([n]) * 40 for n in range(40)]
        times = [detector.service_ms_for(jpeg) for jpeg in jpegs]
        self.assertEqual(times, [detector.service_ms_for(jpeg) for jpeg in jpegs])
        self.assertEqual(times, [FakeDetector(service_ms=10, jitter_ms=20).service_ms_for(jpeg) for jpeg in jpegs])
        self.assertTrue(all(10 <= value <= 30 for value in times))
        self.assertGreater(len(set(times)), 3)                             # the jitter actually varies
        self.assertEqual({FakeDetector(service_ms=10).service_ms_for(jpeg) for jpeg in jpegs}, {10})
        device = FakeDevice(0, 1).start()                                  # the device path uses the same service time
        self.addCleanup(device.stop)
        shared = FakeDetector(service_ms=0, jitter_ms=15, device=device.address)
        shared.infer(jpegs[3], 10_000)
        shared.infer(jpegs[3], 10_000)
        self.assertEqual(len(device.log), 2)
        self.assertAlmostEqual((device.log[0][2] - device.log[0][1]) / 1e6, shared.service_ms_for(jpegs[3]), delta=15)


if __name__ == "__main__":
    unittest.main()
