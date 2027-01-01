"""Regression cases for parcel evidence and decision denominators."""
import unittest
import ezdxf
from parcel_engine import evaluate, street_edges
from plan_review import spatial_context
from shapely.geometry import MultiLineString


class ReviewGaps(unittest.TestCase):
    def setUp(self):
        self.doc = ezdxf.new()
        self.ring = [(0,0),(30,0),(30,10),(0,10),(0,0)]
        self.review = dict(rule={"id":"RYD-1010"}, rings=[self.ring], kind="parcel",
                           parcel_confirmed=True, unit_hint=1)
        self.analysis = dict(relationships={"complete": True},
                             results=[dict(feature_index=0, area_m2=300, dxf_handle="ABCD")])

    def report(self):
        return evaluate(self.analysis, self.review, self.doc, 1, roads_complete=True, expanded=True)

    def checks(self):
        return {x["id"]:x for x in self.report()["rows"][0]}

    def test_inner_identity(self):
        self.review["rings"] = [[(0,0),(30,0),(0,20),(0,0)]]
        self.doc.layers.new("MASAR_INNER")
        e = self.doc.modelspace().add_lwpolyline([(1,1),(5,1),(5,3),(1,3)],close=True,
                                                  dxfattribs={"layer":"MASAR_INNER"})
        checks = self.checks()
        self.assertEqual(checks["RYD-0943"]["handles"], [e.dxf.handle])
        self.assertEqual({x.get("boundary_handle") for x in checks.values()}, {"ABCD"})

    def contact(self, edges):
        row = street_edges(self.ring, MultiLineString(edges))
        self.review["context"] = dict(status="checked", rows=[dict(row, feature_index=0,
                                      road_contact=40, road_overlap=0, outside=None)])
        return self.checks()

    def test_distinct_frontages(self):
        checks = self.contact([self.ring[:2], self.ring[1:3]])
        self.assertEqual(checks["RYD-0935"]["value"], 2)
        self.assertEqual(checks["RYD-1011"]["state"], "verify")
        self.assertIsNone(checks["RYD-1011"]["value"])
        self.assertEqual(checks["RYD-1010"]["state"], "fail")
        self.assertEqual(self.contact([self.ring[:2], self.ring[2:4]])["RYD-1011"]["state"], "pass")

    def test_elevated_road(self):
        self.doc.layers.new("ROAD")
        road = self.doc.modelspace().add_lwpolyline([(0,0),(30,0),(30,-5),(0,-5)],
                      close=True,dxfattribs={"layer":"ROAD","elevation":5})
        def status():
            return spatial_context(self.doc, ("","ROAD"), 1, [{}], self.analysis,self.review)["status"]
        self.assertEqual(status(),"incomplete")
        road.dxf.elevation=0
        self.assertEqual(status(),"checked")

    def test_rule_breakdown(self):
        report = self.report()
        stats = report["by_rule"]
        self.assertEqual(set(stats),set(report["rules"]))
        self.assertEqual(stats["RYD-1010"]["counts"]["fail"],1)
        self.assertEqual(stats["RYD-0949"]["applicable"],0)
        self.assertIsNone(stats["RYD-0949"]["coverage"])
        self.assertIsNone(stats["RYD-1011"]["compliance"])
        for state,n in report["summary"]["counts"].items():
            self.assertEqual(sum(v["counts"][state] for v in stats.values()),n)

    def test_missing_evidence(self):
        report = self.report()
        gaps = report["evidence_gaps"]
        self.assertEqual(gaps["units"], {"count":1,"sample_features":[0]})
        self.assertIn("road_contact",gaps)
        self.assertNotIn("angle_min",gaps)
        self.review["parcel_confirmed"]=False
        self.assertEqual(self.report()["evidence_gaps"], {"scope":{"count":1,"sample_features":[0]}})

    def test_scope_gate(self):
        self.review["unit_hint"]=None
        report=self.report()
        self.assertEqual(report["summary"]["decided"],0)
        self.assertEqual(report["evidence_gaps"],{"drawing_units":{"count":1,"sample_features":[0]}})

    def test_declaration_conflict_sources(self):
        self.doc.layers.new("MASAR_FACTS")
        for text in ("units=1","units=3"):
            self.doc.modelspace().add_text(text,dxfattribs={"insert":(1,1),"layer":"MASAR_FACTS"})
        item = self.checks()["RYD-1012"]
        self.assertEqual(item["state"],"verify")
        self.assertEqual(len(item["handles"]),2)

    def test_gap_sample_cap(self):
        from parcel_engine import evidence_gaps
        rules = {"A":{"key":"plot_width"}, "B":{"key":"road_edges"}}
        rows = [[dict(id=k, feature_index=i, state="missing", reason=None) for k in rules]
                for i in range(100)]
        self.assertEqual(evidence_gaps(rows,rules,1),
                         {"road_contact":{"count":100,"sample_features":list(range(10))}})

    def test_wide_reference(self):
        self.doc.layers.new("ROAD")
        self.doc.modelspace().add_lwpolyline([(0,0),(30,0),(30,-5),(0,-5)],
                      close=True,dxfattribs={"layer":"ROAD","const_width":1})
        context=spatial_context(self.doc, ("","ROAD"), 1, [{}], self.analysis,self.review)
        self.assertEqual(context["status"],"incomplete")

    def test_existing_allocation_needs_only_count(self):
        from unittest.mock import patch
        from parcel_engine import CATALOG
        self.doc.layers.new("MASAR_FACTS")
        self.doc.modelspace().add_text("unit_areas=150,150",
                         dxfattribs={"insert":(2,2),"layer":"MASAR_FACTS"})
        self.review["rule"]["id"]="RYD-1016"
        with patch.dict(CATALOG, {"RYD-1016":dict(key="unit_areas",profile="RYD-1016")}):
            gaps = self.report()["evidence_gaps"]
        self.assertNotIn("unit_areas",gaps)
        self.assertEqual(gaps["units"]["count"],1)
