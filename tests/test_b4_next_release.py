import unittest

from fleetmesh.guards import ForegroundGuard


class B4NextReleaseTests(unittest.TestCase):
    def guard(self, snapshot):
        class Receiver:
            def latest(self_inner):
                return snapshot
        return ForegroundGuard(Receiver(), estimate_ns=40, margin_ns=5, stale_ns=80, foreground_service_ns=30)

    def snap(self, next_release):
        return {"seq": 1, "sample_ns": 100, "jobs": [], "next_release_ns": next_release[0],
                "next_deadline_ns": next_release[1]}

    def test_b4_binding_next_release_refuses(self):
        # cursor 100 + 40 + 5 = 145; the next release (r120, d170) then ends at 175 >= 170
        guard = self.guard(self.snap((120, 170)))
        self.assertEqual(guard.reserve(b"k" * 16, 100), "FOREGROUND_RISK")
        self.assertEqual(guard.detail()["deficit_ns"], 5)
        self.assertEqual(self.guard(self.snap((120, 176))).reserve(b"k" * 16, 100), None)

    def test_b4_future_release_waits_for_its_release_time(self):
        # the next release is far ahead: its job starts at 500, ends 530, so d520 refuses and d531 admits
        guard = self.guard(self.snap((500, 520)))
        self.assertEqual(guard.reserve(b"k" * 16, 100), "FOREGROUND_RISK")
        self.assertEqual(guard.detail()["deficit_ns"], 10)
        self.assertEqual(self.guard(self.snap((500, 531))).reserve(b"k" * 16, 100), None)


if __name__ == "__main__":
    unittest.main()
