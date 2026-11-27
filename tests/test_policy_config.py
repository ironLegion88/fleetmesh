import copy
import hashlib
import json
from pathlib import Path
import unittest

from fleetmesh.policy_config import load_policy_config, parse_policy_config
from fleetmesh.runtime_config import ConfigError

TEMPLATE = Path(__file__).resolve().parent.parent / "configs" / "week3-policy.template.json"
VALID = {
    "status": "test-provisional",
    "estimator": {"feedback_window": 8, "feedback_min_samples": 3, "feedback_quantile_permille": 900,
                  "feedback_stale_ms": 2000},
    "variants": {"nano_service_estimate_ms": 60},
    "b3": {"window_ms": 1000, "service_estimate_ms": 40, "allowance_ms": 200},
    "b4": {"service_estimate_ms": 40, "stale_ms": 80, "foreground_service_estimate_ms": 30, "margin_ms": 5},
    "foreground": {"deadline_ms": 100, "publish_interval_ms": 25, "in_flight_cap": 2, "state_port": 47600},
}


def encode(raw):
    return json.dumps(raw).encode()


class PolicyConfigTests(unittest.TestCase):
    def test_template_is_all_null_and_rejected(self):
        raw = json.loads(TEMPLATE.read_text())
        self.assertEqual(set(raw), set(VALID))
        leaves = [raw["status"]] + [v for name, section in raw.items() if name != "status" for v in section.values()]
        self.assertTrue(all(v is None for v in leaves))
        for section in VALID:
            if section != "status":
                self.assertEqual(set(raw[section]), set(VALID[section]), section)
        with self.assertRaises(ConfigError):
            load_policy_config(TEMPLATE)

    def test_valid_profile_converts_ms_to_ns_and_records_digest(self):
        data = encode(VALID)
        config = parse_policy_config(data)
        self.assertEqual(config.config_sha256, hashlib.sha256(data).hexdigest())
        self.assertEqual(config.status, "test-provisional")
        self.assertEqual(config.estimator.feedback_stale_ns, 2_000_000_000)
        self.assertEqual((config.estimator.feedback_window, config.estimator.feedback_quantile_permille), (8, 900))
        self.assertEqual((config.b3.window_ns, config.b3.allowance_ns), (1_000_000_000, 200_000_000))
        self.assertEqual((config.b4.margin_ns, config.b4.foreground_service_estimate_ns), (5_000_000, 30_000_000))
        self.assertEqual((config.foreground.deadline_ns, config.foreground.state_port), (100_000_000, 47600))
        self.assertEqual(config.variants.nano_service_estimate_ns, 60_000_000)

    def test_unknown_missing_null_bool_and_bounds_rejected(self):
        def mutate(path, value):
            raw = copy.deepcopy(VALID)
            target = raw
            for key in path[:-1]:
                target = target[key]
            if value is KeyError:
                del target[path[-1]]
            else:
                target[path[-1]] = value
            return encode(raw)

        cases = [(("b3", "allowance_ms"), None), (("b3", "allowance_ms"), True), (("b3", "allowance_ms"), 1.5),
                 (("b3", "allowance_ms"), "5"), (("b3", "allowance_ms"), -1), (("b3", "window_ms"), 0),
                 (("b3", "extra"), 1), (("b3", "window_ms"), KeyError), (("estimator", "feedback_window"), 0),
                 (("estimator", "feedback_quantile_permille"), 0), (("estimator", "feedback_quantile_permille"), 1001),
                 (("foreground", "state_port"), 0), (("foreground", "state_port"), 65536),
                 (("foreground", "in_flight_cap"), 0), (("b4", "margin_ms"), -1), (("status",), "frozen"),
                 (("status",), None), (("surprise",), {})]
        for path, value in cases:
            with self.assertRaises(ConfigError, msg=(path, value)):
                parse_policy_config(mutate(path, value))
        parse_policy_config(mutate(("b3", "allowance_ms"), 0))                  # zero allowance is legal
        parse_policy_config(mutate(("estimator", "feedback_quantile_permille"), 1000))
        parse_policy_config(mutate(("foreground", "state_port"), 65535))
        for bad in (b"[]", b"{", b'{"status": NaN}', b'{"status": "approved", "status": "approved"}'):
            with self.assertRaises(ConfigError, msg=bad):
                parse_policy_config(bad)

    def test_relations_min_samples_and_stale_versus_publish_interval(self):
        raw = copy.deepcopy(VALID)
        raw["estimator"]["feedback_min_samples"] = 9            # above the window of 8
        with self.assertRaises(ConfigError):
            parse_policy_config(encode(raw))
        raw["estimator"]["feedback_min_samples"] = 8            # equal is allowed
        parse_policy_config(encode(raw))
        raw = copy.deepcopy(VALID)
        raw["b4"]["stale_ms"] = raw["foreground"]["publish_interval_ms"]
        with self.assertRaises(ConfigError):
            parse_policy_config(encode(raw))
        raw["b4"]["stale_ms"] += 1
        parse_policy_config(encode(raw))


if __name__ == "__main__":
    unittest.main()
