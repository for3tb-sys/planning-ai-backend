import unittest
from copy import deepcopy

from site_review import apply_site_review


class SiteReviewTests(unittest.TestCase):
    def setUp(self):
        self.report = {
            "scope": "preliminary",
            "counts": {"pass": 1, "fail": 1, "needs_review": 1},
            "results": [
                {"status": "pass", "area_m2": 500, "deficit_m2": 0},
                {"status": "fail", "area_m2": 300, "deficit_m2": 100},
                {"status": "needs_review", "area_m2": None, "reason": "Invalid polygon topology"},
            ],
        }

    def test_measure_only(self):
        for layer in ("حدود الموقع", "حدود__الموقع", "SiteBoundary", "SITE  BOUNDARY",
                      "A-Site_Bndy-01", "site poundary", "Site--Boundary"):
            with self.subTest(layer=layer):
                report = deepcopy(self.report)
                apply_site_review(layer, report)
                self.assertEqual(report["counts"], {"pass": 0, "fail": 0, "needs_review": 3})
                self.assertEqual(report["scope"], "Possible site boundary; measurement only")
                for row, area in zip(report["results"], [500, 300]):
                    self.assertEqual(row, {"status": "needs_review", "area_m2": None,
                                           "measured_area_m2": area, "reason": "Site boundary only"})
                self.assertEqual(report["results"][2], self.report["results"][2])

    def test_preserve_parcels(self):
        for layer in ("PARCEL", "حدود القطع", "SITE_ROADS", "Parcel_boundary"):
            report = deepcopy(self.report)
            apply_site_review(layer, report)
            self.assertEqual(report, self.report)

    def test_repeated_application(self):
        apply_site_review("SiteBoundary", self.report)
        expected = deepcopy(self.report)
        apply_site_review("SiteBoundary", self.report)
        self.assertEqual(self.report, expected)
