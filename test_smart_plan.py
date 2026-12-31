import unittest
from smart_plan import PlanRequest, analyze

def feature(ring):
    return {"type":"Feature","geometry":{"type":"Polygon","coordinates":[ring]}}

class SmartPlanTests(unittest.TestCase):
    def test_screening(self):
        features = [
            feature([[0,0],[20,0],[20,20],[0,20],[0,0]]),
            feature([[30,0],[40,0],[40,20],[30,20],[30,0]]),
            feature([[0,0],[20,20],[0,20],[20,0],[0,0]])
        ]
        result = analyze(PlanRequest(geojson={"type":"FeatureCollection","features":features},
            coordinate_unit="m", min_area_m2=400, rule_reference="Illustrative only"))
        self.assertEqual(result["counts"], {"pass":1,"fail":1,"needs_review":1})
        self.assertEqual(result["results"][1]["deficit_m2"], 200)

    def screen(self, *items):
        return analyze(PlanRequest(geojson={"type":"FeatureCollection","features":list(items)},
            coordinate_unit="m", min_area_m2=400, rule_reference="Synthetic"))["results"]

    square = [[0,0],[20,0],[20,20],[0,20],[0,0]]

    def test_feature_schema(self):
        for item in [dict(feature(self.square),type="LineString"),feature(self.square)]:
            if item["type"]=="Feature":
                item["geometry"]["coordinates"]=[self.square, []]
            self.assertEqual(self.screen(item)[0]["status"],"needs_review")

    def test_strict_xy(self):
        for point in [[True,0],["20",0],[20,0,4]]:
            item=feature([[0,0],point,[20,20],[0,20],[0,0]])
            self.assertEqual(self.screen(item)[0]["status"],"needs_review")

    def test_repeated_vertex(self):
        self.assertEqual(self.screen(feature([[0,0]]+self.square))[0]["status"],"needs_review")

    def test_duplicate_group(self):
        other=[[x+20,y] for x,y in self.square]
        reverse=[[20,0],[0,0],[0,20],[20,20],[20,0]]
        rows=self.screen(*map(feature,[self.square,other,reverse,self.square]))
        self.assertEqual([r["status"] for r in rows],["needs_review","pass","needs_review","needs_review"])
        for i in [0,2,3]:
            self.assertIsNone(rows[i]["area_m2"])
            self.assertNotIn("deficit_m2",rows[i])



class IntegrationTests(unittest.TestCase):
    def report(self,*rings):
        return analyze(PlanRequest(geojson={"type":"FeatureCollection","features":[feature(r) for r in rings]},
            coordinate_unit="m", min_area_m2=400, rule_reference="test"))

    def box(self,x,y=0,w=20):
        return [[x,y],[x+w,y],[x+w,y+w],[x,y+w],[x,y]]

    def test_review_gate(self):
        report=self.report(self.box(0),self.box(10),self.box(50,0,5))
        self.assertEqual(report['counts'],dict(needs_review=2,fail=1,**{'pass':0}))
        for row in report['results'][:2]:
            self.assertIsNone(row['area_m2'])
            self.assertNotIn('deficit_m2',row)
            self.assertEqual(row['issues'],['overlap'])

    def test_original_indexes(self):
        report=self.report([], self.box(0),self.box(20),self.box(40,20))
        self.assertEqual(report['relationships']['shared_edges'],[[1,2,20.0]])
        self.assertEqual(report['relationships']['point_contacts'],[[2,3]])
        self.assertEqual(report['counts']['pass'],3)

    def test_diagnostic_peers(self):
        rows=self.report(self.box(0),[],self.box(5,5,5),self.box(10))['results']
        self.assertEqual(rows[0]['conflicts'],[{'feature_index':2,'kind':'contains'},{'feature_index':3,'kind':'overlap'}])
        self.assertIn({'feature_index':0,'kind':'inside'},rows[2]['conflicts'])

    def test_spatial_failure(self):
        from unittest.mock import patch
        with patch('linework.review_relationships',side_effect=ValueError('Dense layer')):
            report=self.report(self.box(0),self.box(20))
        self.assertEqual(report['counts']['needs_review'],2)
        self.assertFalse(report['relationships']['complete'])

    def test_blank_rule(self):
        with self.assertRaises(ValueError):
            PlanRequest(geojson={},coordinate_unit='m',min_area_m2=400,rule_reference='  ')

    def test_boolean_threshold(self):
        with self.assertRaises(ValueError):
            PlanRequest(geojson={},coordinate_unit='m',min_area_m2=True,rule_reference='test')

    def test_duplicate_does_not_hide_overlap(self):
        rows=self.report(self.box(0),self.box(0),self.box(10))['results']
        self.assertTrue(all(r['status']=='needs_review' for r in rows))
        self.assertEqual(rows[0]['issues'],['duplicate','overlap'])

if __name__ == "__main__":
    unittest.main()
