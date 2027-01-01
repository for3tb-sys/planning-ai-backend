import csv
import io
import unittest


class SheetTests(unittest.TestCase):
    def setUp(self):
        import test_api
        self.api = test_api.ApiTests()
        self.api.setUp()
        self.addCleanup(self.api.doCleanups)
        self.api.data.update(profile="RYD-1010",scope_confirmed="true",rule_reference="RYD-1010",
                             parcel_confirmed="true",export_sheet="true",rule_matrix="2")

    def template(self):
        return list(csv.DictReader(io.StringIO(self.api.post().json()["review"]["parcel_sheet"])))

    def send(self,rows,**kw):
        s=io.StringIO()
        writer=csv.DictWriter(s,fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
        return self.api.post(data=dict(self.api.data,parcel_sheet=s.getvalue(),**kw))

    def test_blank_roundtrip(self):
        result=self.api.post().json()["review"]
        rows=self.template()
        self.assertEqual(len(rows),2)
        self.assertEqual(len({r["parcel_key"] for r in rows}),2)
        self.assertEqual(result["checks"],self.send(rows).json()["review"]["checks"])

    def test_local_and_reordered(self):
        rows=self.template()
        rows[1].update(units="٣",partition="1",subdivision="0")
        d=self.send(rows[::-1]).json()["review"]["checks"]
        self.assertEqual(d["by_rule"]["RYD-1012"]["counts"]["missing"],1)
        checks={v["id"]:v for v in d["rows"][1]}
        self.assertEqual([checks[f"RYD-{i}"]["state"] for i in (1012,1013,1014)],["pass","pass","fail"])
        self.assertEqual(checks["RYD-1012"]["declaration_source"],"sheet")
        self.assertEqual(checks["RYD-1010"]["state"],"fail")

    def test_stale_or_duplicate(self):
        rows=self.template()
        rows[0]["units"]="3"
        self.assertEqual(self.send([rows[0],rows[0]]).status_code,422)
        self.assertEqual(self.send(rows,profile="RYD-1028",rule_reference="RYD-1028").status_code,422)
        rows[0]["parcel_key"]=rows[1]["parcel_key"]
        self.assertEqual(self.send(rows[:1]).status_code,422)

    def test_no_geometry_override(self):
        rows=self.template()
        rows[0]["area_m2"]="9999"
        self.assertEqual(self.send(rows).status_code,422)

    def test_no_scope_bypass(self):
        rows=self.template()
        rows[0]["units"]="3"
        self.assertEqual(self.send(rows,parcel_confirmed="false").status_code,422)

    def test_reject_invalid_fields(self):
        rows=self.template()
        for x in ("=1+2","0","2;partition=0","3.4"):
            rows[0]["units"]=x
            self.assertEqual(self.send(rows).status_code,422)

    def test_conflict(self):
        from pathlib import Path
        import ezdxf,tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"fixture.dxf"
            path.write_bytes(self.api.dxf)
            doc=ezdxf.readfile(path)
            doc.layers.new("MASAR_FACTS")
            doc.modelspace().add_text("units=3",dxfattribs={"layer":"MASAR_FACTS","insert":(5,5)})
            doc.saveas(path)
            self.api.dxf=path.read_bytes()
        rows=self.template()
        for value,state in (("1","verify"),("3","pass")):
            rows[0].update(units=value,partition="0")
            d=self.send(rows).json()["review"]["checks"]
            checks={v["id"]:v for v in d["rows"][0]}
            self.assertEqual(checks["RYD-1012"]["state"],state)
            self.assertEqual(checks["RYD-1012"]["declaration_source"],"cad_and_sheet")
            self.assertTrue(checks["RYD-1012"]["handles"])
            self.assertEqual(checks["RYD-1014"]["state"],"pass")

    def test_readonly_identifiers(self):
        rows=self.template()
        self.assertTrue(rows[0]["boundary_handle"].startswith("H-"))
        self.assertEqual(rows[0]["area_m2"],"m2:400.000000")
        rows[0]["boundary_handle"]=rows[1]["boundary_handle"]
        self.assertEqual(self.send(rows).status_code,422)

    def test_file_revision(self):
        rows=self.template()
        self.api.dxf += b"\n"
        rows[0]["units"]="3"
        result=self.send(rows)
        self.assertEqual(result.status_code,422)
        self.assertEqual(result.json()["detail"]["code"],"invalid_parcel_sheet_or_scope")

    def test_sheet_needs_profile(self):
        data=dict(self.api.data,profile="")
        self.assertEqual(self.api.post(data=data).status_code,422)
