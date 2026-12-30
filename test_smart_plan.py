import unittest
from smart_plan import PlanRequest, analyze

def feature(ring):
    return {"type":"Feature","geometry":{"type":"Polygon","coordinates":[ring]}}

class SmartPlanTests(unittest.TestCase):
    def test_screening(self):
        features = [
            feature([[0,0],[20,0],[20,20],[0,20],[0,0]]),
            feature([[0,0],[10,0],[10,20],[0,20],[0,0]]),
            feature([[0,0],[20,20],[0,20],[20,0],[0,0]])
        ]
        result = analyze(PlanRequest(geojson={"type":"FeatureCollection","features":features},
            coordinate_unit="m", min_area_m2=400, rule_reference="Illustrative only"))
        self.assertEqual(result["counts"], {"pass":1,"fail":1,"needs_review":1})
        self.assertEqual(result["results"][1]["deficit_m2"], 200)

if __name__ == "__main__":
    unittest.main()
