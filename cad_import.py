from dwg_objects import NON_PLAN, check_scale, recover
import shutil
import subprocess
import tempfile
from pathlib import Path
from fastapi import APIRouter, UploadFile, File, Form, HTTPException
from smart_plan import PlanRequest, analyze

router = APIRouter(prefix="/smart-plan")

def extract_dxf(path, layer, scale, names=None, verify_units=True):
    import ezdxf
    doc = ezdxf.readfile(path)
    if verify_units:
        check_scale(doc.header.get('$INSUNITS',0), scale)
    features = []
    skipped = 0
    for entity in doc.modelspace().query("LWPOLYLINE"):
        if names is not None and entity.closed and not entity.has_arc and len(entity)>=3 and entity.dxf.extrusion.isclose((0,0,1)):
            names.add(entity.dxf.layer)
        if entity.dxf.layer != layer:
            continue
        if not entity.closed or entity.has_arc or not entity.dxf.extrusion.isclose((0,0,1)):
            skipped += 1
            continue
        ring = [[float(x)*scale,float(y)*scale] for x,y in entity.get_points("xy")]
        if len(ring) < 3:
            skipped += 1
            continue
        if ring[0] != ring[-1]:
            ring.append(ring[0])
        if len(features) >= 2000:
            raise HTTPException(422,"More than 2000 supported parcels")
        features.append({"type":"Feature","geometry":{"type":"Polygon","coordinates":[ring]}})
    return features, skipped

@router.post("/import-cad")
# FastAPI runs sync handlers on worker threads so conversion does not block the event loop.
def import_cad(file: UploadFile = File(...), parcel_layer: str = Form(..., min_length=1, max_length=255),
                     meters_per_unit: float = Form(..., gt=0, le=1000),
                     min_area_m2: float = Form(..., gt=0, le=1e9),
                     rule_reference: str = Form(..., min_length=1, max_length=500)):
    if not parcel_layer.strip() or not rule_reference.strip():
        raise HTTPException(422,"Layer and rule reference cannot be blank")
    if parcel_layer.strip().casefold() in NON_PLAN:
        raise HTTPException(422, {'code':'non_plan_layer'})
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in (".dwg",".dxf"):
        raise HTTPException(415,"Only DWG and DXF supported")
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory)/("input"+suffix)
        data = file.file.read(25*1024*1024+1)
        if not data:
            raise HTTPException(422,"Empty CAD file")
        if len(data)>25*1024*1024:
            raise HTTPException(413,"Maximum file size 25 MiB")
        source.write_bytes(data)
        target = source
        reader = 'dxf'
        names = set()
        if suffix == ".dwg":
            reader = "dwg2dxf"
            converter = shutil.which("dwg2dxf")
            if not converter:
                raise HTTPException(503,"Local DWG converter is not installed")
            target = Path(directory)/"output.dxf"
            # Entity-only DXF avoids invalid non-geometric DWG tables/objects.
            # Units and layer are confirmed by the user; blocks are not expanded.
            try:
                subprocess.run([converter,"-m","-o",str(target),str(source)],check=True,timeout=60,
                               stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            except (subprocess.SubprocessError,OSError):
                raise HTTPException(422,"DWG conversion failed")
        try:
            features, skipped = extract_dxf(target,parcel_layer,meters_per_unit,names,suffix==".dxf")
            if suffix==".dwg" and not features:
                features, skipped = recover(source,parcel_layer,meters_per_unit,names)
                reader = "dwgread"
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(422,"Unable to parse CAD file")
        if not features:
            raise HTTPException(422,{"code":"no_supported_boundaries","layers":sorted(
                n for n in names if n.strip().casefold() not in NON_PLAN and len(n)<=255)[:30]})
        result = analyze(PlanRequest(geojson={"type":"FeatureCollection","features":features},
                         coordinate_unit="m",min_area_m2=min_area_m2,rule_reference=rule_reference))
        normalized = parcel_layer.casefold().replace("_"," ").replace("-"," ")
        if any(word in normalized for word in ("site boundary","site poundary","site bndy","حدود الموقع")):
            for row in result["results"]:
                if row["area_m2"] is not None:
                    row["measured_area_m2"] = row["area_m2"]
                    row.update(area_m2=None, status="needs_review", reason="Site boundary only")
                    row.pop("deficit_m2",None)
            result["counts"] = {"pass":0,"fail":0,"needs_review":len(result["results"])}
            result["scope"] = "Possible site boundary; measurement only"
        return {"reader":reader,"selected_layer":parcel_layer,"skipped_polylines":skipped,
                "coverage":"Closed straight model-space LWPOLYLINE entities only; user-confirmed units; no block expansion or arc approximation",
                "analysis":result}

