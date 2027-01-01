import csv
from parcel_engine import evaluate, parcel_declarations
from plan_review import spatial_context, gate_context, layer_kind, resolve_rule, finish_review
from dwg_objects import METERS, read_original_units
from site_review import apply_site_review
from dwg_objects import NON_PLAN, check_scale, recover
import shutil
from geometry_review import GeometryReview, auxiliary_paths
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
        unit_code=doc.header.get('$INSUNITS',0)
        check_scale(unit_code,scale)
        if review is not None:
            review.unit=METERS.get(unit_code)
            if getattr(review,"references",False):
                review.doc=doc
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
                if (reason=="open" and getattr(review,"extended",False) and not entity.has_arc
                        and not (legacy and entity.dxf.flags & 6) and 2<=len(entity)<=500
                        and (not entity.dxf.elevation if not legacy else tuple(entity.dxf.elevation)==(0,0,0))):
                    vertices=list(entity.points() if legacy else entity.get_points("xy"))
                    for a,b in zip(vertices,vertices[1:]):
                        review.line(tuple(a),tuple(b))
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
        feature = {"type":"Feature","geometry":{"type":"Polygon","coordinates":[ring]}}
        if verify_units and getattr(review, "references", False):
            feature["dxf_handle"] = entity.dxf.handle
        features.append(feature)
    return features, skipped

@router.post("/import-cad")
# FastAPI runs sync handlers on worker threads so conversion does not block the event loop.
def import_cad(file: UploadFile = File(...), parcel_layer: str = Form(..., min_length=1, max_length=255),
                     meters_per_unit: float = Form(..., gt=0, le=1000),
                     min_area_m2: float = Form(..., gt=0, le=1e9),
                     rule_reference: str = Form(..., min_length=1, max_length=500),
                     review_v2: bool = Form(False), profile: str = Form("",max_length=32),
                     scope_confirmed: bool = Form(False), parcel_confirmed: bool = Form(False),
                     site_layer: str = Form("",max_length=255), road_layer: str = Form("",max_length=255),
                     roads_complete: bool = Form(False), per_unit: bool = Form(False),
                     max_area_m2: float | None = Form(None, gt=0, le=1e9),
                     range_confirmed: bool = Form(False),
                     export_sheet: bool = Form(False),
                     parcel_sheet: str = Form("",max_length=750000),
                     rule_matrix: str = Form("1",max_length=8)):
    rule=resolve_rule(profile,scope_confirmed,min_area_m2,rule_reference,per_unit=per_unit,
                      maximum=max_area_m2,range_confirmed=range_confirmed)
    if (export_sheet or parcel_sheet) and not rule:
        raise HTTPException(422, {"code":"sheet_requires_profile"})
    review_v2=review_v2 or bool(rule)
    kind=layer_kind(parcel_layer)
    if not parcel_layer.strip() or not rule_reference.strip():
        raise HTTPException(422,"Layer and rule reference cannot be blank")
    if parcel_layer.strip().casefold() in NON_PLAN:
        raise HTTPException(422, {'code':'non_plan_layer'})
    suffix = Path(file.filename or "").suffix.lower()
    refs=(site_layer.strip(),road_layer.strip())
    fields=[s.casefold() for s in (parcel_layer.strip(),*refs) if s]
    if (rule_matrix=="2" and "masar_inner" in fields) or any(refs) and (not review_v2 or suffix!=".dxf" or len(fields)!=len(set(fields))):
        raise HTTPException(422, {"code":"reference_layers"})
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
            review.extended=review_v2
            review.references=review_v2 and suffix==".dxf"
            features, skipped = extract_dxf(target,parcel_layer,meters_per_unit,names,suffix==".dxf",review)
            if suffix==".dwg" and not features:
                review=GeometryReview()
                features, skipped = recover(source,parcel_layer,meters_per_unit,names,review)
                reader = "dwgread"
            elif review_v2 and suffix==".dwg":
                review.unit=read_original_units(source,meters_per_unit)
        except subprocess.TimeoutExpired:
            raise HTTPException(504,"DWG recovery timed out")
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(422,"Unable to parse CAD file")
        diagnostics=review.summary(meters_per_unit)
        if review_v2 and not getattr(review,"unit",None) and diagnostics.get("lines"):
            diagnostics["lines"]["areas_m2"]=[]
        if not features:
            raise HTTPException(422,{"code":"no_supported_boundaries","geometry_review":diagnostics,"layers":sorted(
                n for n in names if n.strip().casefold() not in NON_PLAN and len(n)<=255)[:30]})
        result = analyze(PlanRequest(geojson={"type":"FeatureCollection","features":features},
                         coordinate_unit="m",min_area_m2=min_area_m2,rule_reference=rule_reference))
        apply_site_review(parcel_layer, result)
        original_rows=[dict(row) for row in result["results"]] if rule else []
        extra={}
        if review_v2:
            extra["review"]=finish_review(features,result,kind,getattr(review,"unit",None),rule,parcel_confirmed)
            if suffix==".dxf" and review.unit and any(review.excluded[k] for k in ("ARC","CIRCLE","INSERT","curved")):
                extra["review"]["auxiliary"]=auxiliary_paths(review.doc,parcel_layer,meters_per_unit)
            if any(refs):
                ctx=spatial_context(review.doc,refs,meters_per_unit,features,result,extra["review"])
                gate_context(result,ctx)
                extra["review"]["context"]=ctx
            if rule:
                review_data=extra["review"]
                # A missing road contact must not erase independent area evidence.
                if suffix == ".dxf":
                    for row, feature in zip(original_rows, features, strict=True):
                        row["dxf_handle"] = feature.get("dxf_handle")
                original={**result, "results":original_rows}
                external = {}
                if export_sheet or parcel_sheet:
                    try:
                        template, external = parcel_declarations(
                            data, parcel_layer, review_data, original, parcel_sheet, rule_matrix=="2")
                    except (ValueError,csv.Error):
                        raise HTTPException(422, {"code":"invalid_parcel_sheet_or_scope"}) from None
                    if export_sheet:
                        review_data["parcel_sheet"] = template
                review_data["checks"]=evaluate(original,review_data,getattr(review,"doc",None),
                                               meters_per_unit,bool(refs[1] and roads_complete),
                                               rule_matrix=="2",external=external)
                if rule.get("range_confirmed"):
                    # Preserve geometry gates and never show a minimum-only pass above the cap.
                    result["max_area_m2"] = rule["maximum"]
                    result["scope"] = "Preliminary parcel area range, both bounds confirmed"
                    for row, checks in zip(result["results"],review_data["checks"]["rows"],strict=True):
                        if row["status"] == "needs_review":
                            continue
                        check = next(x for x in checks if x["id"] == profile)
                        if check["state"] not in ("pass","fail"):
                            row.update(status="needs_review",reason=check["reason"] or "range_unresolved")
                            row.pop("deficit_m2",None)
                            continue
                        row.update(status=check["state"],excess_m2=max(0,row["area_m2"]-rule["maximum"]))
                    result["counts"] = {s:sum(r["status"]==s for r in result["results"])
                                        for s in ("pass","fail","needs_review")}
                if rule.get("per_unit"):
                    # The legacy summary compares whole parcels. Never expose that verdict
                    # for a per-unit limit, even when the allocation check passes.
                    result["scope"] = "Parcel measurements only. See review.checks for unit decisions."
                    result.pop("min_area_m2", None)
                    for row in result["results"]:
                        row.pop("deficit_m2", None)
                        if row["status"] != "needs_review":
                            row.update(status="needs_review", reason="per_unit_scope")
                    result["counts"] = {"pass": 0, "fail": 0, "needs_review": len(original_rows)}
        return {**extra,"reader":reader,"geometry_review":diagnostics,"selected_layer":parcel_layer,"skipped_polylines":skipped,
                "coverage":"Closed straight model-space polylines only; LINE diagnostics separate; user-confirmed units; no block expansion or arc approximation",
                "analysis":result}
