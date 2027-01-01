import shutil
import subprocess
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import ezdxf
from fastapi.testclient import TestClient
from main import app

class ApiTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.env = patch.dict(os.environ, {"MASAR_ACCESS_TOKEN":"synthetic-test-token"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.headers = {"Authorization":"Bearer synthetic-test-token"}
        self.data = {"parcel_layer":"PARCEL","meters_per_unit":"1","min_area_m2":"400","rule_reference":"Illustrative test"}
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "synthetic.dxf"
            doc = ezdxf.new("R2000")
            doc.layers.new("PARCEL")
            m = doc.modelspace()
            m.add_lwpolyline([(0,0),(20,0),(20,20),(0,20)], close=True, dxfattribs={"layer":"PARCEL"})
            m.add_lwpolyline([(30,0),(40,0),(40,20),(30,20)], close=True, dxfattribs={"layer":"PARCEL"})
            m.add_lwpolyline([(0,0),(1,1)],dxfattribs={"layer":"PARCEL"})
            doc.saveas(p)
            self.dxf = p.read_bytes()

    def post(self, name="synthetic.dxf", payload=None, headers=None, data=None):
        return self.client.post("/smart-plan/import-cad", headers=self.headers if headers is None else headers,
            files={"file":(name, self.dxf if payload is None else payload, "application/octet-stream")},
            data=self.data if data is None else data)

    def test_auth_and_api(self):
        self.assertEqual(self.post(headers={}).status_code,401)
        self.assertEqual(self.post(headers={"Authorization":"Bearer wrong"}).status_code,401)
        with patch.dict(os.environ,{"MASAR_ACCESS_TOKEN":""}):
            self.assertEqual(self.post().status_code,503)
        response=self.post()
        self.assertEqual(response.status_code,200,response.text)
        result=response.json()
        self.assertEqual(result["analysis"]["counts"],{"pass":1,"fail":1,"needs_review":0})
        self.assertEqual([x["area_m2"] for x in result["analysis"]["results"]],[400.0,200.0])
        self.assertEqual(result["skipped_polylines"],1)

    def test_bad_upload(self):
        self.assertEqual(self.post("x.pdf").status_code,415)
        self.assertEqual(self.post(payload=b"not a cad file").status_code,422)
        self.assertEqual(self.post(data={**self.data,"min_area_m2":"1000000001"}).status_code,422)
        self.assertEqual(self.post(data={**self.data,"parcel_layer":"WRONG"}).status_code,422)

    def test_real_dwg_conversion(self):
        encoder, decoder = shutil.which("dxf2dwg"), shutil.which("dwg2dxf")
        if not encoder or not decoder:
            if os.getenv("REQUIRE_LIBREDWG") == "1":
                self.fail("Both LibreDWG binaries must exist in the Docker image")
            self.skipTest("LibreDWG not available in this local environment")
        with tempfile.TemporaryDirectory() as d:
            source = Path(d) / "synthetic.dxf"
            target = Path(d) / "synthetic.dwg"
            source.write_bytes(self.dxf)
            subprocess.run([encoder, "--as", "r2000", "-o", str(target), str(source)], check=True,
                timeout=60, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            response = self.post("synthetic.dwg", target.read_bytes())
            self.assertEqual(response.status_code, 200, response.text)
            result = response.json()["analysis"]
            self.assertEqual(result["counts"], {"pass":1,"fail":1,"needs_review":0})
            self.assertEqual([x["area_m2"] for x in result["results"]], [400.0, 200.0])

    def test_cors(self):
        h={"Origin":"http://localhost:8080","Access-Control-Request-Method":"POST",
           "Access-Control-Request-Headers":"authorization"}
        good=self.client.options("/smart-plan/import-cad",headers=h)
        self.assertEqual(good.status_code,200)
        self.assertEqual(good.headers["access-control-allow-origin"],h["Origin"])
        bad=self.client.options("/smart-plan/import-cad",headers={**h,"Origin":"https://untrusted.invalid"})
        self.assertEqual(bad.status_code,400)
        self.assertNotIn("access-control-allow-origin",bad.headers)


    def test_blank_metadata(self):
        for key in ("parcel_layer","rule_reference"):
            response=self.post(data={**self.data,key:"   "})
            self.assertEqual(response.status_code,422)
            self.assertIn("blank",response.json()["detail"])

    def test_worker_dispatch(self):
        import inspect
        from cad_import import import_cad
        self.assertFalse(inspect.iscoroutinefunction(import_cad))

    def test_empty_file(self):
        with patch("cad_import.extract_dxf") as parse:
            response=self.post(payload=b"")
            self.assertEqual(response.status_code,422)
            parse.assert_not_called()

    def test_limit_before_geometry_expansion(self):
        with patch("cad_import.analyze") as screen:
            screen.return_value={}
            doc=ezdxf.new()
            for i in range(2001):
                doc.modelspace().add_lwpolyline([(i,0),(i+1,0),(i,1)],close=True,dxfattribs={"layer":"PARCEL"})
            with patch("ezdxf.readfile",return_value=doc):
                response=self.post()
            self.assertEqual(response.status_code,422)
            screen.assert_not_called()

    def fallback(self, **changes):
        import json
        line = dict(entity="LWPOLYLINE",entmode=2,layer=[5,1,7,7],flag=512,
                    points=[[0,0],[20,0],[20,20],[0,20]])
        doc = {"HEADER":{"INSUNITS":6},"OBJECTS":[
            dict(object="LAYER",name="PARCEL",handle=[0,1,7]),
            dict(line,entmode=0),dict(line,entmode=1),dict(line,bulges=[1]),
            dict(line,flag=0),dict(line,**changes)]}
        def convert(args, **kw):
            dest=Path(args[args.index("-o")+1])
            if args[0].endswith("dwgread"):
                dest.write_text(json.dumps(doc))
            else:
                ezdxf.new().saveas(dest)
        with patch("cad_import.shutil.which",side_effect=lambda name:name), patch("cad_import.subprocess.run",side_effect=convert):
            return self.post("case.dwg",b"synthetic")

    def test_empty_conversion_recovery(self):
        r=self.fallback()
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()["analysis"]["counts"],{"pass":1,"fail":0,"needs_review":0})
        self.assertEqual(r.json()["skipped_polylines"],2)
        self.assertEqual(r.json()["reader"],"dwgread")

    def test_no_chord_substitution(self):
        r=self.fallback(bulges=[0,1])
        self.assertEqual(r.status_code,422)
        self.assertEqual(r.json()["detail"]["code"],"no_supported_boundaries")

    def test_wrong_layer_hints(self):
        r=self.post(data={**self.data,"parcel_layer":"WRONG"})
        self.assertEqual(r.status_code,422)
        self.assertEqual(r.json()["detail"]["layers"],["PARCEL"])

    def test_unit_conflict(self):
        self.data["meters_per_unit"]="0.001"
        r=self.fallback()
        self.assertEqual(r.status_code,422)
        self.assertEqual(r.json()["detail"]["code"],"unit_conflict")

    def test_non_plan_layer_requires_review(self):
        r=self.post(data={**self.data,"parcel_layer":"table"})
        self.assertEqual(r.status_code,422)
        self.assertEqual(r.json()["detail"]["code"],"non_plan_layer")

    def test_site_boundary_is_measurement_only(self):
        self.data["parcel_layer"]="Site Poundary Modified"
        features=[{"type":"Feature","geometry":{"type":"Polygon","coordinates":[[[0,0],[20,0],[20,20],[0,20],[0,0]]]}}]
        with patch("cad_import.extract_dxf",return_value=(features,0)):
            result=self.post().json()["analysis"]
        self.assertEqual(result["counts"],{"pass":0,"fail":0,"needs_review":1})
        row=result["results"][0]
        self.assertEqual(row["measured_area_m2"],400)
        self.assertIsNone(row["area_m2"])
        self.assertNotIn("deficit_m2",row)

    def drawing(self, draw):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"fixture.dxf"
            doc=ezdxf.new("R2000")
            doc.layers.new("PARCEL")
            draw(doc.modelspace(),{"layer":"PARCEL"})
            doc.saveas(p)
            return self.post(payload=p.read_bytes())

    def test_legacy_polyline(self):
        r=self.drawing(lambda m,a:m.add_polyline2d([(0,0),(20,0),(20,20),(0,20)],close=True,dxfattribs=a))
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()["analysis"]["results"][0]["area_m2"],400)

    def test_exclusion_breakdown(self):
        def mixed(m,a):
            m.add_lwpolyline([(0,0),(20,0),(20,20)],close=True,dxfattribs=a)
            m.add_lwpolyline([(0,0),(20,0),(20,20)],dxfattribs=a)
            m.add_lwpolyline([(0,0,1),(20,0,0),(20,20,0)],format="xyb",close=True,dxfattribs=a)
            m.add_arc((0,0),3,0,90,dxfattribs=a)
            m.add_circle((3,3),2,dxfattribs={"layer":"OTHER"})
        r=self.drawing(mixed).json()
        self.assertEqual(r["geometry_review"]["excluded"],{"open":1,"curved":1,"ARC":1})
        self.assertEqual(r["skipped_polylines"],2)

    def test_nonplanar_legacy(self):
        def draw(m,a):
            m.add_polyline3d([(0,0,0),(20,0,1),(20,20,0)],close=True,dxfattribs=a)
        r=self.drawing(draw)
        self.assertEqual(r.status_code,422)
        self.assertEqual(r.json()["detail"]["geometry_review"]["excluded"]["nonplanar"],1)

    @staticmethod
    def square_lines(m,a):
        pts=[(0,0),(20,0),(20,20),(0,20),(0,0)]
        for p,q in zip(pts,pts[1:]):
            m.add_line(p,q,dxfattribs=a)

    def test_lines_only(self):
        r=self.drawing(self.square_lines)
        self.assertEqual(r.status_code,422)
        self.assertEqual(r.json()["detail"]["geometry_review"]["lines"]["areas_m2"],[400])
        self.assertNotIn("analysis",r.json())

    def test_mixed_line_review(self):
        def draw(m,a):
            self.square_lines(m,a)
            m.add_lwpolyline([(40,0),(60,0),(60,20),(40,20)],close=True,dxfattribs=a)
        r=self.drawing(draw).json()
        self.assertEqual(r["analysis"]["counts"]["pass"],1)
        self.assertEqual(r["geometry_review"]["line_count"],4)
        self.assertEqual(r["geometry_review"]["lines"]["status"],"needs_review")

    def test_dwg_line_review(self):
        import json
        def convert(args,**kw):
            target=Path(args[args.index("-o")+1])
            if args[0].endswith("dwgread"):
                rows=[dict(object="LAYER",name="PARCEL",handle=[0,1,7])]
                for i,j in [([0,0],[10,0]),([10,0],[0,10]),([0,10],[0,0])]:
                    rows.append(dict(entity="LINE",entmode=2,layer=[5,1,7,7],start=i,end=j))
                target.write_text(json.dumps({"HEADER":{"INSUNITS":6},"OBJECTS":rows}))
            else:
                ezdxf.new().saveas(target)
        with patch("cad_import.shutil.which",side_effect=lambda name:name), patch("cad_import.subprocess.run",side_effect=convert):
            result=self.post("fixture.dwg",b"fixture")
        self.assertEqual(result.json()["detail"]["geometry_review"]["lines"]["areas_m2"],[50])

    def test_disabled_layer(self):
        def draw(m,a):
            m.doc.layers.get("PARCEL").off()
            m.add_lwpolyline([(0,0),(20,0),(20,20)],close=True,dxfattribs=a)
        r=self.drawing(draw)
        self.assertEqual(r.status_code,422)
        self.assertEqual(r.json()["detail"]["code"],"hidden_layer")

    def test_invisible_entity(self):
        def draw(m,a):
            m.add_lwpolyline([(0,0),(20,0),(20,20)],close=True,dxfattribs={**a,"invisible":1})
        r=self.drawing(draw)
        self.assertEqual(r.status_code,422)
        self.assertEqual(r.json()["detail"]["geometry_review"]["excluded"]["hidden"],1)

    def test_conversion_timeout(self):
        with patch("cad_import.shutil.which",return_value="dwg2dxf"), patch("cad_import.subprocess.run",side_effect=subprocess.TimeoutExpired("dwg2dxf",60)):
            r=self.post("case.dwg",b"fixture")
        self.assertEqual(r.status_code,504)

    def test_dxf_output_ceiling(self):
        def convert(args, **kw):
            with open(args[args.index("-o")+1],"wb") as f:
                f.truncate(128*1024*1024+1)
        with patch("cad_import.shutil.which",return_value="dwg2dxf"),patch("cad_import.subprocess.run",side_effect=convert),patch("cad_import.extract_dxf",return_value=([],0)) as parse:
            r=self.post("case.dwg",b"fixture")
        self.assertEqual(r.status_code,413)
        parse.assert_not_called()

    def test_line_review_budget(self):
        from geometry_review import GeometryReview
        d=GeometryReview()
        for i in range(20001):
            d.line([i,0],[i+1,0])
        self.assertEqual(len(d.segments),20000)
        self.assertEqual(d.summary(1)["line_error"],"line_limit")

    def test_no_hidden_suggestions(self):
        def draw(m,a):
            m.doc.layers.add("HIDDEN").freeze()
            m.add_lwpolyline([(0,0),(20,0),(20,20)],close=True,dxfattribs={"layer":"HIDDEN"})
        self.assertEqual(self.drawing(draw).json()["detail"]["layers"],[])
