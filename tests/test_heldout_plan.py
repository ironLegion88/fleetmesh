import contextlib
import copy
import io
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from fleetmesh import heldout_plan as hp, policy_boards as pb, run_layout

import heldout_fixture as fx
from layout_fixture import make_runs


class PlanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.design = fx.write_design(cls.tmp.name)
        cls.plan = hp.build_plan(cls.design)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def specs(self, plan=None, stages=None):
        return pb.expand_plan(plan or self.plan, stages)

    def test_the_plan_has_no_nulls_and_passes_its_own_checks(self):
        self.assertEqual(pb.nulls(self.plan), [])
        self.assertEqual(pb.validate_plan(self.plan), [])
        self.assertEqual(hp.check_plan(self.plan, self.design), [])
        json.dumps(self.plan)

    def test_stage_order_and_arm_counts(self):
        self.assertEqual([s["id"] for s in self.plan["stages"]],
                         ["B-0", "H-M1", "H-H1", "H-M2", "H-H2", "E4", "E4-W", "H-M3", "H-H3"])
        specs = self.specs()
        counts = {}
        for spec in specs:
            counts[spec["stage"]] = counts.get(spec["stage"], 0) + 1
        self.assertEqual(counts, {"B-0": 1, "H-M1": 18, "H-H1": 18, "H-M2": 18, "H-H2": 18, "E4": 22, "E4-W": 6,
                                  "H-M3": 18, "H-H3": 18})
        self.assertEqual(sum(1 for s in specs if s["stage"].startswith("H-")), 108)
        self.assertEqual([s["name"] for s in specs if s["stage"] == "E4-W"], ["F2", "F3", "F4", "F13", "F14", "F22"])

    def test_names_pair_order_and_control_position(self):
        names = [s["name"] for s in self.specs(stages={"H-M1"})]
        self.assertEqual(names[:4], ["main-b1-B1-control", "main-b1-B1", "main-b1-B3-A100-control", "main-b1-B3-A100"])
        block2 = [s["name"] for s in self.specs(stages={"H-H2"})]
        self.assertEqual(block2[:2], ["heavy-b2-B5", "heavy-b2-B5-control"])           # policy first in block 2
        self.assertEqual(len({s["name"] for s in self.specs()}), len(self.specs()))
        kinds = {s["name"]: s["kind"] for s in self.specs(stages={"H-M1"})}
        self.assertEqual(kinds["main-b1-B0"], "treatment")
        self.assertEqual(kinds["main-b1-B0-control"], "control")

    def test_overrides_per_condition_and_label(self):
        by = {s["name"]: s for s in self.specs()}
        self.assertEqual(by["main-b1-B3-A100"]["policy_overrides"], {"b3": {"allowance_ms": 100}})
        self.assertEqual(by["main-b2-B3-A400-control"]["policy_overrides"], {"b3": {"allowance_ms": 400}})
        self.assertEqual(pb.spec_policy(by["main-b1-B4"], self.plan)["b4"]["foreground_service_estimate_ms"], 54)
        self.assertEqual(pb.spec_policy(by["heavy-b1-B4"], self.plan)["b4"]["foreground_service_estimate_ms"], 47)
        self.assertEqual(pb.spec_policy(by["main-b1-B4-onnx"], self.plan)["b4"]["foreground_service_estimate_ms"], 30)
        self.assertEqual(pb.spec_policy(by["heavy-b3-B4-onnx"], self.plan)["b4"]["foreground_service_estimate_ms"], 29)
        self.assertIn("SENSITIVITY", by["main-b1-B4-onnx"]["label"])
        self.assertIsNone(by["main-b1-B4"].get("label"))
        self.assertEqual(by["main-b1-B3-A200"]["guard"], "fixed-allowance")
        self.assertEqual(by["main-b1-B4"]["guard"], "foreground")
        self.assertEqual(by["main-b1-B4-control"]["guard"], "foreground")             # control keeps the arm's helper guard

    def test_arms_expect_offers_and_foreground_jobs_and_use_the_condition_foreground(self):
        by = {s["name"]: s for s in self.specs()}
        main = pb.build_arm(by["main-b1-B2"], self.plan, "main-b1-B2")
        heavy = pb.build_arm(by["heavy-b1-B2"], self.plan, "heavy-b1-B2")
        self.assertEqual((main["expect"]["offers"], main["expect"]["foreground_jobs"]), (240, 303))
        self.assertEqual((heavy["expect"]["offers"], heavy["expect"]["foreground_jobs"]), (240, 600))
        self.assertEqual((main["foreground"]["regime"], heavy["foreground"]["regime"]), ("variable", "steady"))
        self.assertEqual(main["foreground"]["observation_ids"][:4], [1, 2, 3, 1])
        self.assertEqual(main["policy_base"]["b4"]["foreground_service_estimate_ms"], 54)
        control = pb.build_arm(by["main-b1-B2-control"], self.plan, "x")
        self.assertNotIn("offers", control["expect"])
        self.assertNotIn("fault", main)

    def test_both_conditions_and_every_b4_arm_get_an_idle_admission_note(self):
        notes = pb.idle_admission_notes(self.plan, self.specs())
        self.assertEqual(len(notes), 4)
        text = "\n".join(notes)
        for condition, total, verdict in (("MAIN", 116, "does NOT"), ("HEAVY", 109, "does NOT"), ("MAIN", 92, "holds"),
                                          ("HEAVY", 91, "holds")):
            self.assertTrue(any(f"({condition})" in n and f"= {total} ms" in n and verdict in n for n in notes), (condition, total))
        self.assertIn("SENSITIVITY", text)

    def test_stale4_is_checked_against_each_condition(self):
        plan = copy.deepcopy(self.plan)
        plan["conditions"]["HEAVY"]["policy"]["b4"]["stale_ms"] = 55
        problems = pb.validate_plan(plan)
        self.assertTrue(any("HEAVY" in p and "STALE4" in p for p in problems), problems)
        facts = {}
        found = [p for p in pb.evaluate_board_preflight(
            {"pi_config_sha256": "a", "jetson_config_sha256": "a", "pi_policy_sha256": "b", "jetson_policy_sha256": "b"},
            {"revision": "r"}, plan, self.specs(plan, {"H-M1", "H-H1"}), None, True) if "STALE4" in p]
        self.assertEqual(len(found), 1)
        self.assertIn("gap 50", found[0])

    def test_unknown_plan_keys_and_bad_references_are_refused(self):
        plan = copy.deepcopy(self.plan)
        plan["surprise"] = 1
        self.assertTrue(any("unknown plan keys" in p for p in pb.validate_plan(plan)))
        plan = copy.deepcopy(self.plan)
        plan["stages"][1]["condition"] = "LIGHT"
        self.assertTrue(any("unknown condition" in p for p in pb.validate_plan(plan)))
        plan = copy.deepcopy(self.plan)
        del plan["offers"]
        self.assertTrue(any("needs offers" in p for p in pb.validate_plan(plan)))
        plan = copy.deepcopy(self.plan)
        plan["conditions"]["MAIN"]["policy"]["b4"]["surprise"] = 1
        self.assertTrue(any("unexpected or missing keys" in p for p in pb.validate_plan(plan)))

    def test_check_plan_catches_each_kind_of_drift(self):
        def problems(mutate):
            plan = copy.deepcopy(self.plan)
            mutate(plan)
            return hp.check_plan(plan, self.design)

        self.assertTrue(any("not approved" in p for p in problems(lambda p: p.update(status="test-provisional"))))
        self.assertTrue(problems(lambda p: p["offers"]["1"]["observation_ids"].__setitem__(5, 1)))   # does not expand: digest
        def swap_order(p):
            rows = p["run_order"]["1"]
            rows[0], rows[2] = rows[2], rows[0]
        self.assertTrue(any("order or names" in p for p in problems(swap_order)))
        self.assertTrue(any("policy bytes" in p for p in problems(
            lambda p: p["conditions"]["MAIN"]["policy"]["b4"].update(foreground_service_estimate_ms=56))))
        self.assertTrue(any("foreground offsets" in p for p in problems(
            lambda p: p["conditions"]["MAIN"]["foreground"].update(seed=7101))))
        self.assertTrue(any("runtime profile digest" in p for p in problems(
            lambda p: p["runtime_profile"].update(sha256="0" * 64))))
        self.assertTrue(any("stage order" in p for p in problems(lambda p: p["stages"].reverse())))
        self.assertTrue(any("E4 arm list" in p for p in problems(lambda p: p["e4"]["arms"].pop())))
        self.assertTrue(any("expected runtime digest" in p for p in problems(
            lambda p: p["e4"]["cases"]["OVL"].update(expected_runtime_config_sha256="bad"))))
        self.assertTrue(any("expectation differs" in p for p in problems(
            lambda p: p["e4"]["arms"][1].update(expect={}))))

    def test_a_changed_offered_id_is_caught_by_the_digest_check(self):
        plan = copy.deepcopy(self.plan)
        plan["offers"]["1"]["observation_ids"][5] = 1
        with self.assertRaises(ValueError):
            pb.build_arm(next(s for s in self.specs(plan, {"H-M1"}) if s["kind"] == "treatment"), plan, "x")
        self.assertTrue(any("requester sequence differs" in p for p in hp.check_plan(plan, self.design)))

    def test_e4_arms_carry_the_case_settings_and_the_withdrawal_key_only_on_par_nano_wr(self):
        faults = [s for s in self.specs() if s["stage"] == "E4"]
        self.assertEqual(len(faults), 22)
        self.assertEqual(faults[0]["name"], "e4-nom-seq-nano")
        self.assertEqual(faults[1]["name"], "e4-nom-par-nano-wr")
        for spec in faults:
            wr = spec["name"].endswith("-par-nano-wr")
            self.assertEqual(bool(spec["expect_extra"].get("unobserved_send_rule")), wr, spec["name"])
            self.assertEqual(spec["policy"] == "par-nano", wr)
            self.assertEqual(spec["condition"], "MAIN")
            self.assertEqual(spec["offers"]["sequence_sha256"], self.plan["offers"]["1"]["sequence_sha256"])
        by = {s["name"]: s for s in faults}
        ovl = pb.build_arm(by["e4-ovl-B1"], self.plan, "e4-ovl-B1")
        self.assertEqual(ovl["helper"]["config"], {"max_pending": 0})
        una = pb.build_arm(by["e4-una-B5"], self.plan, "e4-una-B5")
        self.assertEqual(una["requester"]["config"], {"connect_timeout_ms": 100})
        self.assertEqual(una["fault"]["proxy_script"], {"default": {"mode": "refuse"}})
        self.assertEqual(by["e4-una-B5"]["expected"]["runtime_config_sha256"], "r2")
        self.assertEqual(by["e4-ovl-B1"]["expected"]["runtime_config_sha256"], "r1")
        self.assertEqual(by["e4-nom-seq-nano"]["expected"]["runtime_config_sha256"], "r0")
        arm = pb.build_arm(by["e4-dis-par-nano-wr"], self.plan, "e4-dis-par-nano-wr")
        self.assertEqual(arm["expect"]["unobserved_send_rule"], "withdrawn_after_local_win")
        self.assertTrue(arm["expect"]["require"])                                      # the case's fault-produced expectation
        self.assertNotIn("unobserved_send_rule", pb.build_arm(by["e4-dis-seq-nano"], self.plan, "x")["expect"])

    def test_the_disconnect_rule_is_on_the_dis_arms_only(self):
        for spec in (s for s in self.specs() if s["stage"] == "E4"):
            self.assertEqual("unobserved_send_reset_rule" in spec["expect_extra"], spec["case"] == "DIS", spec["name"])
            if spec["case"] == "DIS":
                self.assertEqual(spec["expect_extra"]["unobserved_send_reset_rule"], "tied_to_proxy_reset")
        self.assertEqual(sum("unobserved_send_reset_rule" in s["expect_extra"] for s in self.specs() if s["stage"] == "E4"), 4)

    def test_deadline_exceeded_applies_only_where_the_remote_attempt_is_not_withdrawn(self):
        def has_deadline(arm):
            return any(i["match"].get("status") == "DEADLINE_EXCEEDED" for i in arm["expect"].get("require", []))
        by = {s["name"]: s for s in self.specs() if s["stage"] == "E4"}
        for case in ("tmo", "exp"):
            for policy in ("seq-nano", "B1", "B5"):
                arm = pb.build_arm(by[f"e4-{case}-{policy}"], self.plan, "x")
                self.assertTrue(has_deadline(arm), (case, policy))
                self.assertNotIn("par_remote_outcome", arm["expect"])
            par = pb.build_arm(by[f"e4-{case}-par-nano-wr"], self.plan, "x")
            self.assertFalse(has_deadline(par), case)
            self.assertEqual(par["expect"]["par_remote_outcome"], "local_win_withdrawn")
            self.assertEqual(par["expect"]["unobserved_send_rule"], "withdrawn_after_local_win")
            self.assertTrue(all("except_policies" not in i for i in par["expect"].get("require", [])))
        exp_par = pb.build_arm(by["e4-exp-par-nano-wr"], self.plan, "x")
        self.assertTrue(any(i["match"].get("hook") == "after_inference_delay" for i in exp_par["expect"]["require"]))
        self.assertFalse(any("par_remote_outcome" in s["expect_extra"] for s in by.values() if s["policy"] != "par-nano"))
        self.assertEqual(sorted(n for n, s in by.items() if "par_remote_outcome" in s["expect_extra"]),
                         ["e4-exp-par-nano-wr", "e4-tmo-par-nano-wr"])

    def test_check_plan_catches_a_changed_require_or_a_dropped_rule(self):
        def problems(edit):
            plan = copy.deepcopy(self.plan)
            edit(plan)
            return hp.check_plan(plan, self.design)
        self.assertTrue(any("required trace events" in p for p in problems(
            lambda p: p["e4"]["cases"]["TMO"]["expect_require"][0].pop("except_policies"))))
        self.assertTrue(any("expectation differs" in p for p in problems(
            lambda p: next(a for a in p["e4"]["arms"] if a["name"] == "e4-dis-B1")["expect"].clear())))
        self.assertTrue(any("expectation differs" in p for p in problems(
            lambda p: next(a for a in p["e4"]["arms"] if a["name"] == "e4-tmo-par-nano-wr")["expect"].pop("par_remote_outcome"))))

    def test_requester_schedule_digests_are_recorded_for_a_dataset(self):
        ids = sorted({i for b in self.plan["offers"].values() for i in b["observation_ids"]})
        dataset = {"sha256": "h" * 64, "count": 300, "annotation_sha256": "a" * 64,
                   "observations": [{"id": i, "sha256": f"{i:064x}"} for i in ids]}
        plan = hp.build_plan(self.design, requester_dataset=dataset)
        digests = {b["schedule_sha256"] for b in plan["offers"].values()}
        self.assertEqual(len(digests), 3)
        self.assertEqual(hp.check_plan(plan, self.design), [])
        by = {s["name"]: s for s in pb.expand_plan(plan)}
        self.assertEqual(by["main-b1-B2"]["expected"]["requester_schedule_sha256"], plan["offers"]["1"]["schedule_sha256"])
        self.assertEqual(by["main-b1-B2"]["expected"]["dataset_sha256"], "h" * 64)

    def test_standin_plan_has_no_frozen_runtime_digest_and_is_test_provisional(self):
        plan = hp.build_plan(self.design, standin=True)
        self.assertEqual((plan["status"], plan["start_lead_s"]), ("test-provisional", 20))
        self.assertEqual(pb.validate_plan(plan, stand_in=True), [])
        self.assertTrue(all("runtime_config_sha256" not in s.get("expected", {}) for s in pb.expand_plan(plan)))

    def test_the_cli_builds_checks_and_never_overwrites(self):
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "plan.json"
            self.assertEqual(hp.main(["build", "--design", str(self.design), "--out", str(out)]), 0)
            self.assertEqual(hp.main(["check", "--design", str(self.design), "--plan", str(out)]), 0)
            with self.assertRaises(SystemExit):
                hp.main(["build", "--design", str(self.design), "--out", str(out)])
            standin = Path(tmp) / "standin.json"
            hp.main(["build", "--design", str(self.design), "--out", str(standin), "--standin"])
            self.assertEqual(hp.main(["check", "--design", str(self.design), "--plan", str(standin)]), 1)    # not a board plan


    def test_an_old_flat_design_and_plan_path_is_mapped_through_the_layout(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "runs"
            make_runs(root, grouped=True)
            name = "week3-heldout-design-20261129T115318Z"
            grouped = root / "policies" / "heldout" / name
            shutil.rmtree(grouped)
            shutil.copytree(self.design, grouped)
            plan = root / "policies" / "heldout" / "plan.json"
            plan.write_text(json.dumps(self.plan))
            run_layout.clear_cache()
            err = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(err):
                code = hp.main(["check", "--design", str(root / name), "--plan", str(root / "plan.json")])
            self.assertEqual(code, 0)
            self.assertIn("no problems", out.getvalue())
            self.assertEqual(err.getvalue().count("runs path relocated"), 2)
            self.assertIn(str(grouped), err.getvalue())


if __name__ == "__main__":
    unittest.main()
