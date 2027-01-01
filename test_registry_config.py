import base64
import json
import unittest
import zlib
from parcel_engine import CATALOG, unit_rules
from main import home


class ConfigTests(unittest.TestCase):
    def test_registry_checks(self):
        for raw in (b'[]',b'{}',b' ' * 140000,json.dumps([{"rule_id":"unknown"}]*18).encode()):
            packed=base64.b64encode(zlib.compress(raw)).decode()
            with self.assertRaises(ValueError):
                unit_rules(None,packed)
            with self.assertRaises(ValueError):
                unit_rules("conflicting-path",packed)

    def test_readiness(self):
        self.assertEqual(home()["parcel_rule_count"],len(CATALOG))
        self.assertTrue(home()["parcel_sheet_available"])
        self.assertNotIn("rules",home())
