import unittest
import math
from parcel_engine import CATALOG, compare, angles, parse_label, summarize, evaluate


class RuleTests(unittest.TestCase):
    def test_targets(self):
        self.assertEqual(len(CATALOG), 46 + 10*("RYD-1016" in CATALOG) + 8*("RYD-0980" in CATALOG))
        for code,r in CATALOG.items():
            with self.subTest(code=code):
                t=r["target"]
                self.assertEqual(compare(r,None),"missing")
                if type(t) is bool:
                    self.assertEqual(compare(r,t),"pass")
                    self.assertEqual(compare(r,not t),"fail")
                    self.assertEqual(compare(r,0),"verify")
                    continue
                for v in [True,math.inf,-1,float("nan"),"10"]:
                    self.assertEqual(compare(r,v),"verify")
                if r["op"]=="BETWEEN":
                    low, high = t
                    self.assertEqual([compare(r,v) for v in (low-1,low,high,high+1)],["fail","pass","pass","fail"])
                else:
                    self.assertEqual(compare(r,t),"verify" if "CF-25" in r["cases"] else "pass")
                    self.assertEqual(compare(r,t-1),"pass" if r["op"]=="<=" else "fail")
                    self.assertEqual(compare(r,t+1),"pass" if r["op"]==">=" else "fail")

    def test_labels(self):
        self.assertEqual(parse_label("units=٣;entrances=۰;partition=1"),
                         {"units":3,"entrances":0,"partition":True})
        for bad in ("partition=2","units=0","units=1;units=1","units=3.5","unknown=0","units=-3"):
            with self.assertRaises(ValueError):
                parse_label(bad)

    def test_orientation_and_extra_points(self):
        shape=[(1,1),(1,3),(2,3),(3,3),(3,1),(1,1)]
        self.assertTrue(angles(shape)["rectangle"])
        shape=[(0,0),(4,0),(4,1),(1,1),(1,4),(0,4),(0,0)]
        for points in (shape,shape[::-1]):
            self.assertEqual(angles(points)["angle_max"],270)

    def test_near_straight_segment_requires_review(self):
        ring=[[0,0],[10,0.001],[20,0],[20,20],[0,20],[0,0]]
        review={"rings":[ring],"rule":{"id":"RYD-1010"},"kind":"parcel","unit_hint":1,"parcel_confirmed":True}
        result=evaluate({"relationships":{"complete":True},"results":[{"area_m2":399.99}]},review,None,1)
        states={x["id"]:x["state"] for x in result["rows"][0]}
        self.assertEqual(states["RYD-0949"],"verify")
        self.assertEqual(states["RYD-0948"],"verify")
        self.assertEqual(states["RYD-1010"],"fail")

    def test_coverage(self):
        self.assertIsNone(summarize([[dict(state="missing")]])["compliance"])
        self.assertIsNone(summarize([[dict(state="excluded")]])["coverage"])
        report=summarize([[dict(state=s) for s in ("pass","missing","verify","fail","excluded")]])
        self.assertEqual((report["coverage"],report["compliance"]),(50,50))


class EngineTests(unittest.TestCase):
    def setUp(self):
        import test_api
        self.api=test_api.ApiTests()
        self.api.setUp()
        self.addCleanup(self.api.doCleanups)
        self.api.data.update(profile="RYD-1010",scope_confirmed="true",rule_reference="RYD-1010",parcel_confirmed="true")

    def report(self, texts=(), roads=(), **data):
        import ezdxf,tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"demo.dxf"
            path.write_bytes(self.api.dxf)
            doc=ezdxf.readfile(path)
            doc.layers.new("MASAR_FACTS")
            for xy,label in texts:
                if isinstance(label, tuple):
                    doc.modelspace().add_mtext(label[0],dxfattribs={"layer":"MASAR_FACTS","insert":xy})
                    continue
                doc.modelspace().add_text(label,dxfattribs={"layer":"MASAR_FACTS","insert":xy})
            if roads:
                doc.layers.new("STREETS")
                for pts in roads:
                    doc.modelspace().add_lwpolyline(pts,close=True,dxfattribs={"layer":"STREETS"})
                data["road_layer"]="STREETS"
            doc.saveas(path)
            response=self.api.post(payload=path.read_bytes(),data={**self.api.data,**data})
            self.assertEqual(response.status_code,200,response.text[:200])
            result=response.json()["review"]["checks"]
            return [{v["id"]:v for v in row} for row in result["rows"]]

    def test_bound_dxf_evidence(self):
        a,b = self.report([((5,5),"units=3")], roads=[[(0,-10),(20,-10),(20,0),(0,0)]],
                          roads_complete="true", rule_matrix="2")
        self.assertNotEqual(a["RYD-1010"]["boundary_handle"], b["RYD-1010"]["boundary_handle"])
        for i,row in enumerate((a,b)):
            self.assertEqual({x["feature_index"] for x in row.values()}, {i})
            self.assertEqual(len({x["boundary_handle"] for x in row.values()}), 1)
        self.assertEqual(b["RYD-1010"]["deviation"], -200)
        self.assertEqual(b["RYD-1010"]["evidence_kind"], "boundary")
        self.assertEqual(a["RYD-1011"]["evidence_kind"], "road_contact")
        self.assertEqual(a["RYD-1012"]["evidence_kind"], "declaration")
        self.assertNotIn(a["RYD-1012"]["boundary_handle"], a["RYD-1012"]["handles"])
        self.assertNotIn("deviation", a["RYD-1010"])
        self.assertNotIn("evidence_kind", b["RYD-1012"])

    def test_no_inferred_approval(self):
        a,b=self.report()
        self.assertEqual(a["RYD-1010"]["state"],"pass")
        self.assertEqual(b["RYD-1010"]["state"],"fail")
        self.assertEqual(a["RYD-0949"]["state"],"excluded")
        for code in ["RYD-0935","RYD-0951","RYD-1012","RYD-1011","RYD-1014"]:
            self.assertEqual(a[code]["state"],"missing")

    def test_declarations_and_conflicting_labels(self):
        a,b=self.report([((5,5),"units=3;entrances=0;partition=1;subdivision=0"),
                         ((32,2),"units=2"),((35,4),"units=3")])
        for code,status in [(1012,"pass"),(951,"fail"),(1013,"pass"),(1014,"fail")]:
            self.assertEqual(a[f"RYD-{code:04}"]["state"],status)
        self.assertEqual(b["RYD-1012"]["state"],"verify")

    def test_road_completeness(self):
        road=[[(0,-10),(20,-10),(20,0),(0,0)]]
        a,b=self.report(roads=road,roads_complete="true")
        self.assertEqual(a["RYD-1011"]["value"],20)
        self.assertEqual(b["RYD-0935"]["state"],"fail")
        self.assertEqual(b["RYD-1010"]["state"],"fail")
        a,b=self.report(roads=road)
        self.assertEqual(a["RYD-1011"]["state"],"missing")
        self.assertEqual(b["RYD-0935"]["state"],"missing")

    def test_partial_road_contact(self):
        a,_=self.report(roads=[[(0,-1),(10,-1),(10,0),(0,0)]],roads_complete="true")
        self.assertEqual(a["RYD-1011"]["state"],"verify")

    def test_contradictory_evidence(self):
        a,_=self.report([((8,8),"entrances=0;collector_direct=1")])
        self.assertEqual(a["RYD-0951"]["state"],"verify")

    def test_angle_conflict(self):
        ring=[[0,0],[10,0],[5,5*math.sqrt(3)],[0,0]]
        review={"rings":[ring],"rule":{"id":"RYD-1010"},"kind":"parcel","unit_hint":1,"parcel_confirmed":True}
        record=evaluate({"relationships":{"complete":True},"results":[{"area_m2":43.3}]},review,None,1)
        states={item["id"]:item["state"] for item in record["rows"][0]}
        self.assertEqual(states["RYD-0948"],"excluded")
        self.assertEqual(states["RYD-0950"],"verify")

    def test_multiline_and_split_evidence(self):
        a,b=self.report([((4,4),(r"units=٣\Pentrances=1",)),((8,8),"partition=0")])
        for code in ("RYD-1012","RYD-0951","RYD-1014"):
            self.assertEqual(a[code]["state"],"pass")
            self.assertEqual(len(a[code]["handles"]),1)
            self.assertEqual(b[code]["state"],"missing")

    def test_conflicts_are_local_and_sticky(self):
        labels=[((6,6),"units=3;entrances=1"),((7,7),"units=1"),((8,8),"units=3")]
        for order in (labels,labels[::-1]):
            a,_=self.report(order)
            self.assertEqual(a["RYD-1012"]["state"],"verify")
            self.assertIsNone(a["RYD-1012"]["value"])
            self.assertEqual(a["RYD-0951"]["state"],"pass")
            self.assertEqual(a["RYD-1014"]["state"],"missing")

    def test_duplicate_agreement_does_not_add_units(self):
        a,_=self.report([((4,4),"units=2"),((6,6),("units=2",))])
        self.assertEqual(a["RYD-1012"]["value"],2)
        self.assertEqual(a["RYD-1012"]["state"],"fail")
        self.assertEqual(len(a["RYD-1012"]["handles"]),2)

    def test_entrance_conflict_holds_direct_access(self):
        a,_=self.report([((4,4),"entrances=0"),((6,6),"entrances=1;collector_direct=0;units=3")])
        for code in ("RYD-0951","RYD-0952","RYD-0953"):
            self.assertEqual(a[code]["state"],"verify")
        self.assertEqual(a["RYD-1012"]["state"],"pass")

    def test_malformed_multiline_cannot_mask_conflict(self):
        a,_=self.report([((4,4),"units=3"),((6,6),(r"units=1\Pbad",))])
        self.assertEqual(a["RYD-1012"]["state"],"verify")
        self.assertEqual(a["RYD-1010"]["state"],"pass")

    def test_edge_label_never_approves(self):
        a,_=self.report([((0,4),"units=3")])
        self.assertEqual(a["RYD-1012"]["state"],"verify")

    def test_version_opt_in(self):
        self.assertNotIn("RYD-0941",self.report()[0])
        row=self.report(rule_matrix="2")[0]
        for n in (941,942,943):
            self.assertEqual(row[f"RYD-{n:04}"]["state"],"excluded")


class InnerTests(unittest.TestCase):
    triangle=[(0,0),(40,0),(0,40),(0,0)]
    five=[(0,0),(20,0),(20,15),(15,20),(0,20),(0,0)]
    box=[(2,2),(8,2),(8,6),(2,6)]

    def check(self,ring,boxes=(),rear=None):
        import ezdxf
        doc=ezdxf.new()
        doc.layers.new("MASAR_INNER")
        for b in boxes:
            doc.modelspace().add_lwpolyline(b,close=True,dxfattribs={"layer":"MASAR_INNER"})
        if rear is not None:
            doc.layers.new("MASAR_FACTS")
            doc.modelspace().add_text("rear_sides="+str(rear),dxfattribs={"insert":(5,5),"layer":"MASAR_FACTS"})
        v=dict(rings=[ring],rule={"id":"RYD-1010"},kind="parcel",unit_hint=1,parcel_confirmed=True)
        m=evaluate(dict(relationships={"complete":True},results=[{}]),v,doc,1,expanded=True)
        self.assertEqual(m["version"],2)
        return {int(x["id"][4:]):x["state"] for x in m["rows"][0]}

    def test_triangle_with_extra_vertex(self):
        row=self.check([(0,0),(10,0),*self.triangle[1:]],[self.box],1)
        self.assertEqual([row[i] for i in (941,942,943)],["pass","excluded","pass"])

    def test_pentagon_and_rear_count(self):
        row=self.check(self.five[::-1],[self.box],2)
        self.assertEqual([row[i] for i in (941,942,943)],["fail","pass","excluded"])

    def test_partial_or_multiple_shapes(self):
        for boxes in ([self.box,self.box], [[(0,0),(21,0),(21,5),(0,5)]]):
            self.assertEqual(self.check(self.five,boxes)[942],"verify")

    def test_missing_inner_is_not_failure(self):
        self.assertEqual(self.check(self.five)[942],"missing")

    def test_wrong_shape(self):
        self.assertEqual(self.check(self.triangle,[self.box[:3]])[943],"fail")

    def test_uncertain_vertex(self):
        row=self.check([(0,0),(10,0.001),(20,0),(20,20),(0,20),(0,0)],[self.box],1)
        self.assertEqual([row[i] for i in (941,942,943)],["verify"]*3)


class BindingTests(unittest.TestCase):
    def setUp(self):
        self.review = dict(rule={"id":"RYD-1010"}, kind="parcel", unit_hint=1,
                           parcel_confirmed=True, rings=[
                               [(x,0),(x+20,0),(x+20,20),(x,20),(x,0)]
                               for x in (0,30)])
        self.parcels = [dict(feature_index=i, area_m2=400) for i in range(2)]

    def run_checks(self):
        return evaluate(dict(results=self.parcels, relationships={"complete":True}),
                        self.review, None, 1, expanded=True)

    def assert_unbound(self):
        report = self.run_checks()
        self.assertEqual(report["summary"]["decided"], 0)
        self.assertTrue(all(x["state"] == "incomplete" and x["value"] is None
                            and x["reason"] == "feature_alignment" and "feature_index" not in x
                            for row in report["rows"] for x in row))

    def test_reordered_rows(self):
        self.parcels.reverse()
        self.assert_unbound()

    def test_missing_ring(self):
        self.review["rings"].pop()
        self.assert_unbound()

    def test_reordered_road_measurements(self):
        self.review["context"] = dict(status="checked", rows=[dict(feature_index=i) for i in (1,0)])
        self.assert_unbound()

    def test_missing_and_boolean_indexes(self):
        self.parcels[0]["feature_index"] = False
        self.assert_unbound()
        for p in self.parcels:
            del p["feature_index"]
        self.assert_unbound()

    def test_duplicate_handles(self):
        for p, handle in zip(self.parcels, ("00ab","AB")):
            p["dxf_handle"] = handle
        report = self.run_checks()
        self.assertTrue(all(x["state"] == "verify" and x["reason"] == "boundary_identity"
                            and "boundary_handle" not in x for row in report["rows"] for x in row))

    def test_invalid_handle_does_not_block_neighbor(self):
        for bad in ("0",None,"?", "A"*17):
            self.parcels[0]["dxf_handle"] = bad
            first, second = self.run_checks()["rows"]
            self.assertTrue(all(x["state"] == "verify" for x in first))
            self.assertTrue(any(x["state"] == "pass" for x in second))
            self.assertTrue(all("boundary_handle" not in x for x in second))

    def test_signed_interval_distance(self):
        from parcel_engine import deviation
        self.assertEqual([deviation(CATALOG["RYD-1011"], v) for v in (18,20,65,68)], [-2,0,0,3])

    def test_all_profiles(self):
        profiles = {r["profile"] for r in CATALOG.values()} - {"common"}
        seen = set()
        for profile in profiles:
            self.review["rule"]["id"] = profile
            result = self.run_checks()
            seen.update(result["rules"])
            for i,row in enumerate(result["rows"]):
                self.assertTrue(all(x["feature_index"] == i for x in row))
                self.assertEqual({x["id"] for x in row},
                                 {k for k,r in CATALOG.items() if r["profile"] in ("common",profile)})
        self.assertEqual(seen,set(CATALOG))

class UnitCatalogTests(unittest.TestCase):
    def test_incomplete_private_source(self):
        import tempfile
        from pathlib import Path
        from parcel_engine import unit_rules
        self.assertEqual(unit_rules(None), {})
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "test.json"
            path.write_text('{"tables":{"rules":[]}}')
            with self.assertRaises(ValueError):
                unit_rules(path)

    def test_unavailable_profile(self):
        from unittest.mock import patch
        from plan_review import resolve_rule, HTTPException
        with patch.dict(CATALOG, {}, clear=True), self.assertRaises(HTTPException) as ctx:
            resolve_rule("RYD-1016", True, 1, "RYD-1016", per_unit=True)
        self.assertEqual(ctx.exception.detail["code"], "unit_profile_unavailable")


class UnitProfileTests(unittest.TestCase):
    def setUp(self):
        import test_api
        # Local CI exercises the same paths without requiring the private registry.
        if "RYD-1016" not in CATALOG:
            from unittest.mock import patch
            fixture = {}
            for start, limit in ((1016, 130), (1022, 100)):
                for i, (key, op, target) in enumerate((
                        ("unit_areas", ">=", limit), ("plot_width", "BETWEEN", [10, 30]),
                        ("units", "<=", 5), ("subdivision", "PROHIBITED", False),
                        ("partition", "PROHIBITED", False)), start):
                    fixture[f"RYD-{i}"] = dict(profile=f"RYD-{start}", key=key, op=op,
                        target=target, cases=[], page=1, section="fixture", source="fixture", unit=None)
            mock = patch.dict(CATALOG, fixture)
            mock.start()
            self.addCleanup(mock.stop)
        self.api = test_api.ApiTests()
        self.api.setUp()
        self.addCleanup(self.api.doCleanups)
        self.api.data.update(per_unit="true", profile="RYD-1016", rule_reference="RYD-1016", min_area_m2="130",
                             scope_confirmed="true", parcel_confirmed="true", rule_matrix="2")

    report = EngineTests.report

    def test_no_whole_parcel_decision(self):
        data = self.api.post().json()
        self.assertEqual(data["analysis"]["counts"], {"pass":0,"fail":0,"needs_review":2})
        for row in data["analysis"]["results"]:
            self.assertNotIn("deficit_m2", row)
        self.assertEqual(self.report()[0]["RYD-1016"]["state"], "missing")
        self.api.data["min_area_m2"] = "100"
        self.assertEqual(self.api.post().status_code, 422)

    def test_lowest_allocation_not_mean(self):
        row, other = self.report([((2,2),"units=3;unit_areas=140,١٢٩٫٥,130.5;partition=0;subdivision=1")])
        self.assertEqual(row["RYD-1016"]["deviation"], -0.5)
        self.assertEqual(row["RYD-1016"]["state"], "fail")
        self.assertTrue(row["RYD-1016"]["handles"])
        self.assertEqual(other["RYD-1016"]["state"], "missing")
        self.assertEqual([row[f"RYD-{i}"]["state"] for i in range(1017,1021)],
                         ["missing","pass","fail","pass"])

    def test_allocation_conflicts(self):
        for label in ("units=2;unit_areas=130,130,140","units=3;unit_areas=130,130,141",
                      "units=3;unit_areas=0,200,200","units=3;unit_areas=nan"):
            self.assertEqual(self.report([((2,2),label)])[0]["RYD-1016"]["state"],"verify")
        self.assertEqual(self.report([((2,2),"units=3")])[0]["RYD-1016"]["state"],"missing")
        self.assertEqual(self.report([((2,2),"units=3;unit_areas=130,130,140")])[0]["RYD-1016"]["state"],"pass")

    def test_separated_units_with_street(self):
        row = self.report([((2,2),"units=4;unit_areas=100,100,100,100;partition=1;subdivision=0")],
                          roads=[[(0,0),(20,0),(20,-5),(0,-5)]], roads_complete="true",
                          profile="RYD-1022",rule_reference="RYD-1022",min_area_m2="100")[0]
        self.assertEqual([row[f"RYD-{i}"]["state"] for i in range(1022,1027)],
                         ["pass","pass","pass","pass","fail"])
