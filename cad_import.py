from dwg_objects import NON_PLAN, check_scale, recover
import shutil
from geometry_review import GeometryReview
import subprocess
import tempfile
from pathlib import Path
from fastapi import APIRouter, UploadFile, File, Form, HTTPException
from smart_plan import PlanRequest, analyze

router = APIRouter(prefix="/smart-plan")

def extract_dxf(path, layer, scale, names=None, verify_units=True, review=None):
    import ezdxf
    doc = ezdxf.readfile(path)
    if verify_units:
        check_scale(doc.header.get('$INSUNITS',0), scale)
    features = []
    skipped = 0
    review = review or GeometryReview()
    if layer in doc.layers:
        selected = doc.layers.get(layer)
        if selected.is_off() or selected.is_frozen():
            raise HTTPException(422, {"code":"hidden_layer"})
    hidden_layers={item.dxf.name.casefold() for item in doc.layers if item.is_off() or item.is_frozen()}
    for entity in doc.modelspace():
        kind = entity.dxftype()
        current = entity.dxf.layer
        if current.casefold() in hidden_layers:
            continue
        if current != layer and names is None:
            continue
        if entity.dxf.get("invisible",0):
            if current==layer:
                review.excluded["hidden"]+=1
                skipped += int(kind in ("POLYLINE","LWPOLYLINE"))
            continue
        if kind not in ("LWPOLYLINE","POLYLINE"):
            if current==layer:
                if kind=="LINE":
                    review.line(tuple(entity.dxf.start),tuple(entity.dxf.end))
                elif kind in ("ARC","CIRCLE","SPLINE","ELLIPSE","INSERT","HATCH"):
                    review.excluded[kind]+=1
            continue
        legacy=kind=="POLYLINE"
        reason=None
        if (legacy and not entity.is_2d_polyline) or not entity.dxf.extrusion.isclose((0,0,1)):
            reason="nonplanar"
        elif not (entity.is_closed if legacy else entity.closed):
            reason="open"
        elif legacy and entity.dxf.flags & 6:
            reason="curved"
        elif entity.has_arc:
            reason="curved"
        elif len(entity)<3:
            reason="short"
        elif len(entity)>500:
            reason="oversized"
        if reason:
            if current==layer:
                skipped+=1
                review.excluded[reason]+=1
            continue
        if names is not None:
            names.add(current)
        if current!=layer:
            continue
        points=entity.points() if legacy else entity.get_points("xy")
        ring=[[float(pt[0])*scale,float(pt[1])*scale] for pt in points]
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
                if target.stat().st_size>128*1024*1024:
                    raise HTTPException(413,"Converted DXF exceeds processing limit")
            except subprocess.TimeoutExpired:
                raise HTTPException(504,"DWG conversion timed out")
            except (subprocess.SubprocessError,OSError):
                raise HTTPException(422,"DWG conversion failed")
        try:
            review=GeometryReview()
            features, skipped = extract_dxf(target,parcel_layer,meters_per_unit,names,suffix==".dxf",review)
            if suffix==".dwg" and not features:
                review=GeometryReview()
                features, skipped = recover(source,parcel_layer,meters_per_unit,names,review)
                reader = "dwgread"
        except subprocess.TimeoutExpired:
            raise HTTPException(504,"DWG recovery timed out")
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(422,"Unable to parse CAD file")
        diagnostics=review.summary(meters_per_unit)
        if not features:
            raise HTTPException(422,{"code":"no_supported_boundaries","geometry_review":diagnostics,"layers":sorted(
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
        return {"reader":reader,"geometry_review":diagnostics,"selected_layer":parcel_layer,"skipped_polylines":skipped,
                "coverage":"Closed straight model-space polylines only; LINE diagnostics separate; user-confirmed units; no block expansion or arc approximation",
                "analysis":result}

