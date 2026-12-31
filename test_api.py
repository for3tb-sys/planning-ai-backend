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
