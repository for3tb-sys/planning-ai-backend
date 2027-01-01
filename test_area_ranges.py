"""Exercise private range profiles using isolated fixtures in public CI."""
import unittest
from unittest.mock import patch
from parcel_engine import CATALOG
from plan_review import RULES


class RangeTests(unittest.TestCase):
    def setUp(self):
        import test_api
        self.api = test_api.ApiTests()
        self.api.setUp()
        self.addCleanup(self.api.doCleanups)
        if "RYD-0980" not in CATALOG:
            fixture = {}
            for n in (980,985):
                code = f"RYD-{n:04}"
                rule = RULES[code]
                for j,(key,op,value,unit) in enumerate([
                        ("plot_area","BETWEEN",[rule["minimum"],rule["maximum"]],"m²"),
                        ("plot_width",">=",13,"m"),("subdivision","PROHIBITED",False,None),
                        ("partition","PROHIBITED",False,None)]):
                    fixture[f"RYD-{n+j:04}"] = dict(profile=code, key=key, op=op,
                        target=value, unit=unit, cases=["RV-33"] if j==0 else [],
                        page=rule["page"],source=rule["source"])
            ctx = patch.dict(CATALOG,fixture)
            ctx.start()
            self.addCleanup(ctx.stop)

    def submit(self,n=980,**changes):
        code=f"RYD-{n:04}"
        rule=RULES[code]
        data=dict(self.api.data,profile=code,rule_reference=code,scope_confirmed="true",
                  parcel_confirmed="true", min_area_m2=rule["minimum"],max_area_m2=rule["maximum"],
                  range_confirmed="true")
        data.update(changes)
        return self.api.post(data=data)

    def test_range_opt_in(self):
        for kwargs in (dict(range_confirmed="false"),dict(max_area_m2=1001),
                       dict(per_unit="true"),dict(scope_confirmed="false"),
                       dict(rule_reference="invalid"),dict(min_area_m2=10),
                       dict(profile="RYD-1010",rule_reference="RYD-1010",min_area_m2=400)):
            self.assertEqual(self.submit(**kwargs).status_code,422)
        with patch.dict(CATALOG,{},clear=True):
            self.assertEqual(self.submit().status_code,422)

    def test_both_profiles(self):
        for start in (980,985):
            r=self.submit(start)
            self.assertEqual(r.status_code,200,r.text[:150])
            d=r.json()
            self.assertEqual(d["analysis"]["counts"],{"pass":1,"fail":1,"needs_review":0})
            self.assertTrue(d["review"]["rule"]["range_confirmed"])
            checks=d["review"]["checks"]
            for i in range(start,start+4):
                self.assertIn(f"RYD-{i:04}",checks["by_rule"])
            self.assertEqual(checks["by_rule"][f"RYD-{start:04}"]["coverage"],100)

    def test_upper_bound_and_evidence(self):
        from pathlib import Path
        import tempfile,ezdxf
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"range.dxf"
            path.write_bytes(self.api.dxf)
            doc=ezdxf.readfile(path)
            for layer in ("STREETS","MASAR_FACTS"):
                doc.layers.new(layer)
            m=doc.modelspace()
            high=RULES["RYD-0980"]["maximum"]
            for x,area in ((100,high),(200,high+1)):
                m.add_lwpolyline([(x,0),(x+27,0),(x+27,area/27),(x,area/27)],
                                 close=True,dxfattribs={"layer":"PARCEL"})
                m.add_lwpolyline([(x,0),(x+27,0),(x+27,-3),(x,-3)],
                                 close=True,dxfattribs={"layer":"STREETS"})
                m.add_text("partition=1;subdivision=0",dxfattribs={"layer":"MASAR_FACTS","insert":(x+2,2)})
            doc.saveas(path)
            self.api.dxf=path.read_bytes()
        for n in (980,985):
            r=self.submit(n,road_layer="STREETS",roads_complete="true")
            self.assertEqual(r.status_code,200,r.text[:150])
            data=r.json()
            rows=data["analysis"]["results"]
            self.assertEqual([v["status"] for v in rows],["needs_review","needs_review","pass","fail"])
            self.assertAlmostEqual(rows[3]["excess_m2"],1)
            self.assertEqual(data["analysis"]["counts"],{"needs_review":2,"pass":1,"fail":1})
            last={v["id"]:v for v in data["review"]["checks"]["rows"][-1]}
            self.assertEqual([last[f"RYD-{i:04}"]["state"] for i in range(n,n+4)],
                             ["fail","pass","pass","fail"])
            self.assertAlmostEqual(last[f"RYD-{n:04}"]["deviation"],1)

    def test_numeric_boundary(self):
        from parcel_engine import compare
        from math import nextafter, inf
        for key in ("RYD-0980","RYD-0985"):
            rule=CATALOG[key]
            for b in rule["target"]:
                self.assertEqual(compare(rule,b),"pass")
                for direction in (-inf,inf):
                    self.assertEqual(compare(rule,nextafter(b,direction)),"verify")

    def test_range_does_not_override_missing_scope(self):
        data=self.submit(parcel_confirmed="false").json()
        self.assertEqual(data["analysis"]["counts"]["needs_review"],2)
        self.assertEqual(data["review"]["checks"]["summary"]["decided"],0)

    def test_precision_gate_preserves_summary(self):
        import tempfile, ezdxf
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"precision.dxf"
            path.write_bytes(self.api.dxf)
            doc=ezdxf.readfile(path)
            height=(RULES["RYD-0980"]["maximum"]+1e-9)/30
            doc.modelspace().add_lwpolyline([(100,0),(130,0),(130,height),(100,height)],
                                            close=True,dxfattribs={"layer":"PARCEL"})
            doc.saveas(path)
            self.api.dxf=path.read_bytes()
        d=self.submit().json()
        self.assertEqual(d["analysis"]["results"][-1]["reason"],"area_precision")
        self.assertEqual(d["analysis"]["counts"]["needs_review"],1)
        self.assertEqual(d["review"]["checks"]["by_rule"]["RYD-0980"]["counts"]["verify"],1)
