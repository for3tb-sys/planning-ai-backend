import tempfile
import unittest
from pathlib import Path
import ezdxf
from cad_import import extract_dxf
from smart_plan import PlanRequest, analyze

class CadTests(unittest.TestCase):
    def test_parcels(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)/"test.dxf"
            doc = ezdxf.new()
            doc.layers.new("PARCEL")
            m = doc.modelspace()
            m.add_lwpolyline([(0,0),(20,0),(20,20),(0,20)],close=True,dxfattribs={"layer":"PARCEL"})
            m.add_lwpolyline([(0,0),(10,0),(10,20),(0,20)],close=True,dxfattribs={"layer":"PARCEL"})
            m.add_lwpolyline([(0,0),(1,1)],dxfattribs={"layer":"PARCEL"})
            doc.saveas(p)
            features, skipped = extract_dxf(p,"PARCEL",1)
            self.assertEqual(skipped,1)
            result = analyze(PlanRequest(geojson={"type":"FeatureCollection","features":features},coordinate_unit="m",min_area_m2=400,rule_reference="Synthetic"))
            self.assertEqual(result["results"][0]["issues"],["contains"])
            self.assertEqual(result["counts"],{"pass":0,"fail":0,"needs_review":2})

