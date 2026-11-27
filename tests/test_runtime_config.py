import copy
import hashlib
import json
import unittest
from pathlib import Path

from fleetmesh.runtime_config import ConfigError, SCHEMA, load_config, parse_config

TEMPLATE = Path(__file__).resolve().parents[1] / "configs" / "week2-test-profile.template.json"

GOOD = {
    "status": "test-provisional",
    "requester": {"deadline_ms": 400, "freshness_ms": 400, "inflight_cap": 4, "local_workers": 1,
                  "local_intra_op_threads": 2, "local_max_pending": 2, "local_service_estimate_ms": 50,
                  "validation_estimate_ms": 5, "handoff_estimate_ms": 3, "remote_attempt_estimate_ms": 60, "connect_timeout_ms": 100,
                  "reconnect_backoff_ms": 10},
    "helper": {"workers": 1, "provider": ["CPUExecutionProvider"], "intra_op_threads": 2, "max_pending": 2,
               "ingress_limit": 8, "ingress_headroom": 2, "waiter_limit": 2, "dedup_max_keys": 64,
               "cache_max_entries": 4, "cache_max_bytes": 4096, "max_detections": 100, "max_rpc_remaining_ms": 60000},
    "shared": {"max_jpeg_bytes": 1000000, "max_pixels": 4000000},
}


def parse(mutate=None):
    raw = copy.deepcopy(GOOD)
    if mutate:
        mutate(raw)
    return parse_config(json.dumps(raw).encode())


class ConfigTests(unittest.TestCase):
    def test_valid_profile_converts_ms_once_and_hashes_bytes(self):
        data = json.dumps(GOOD).encode()
        config = parse_config(data)
        self.assertEqual(config.requester.deadline_ns, 400_000_000)
        self.assertEqual(config.requester.local_service_estimate_ns, 50_000_000)
        self.assertEqual(config.helper.provider, ("CPUExecutionProvider",))
        self.assertEqual(config.helper.cache_max_bytes, 4096)
        self.assertEqual(config.status, "test-provisional")
        self.assertEqual(config.config_sha256, hashlib.sha256(data).hexdigest())
        with self.assertRaises(Exception):
            config.requester.deadline_ns = 1

    def test_template_is_all_nulls_matches_schema_and_cannot_load(self):
        raw = json.loads(TEMPLATE.read_text())
        self.assertIsNone(raw["status"])
        self.assertEqual({k: set(v) for k, v in raw.items() if k != "status"},
                         {k: set(v) for k, v in SCHEMA.items()})
        self.assertTrue(all(value is None for section in SCHEMA for value in raw[section].values()))
        with self.assertRaises(ConfigError):
            load_config(TEMPLATE)

    def test_nulls_rejected_everywhere(self):
        for section, fields in SCHEMA.items():
            for field in fields:
                with self.assertRaises(ConfigError, msg=(section, field)):
                    parse(lambda raw: raw[section].__setitem__(field, None))
        with self.assertRaises(ConfigError):
            parse(lambda raw: raw.__setitem__("status", None))

    def test_non_integers_rejected(self):
        for value in (1.5, "4", True, 4.0):
            with self.assertRaises(ConfigError, msg=value):
                parse(lambda raw: raw["requester"].__setitem__("inflight_cap", value))
            with self.assertRaises(ConfigError, msg=value):
                parse(lambda raw: raw["requester"].__setitem__("deadline_ms", value))

    def test_minimums(self):
        for section, fields in SCHEMA.items():
            for field, (kind, minimum) in fields.items():
                if kind == "providers":
                    continue
                with self.assertRaises(ConfigError, msg=(section, field)):
                    parse(lambda raw: raw[section].__setitem__(field, minimum - 1))

    def test_minimum_values_are_accepted(self):
        def at_minimum(raw):
            for section, fields in SCHEMA.items():
                for field, (kind, minimum) in fields.items():
                    if kind != "providers":
                        raw[section][field] = minimum
        config = parse(at_minimum)
        self.assertEqual(config.requester.deadline_ns, 1_000_000)
        self.assertEqual(config.helper.max_pending, 0)

    def test_bad_relations(self):
        with self.assertRaises(ConfigError):
            parse(lambda raw: raw["helper"].update(waiter_limit=9, ingress_limit=8))
        with self.assertRaises(ConfigError):
            parse(lambda raw: raw["helper"].update(cache_max_entries=65, dedup_max_keys=64))

    def test_unknown_missing_and_duplicate_keys_and_bad_status(self):
        with self.assertRaises(ConfigError):
            parse(lambda raw: raw["shared"].__setitem__("extra", 1))
        with self.assertRaises(ConfigError):
            parse(lambda raw: raw["shared"].pop("max_pixels"))
        with self.assertRaises(ConfigError):
            parse(lambda raw: raw.__setitem__("other", {}))
        with self.assertRaises(ConfigError):
            parse(lambda raw: raw.__setitem__("status", "frozen"))
        with self.assertRaises(ConfigError):
            parse_config(b'{"status": "approved", "status": "approved"}')
        with self.assertRaises(ConfigError):
            parse_config(b"[1]")
        with self.assertRaises(ConfigError):
            parse_config(b"not json")

    def test_provider_list_rules(self):
        for value in ([], [""], ["A", "A"], "CPU", [1]):
            with self.assertRaises(ConfigError, msg=value):
                parse(lambda raw: raw["helper"].__setitem__("provider", value))
        config = parse(lambda raw: raw["helper"].__setitem__(
            "provider", ["CUDAExecutionProvider", "CPUExecutionProvider"]))
        self.assertEqual(config.helper.provider, ("CUDAExecutionProvider", "CPUExecutionProvider"))


if __name__ == "__main__":
    unittest.main()
