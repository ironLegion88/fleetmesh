import dataclasses, json, os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from fleetmesh_sim.engine import Sim, World, POLICIES
from fleetmesh_sim.output import metrics, trace
from fleetmesh_sim.scenarios import SCENARIOS
from fleetmesh_sim.calibration import PARAMS

SC = dataclasses.replace(SCENARIOS["helper-failure-t60"], n_veh=12, n_helpers=3, duration_s=30.0,
                         events=({"t": 12, "kind": "fail", "helper": 0, "dur": 8},
                                 {"t": 5, "kind": "degrade", "scope": "all", "dur": 5, "lat_mult": 3, "bw_mult": .3, "loss_add": .05}))


def run(p, seed=7, sc=SC):
    return Sim(sc, p, seed, World(sc, seed)).run_all()


class T(unittest.TestCase):
    def test_determinism(self):
        for p in ("B0", "B2", "B4", "B5"):
            a = json.dumps(trace(run(p), 7), sort_keys=True)
            b = json.dumps(trace(run(p), 7), sort_keys=True)
            self.assertEqual(a, b)
        self.assertNotEqual(json.dumps(trace(run("B2", 7), 7)), json.dumps(trace(run("B2", 8), 8)))

    def test_no_late_result_counted_timely(self):
        for p in POLICIES:
            s = run(p)
            n = 0
            for r in s.reqs:
                if s.final_outcome(r) == "timely":
                    n += 1
                    self.assertLess(r.t_commit, r.dl)
                    self.assertEqual(sum(1 for a in r.atts if a.outcome == "ok"), 1)
                for a in r.atts:
                    if a.outcome == "ok":
                        self.assertLess(a.t_resp, r.dl)
            self.assertEqual(n, metrics(s)["timely_useful"])
            self.assertLessEqual(n, len(s.reqs))

    def test_queue_bound(self):
        for p in POLICIES:
            s = run(p)
            for h in s.hel:
                self.assertLessEqual(h.max_bq, SC.bq_bound)
            for row in s.qseries:
                for w_total, w_b, busy in row:
                    self.assertLessEqual(w_b, SC.bq_bound)

    def test_b0_never_borrows_and_baseline_equal(self):
        s = run("B0")
        self.assertTrue(all(a.kind == "L" for r in s.reqs for a in r.atts))
        self.assertEqual(sum(h.borrowed_done for h in s.hel), 0)

    def test_same_workload_across_policies(self):
        self.assertEqual({len(run(p).reqs) for p in POLICIES}, {len(run("B0").reqs)})

    def test_failed_helper_serves_nothing_while_down(self):
        s = run("B1")
        for r in s.reqs:
            for a in r.atts:
                if a.kind == "R" and a.node == 0 and a.t_end is not None:
                    self.assertFalse(12000 < a.t_end < 20000)

    def test_trace_schema(self):
        t = trace(run("B3"), 7)
        for k in ("disclaimer", "nodes", "events", "flows", "flow_fields", "queue_series", "requests"):
            self.assertIn(k, t)
        self.assertEqual(len(t["flows"][0]), len(t["flow_fields"]))
        self.assertIn("SIMULATION", t["disclaimer"])
        self.assertEqual({e["kind"] for e in t["events"]}, {"helper_fail", "helper_recover", "link_degrade"})

    def test_calibration_documented(self):
        for k, v in PARAMS.items():
            self.assertIn(v["kind"], ("measured", "derived", "assumed"))
            self.assertTrue(v["source"])


if __name__ == "__main__":
    unittest.main()
