"""Deterministic preliminary parcel area screening, independent of AI."""
import math
import linework
from shapely.errors import GEOSException
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from typing import Literal

router = APIRouter(prefix="/smart-plan", tags=["Smart Plan"])

class PlanRequest(BaseModel):
    geojson: dict
    coordinate_unit: Literal["m"]
    min_area_m2: float = Field(gt=0, le=1e9, strict=True)
    rule_reference: str = Field(min_length=1, max_length=500, pattern=r"\S")

@router.post("/analyze")
def analyze(request: PlanRequest):
    # Input must be explicitly converted to a local projected metric CRS.
    data = request.geojson
    features = data.get("features")
    if data.get("type") != "FeatureCollection" or not isinstance(features, list) or not 1 <= len(features) <= 2000:
        raise HTTPException(422, "Expected 1–2000 features in a FeatureCollection")
    results = []
    valid = {}
    for index, feature in enumerate(features):
        row = {"feature_index": index, "status": "needs_review", "area_m2": None}
        try:
            if not isinstance(feature, dict) or feature.get("type") != "Feature":
                raise ValueError("Expected GeoJSON Feature")
            geometry = feature["geometry"]
            if geometry["type"] != "Polygon":
                raise ValueError("Only Polygon is supported")
            rings = geometry["coordinates"]
            if len(rings) != 1:
                raise ValueError("Holes require advanced geometry validation")
            ring = rings[0]
            if not 4 <= len(ring) <= 500 or ring[0] != ring[-1]:
                raise ValueError("Invalid or oversized closed ring")
            if not isinstance(ring, list) or not all(
                isinstance(p, list) and len(p) == 2 and all(type(v) in (int, float) for v in p)
                for p in ring
            ):
                raise ValueError("Expected numeric XY pairs")
            points = [(float(x), float(y)) for x,y in ring]
            if len(set(points[:-1])) != len(points)-1:
                raise ValueError("Repeated parcel vertex")
            if not all(math.isfinite(v) and abs(v) <= 1e8 for p in points for v in p):
                raise ValueError("Invalid coordinates")
            # Reject self-intersections, repeated vertices and degenerate edges.
            from shapely.geometry import Polygon
            polygon = Polygon(points)
            if not polygon.is_valid or polygon.area <= 0:
                raise ValueError("Invalid polygon topology")
            valid[index] = points
            area = polygon.area
            row.update(area_m2=area, status="pass" if area >= request.min_area_m2 else "fail",
                       deficit_m2=max(0, request.min_area_m2-area))
        except (ValueError, TypeError, KeyError, IndexError, OverflowError) as exc:
            row["reason"] = str(exc)
        results.append(row)
    relationships = apply_spatial_review(results, valid)
    return {"scope": "preliminary area and boundary screening; user-supplied rule and metric coordinates",
            "relationships": relationships,
            "rule_reference": request.rule_reference, "min_area_m2": request.min_area_m2,
            "counts": {s: sum(r["status"] == s for r in results) for s in ("pass","fail","needs_review")},
            "results": results}



def apply_spatial_review(results, valid):
    # Preserve input indexes even when earlier features could not be evaluated.
    indexes = list(valid)
    summary = {"complete":True, "shared_edges":[], "point_contacts":[],
               "evaluated_features":indexes}
    if len(indexes)<2:
        return summary
    try:
        report = linework.review_relationships(list(valid.values()))
    except (ValueError, GEOSException, OverflowError):
        for i in indexes:
            results[i] = {"feature_index":i, "status":"needs_review", "area_m2":None,
                          "reason":"Spatial check incomplete"}
        summary["complete"]=False
        return summary
    summary["shared_edges"] = [[indexes[i],indexes[j],length] for i,j,length in report["shared_edges"]]
    summary["point_contacts"] = [[indexes[i],indexes[j]] for i,j in report["point_contacts"]]
    peers = [[] for _ in indexes]
    for i,j,left,right in report["conflicts"]:
        peers[i].append({"feature_index":indexes[j],"kind":left})
        peers[j].append({"feature_index":indexes[i],"kind":right})
    for pos,kinds in enumerate(report["issues"]):
        if not kinds:
            continue
        i=indexes[pos]
        reason = "Duplicate parcel boundary" if "duplicate" in kinds else "Parcel boundary conflict"
        results[i] = {"feature_index":i, "status":"needs_review", "area_m2":None,
                      "reason":reason,"issues":kinds,"conflicts":peers[pos]}
    return summary
