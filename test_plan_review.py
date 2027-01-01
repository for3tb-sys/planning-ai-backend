import unittest
from unittest.mock import patch
from pathlib import Path
from fastapi import HTTPException
from plan_review import resolve_rule, layer_kind, RULES


class CatalogTests(unittest.TestCase):
    def test_rules(self):
        self.assertEqual(len(RULES),12)
        self.assertEqual(sum(not r["review"] for r in RULES.values()),10)
        for key,rule in RULES.items():
            if not rule["review"]:
                self.assertEqual(resolve_rule(key,True,rule["minimum"],key)["page"],rule["page"])
        for code,n,scope in [("RYD-0980",300,True),("RYD-0985",400,True),
                             ("RYD-1016",130,True),("RYD-0975",300,True),("RYD-0975",1000,False)]:
            with self.assertRaises(HTTPException):
                resolve_rule(code,scope,n,code)

    def test_layers(self):
        for layer,kind in [("حدود المخطط","site"),("حدود_القطع","parcel"),("Roads","road"),
                           ("مباني","building"),("حدائق","park"),("بلوك","block"),("A1","unknown")]:
            self.assertEqual(layer_kind(layer),kind)


class ReviewApiTests(unittest.TestCase):
    def setUp(self):
        import test_api
        self.api=test_api.ApiTests()
        self.api.setUp()
        self.addCleanup(self.api.doCleanups)
        self.api.data.update(review_v2="true",profile="RYD-1010",scope_confirmed="true",
                             rule_reference="RYD-1010",parcel_confirmed="true")

    def test_api(self):
        result=self.api.post().json()
        self.assertEqual(result["review"]["rule"]["page"],93)
        self.assertEqual(result["review"]["unit_hint"],1)
        self.assertEqual(len(result["review"]["rings"]),2)
        self.assertEqual(result["review"]["gaps"]["count"],0)
        self.assertEqual(result["analysis"]["counts"]["pass"],1)
        self.api.data.update(min_area_m2="300")
        self.assertEqual(self.api.post().status_code,422)

    def test_missing_confirmation(self):
        self.api.data.update(parcel_confirmed="false")
        self.assertEqual(self.api.post().json()["analysis"]["counts"]["needs_review"],2)

    def test_dwg_source_unit_overrides_conversion(self):
        def convert(args,**kw):
            out=Path(args[args.index("-o")+1])
            if args[0].endswith("dwgread"):
                out.write_text('{"HEADER":{"INSUNITS":4}}')
            else:
                out.write_bytes(self.api.dxf)
        with patch("cad_import.shutil.which",side_effect=lambda name:name),patch("cad_import.subprocess.run",side_effect=convert):
            r=self.api.post("test.dwg",b"synthetic")
            self.assertEqual(r.status_code,422)
            self.assertEqual(r.json()["detail"]["code"],"unit_conflict")

    def test_unknown_units(self):
        import tempfile,ezdxf
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"case.dxf"
            p.write_bytes(self.api.dxf)
            doc=ezdxf.readfile(p)
            doc.units=0
            doc.saveas(p)
            r=self.api.post(payload=p.read_bytes()).json()
            self.assertIsNone(r["review"]["unit_hint"])
            self.assertEqual(r["analysis"]["counts"]["needs_review"],2)

    def test_enclosed_void(self):
        import tempfile,ezdxf
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"case.dxf"
            doc=ezdxf.new(units=6)
            doc.layers.new("PARCEL")
            for a,b,c,e in [(0,0,30,10),(0,20,30,30),(0,10,10,20),(20,10,30,20)]:
                doc.modelspace().add_lwpolyline([(a,b),(c,b),(c,e),(a,e)],close=True,dxfattribs={"layer":"PARCEL"})
            doc.saveas(p)
            result=self.api.post(payload=p.read_bytes()).json()
            self.assertEqual(result["review"]["gaps"],{"count":1,"area_m2":100})

    def test_dxf_context(self):
        import tempfile,ezdxf
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"context.dxf"
            p.write_bytes(self.api.dxf)
            doc=ezdxf.readfile(p)
            for name,pts in [("SITE",[(-1,-2),(35,-2),(35,25),(-1,25)]),
                             ("ROADS",[(0,-2),(20,-2),(20,0),(0,0)])]:
                doc.layers.new(name)
                doc.modelspace().add_lwpolyline(pts,close=True,dxfattribs={"layer":name})
            doc.saveas(p)
            self.api.data.update(site_layer="SITE",road_layer="ROADS")
            r=self.api.post(payload=p.read_bytes()).json()
            rows=r["review"]["context"]["rows"]
            self.assertEqual(rows[0]["road_contact"],20)
            self.assertEqual(rows[1]["outside"],100)
            self.assertEqual(r["analysis"]["results"][1]["status"],"needs_review")
            self.api.data.update(road_layer="OTHER")
            r=self.api.post(payload=p.read_bytes()).json()
            self.assertEqual(r["analysis"]["counts"]["needs_review"],2)
            self.api.data.update(road_layer="PARCEL")
            self.assertEqual(self.api.post(payload=p.read_bytes()).status_code,422)

    def test_curves_and_insert_preview_only(self):
        import tempfile,ezdxf
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"case.dxf"
            p.write_bytes(self.api.dxf)
            doc=ezdxf.readfile(p)
            doc.modelspace().add_circle((10,10),5,dxfattribs={"layer":"PARCEL"})
            doc.blocks.new("TESTBLOCK").add_line((0,0),(4,4))
            doc.modelspace().add_blockref("TESTBLOCK",(2,3),dxfattribs={"layer":"PARCEL"})
            doc.saveas(p)
            r=self.api.post(payload=p.read_bytes()).json()
            self.assertEqual(len(r["review"]["auxiliary"]["paths"]),2)
            self.assertEqual(len(r["analysis"]["results"]),2)
