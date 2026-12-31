"""Deterministic preliminary parcel area screening, independent of AI."""
import math
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from typing import Literal

router = APIRouter(prefix="/smart-plan", tags=["Smart Plan"])

class PlanRequest(BaseModel):
    geojson: dict
    coordinate_unit: Literal["m"]
    min_area_m2: float = Field(gt=0, le=1e9)
    rule_reference: str = Field(min_length=1, max_length=500)

@router.post("/analyze")
def analyze(request: PlanRequest):
    # Input must be explicitly converted to a local projected metric CRS.
    data = request.geojson
    features = data.get("features")
    if data.get("type") != "FeatureCollection" or not isinstance(features, list) or not 1 <= len(features) <= 2000:
        raise HTTPException(422, "Expected 1–2000 features in a FeatureCollection")
    results = []
    seen = {}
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
            # Canonical order ignores ring direction and the first vertex.
            key = tuple(polygon.normalize().exterior.coords)
            if key in seen:
                first = seen[key]
                results[first] = {"feature_index": first, "status": "needs_review",
                                  "area_m2": None, "reason": "Duplicate parcel boundary"}
                raise ValueError("Duplicate parcel boundary")
            seen[key] = index
            area = polygon.area
            row.update(area_m2=area, status="pass" if area >= request.min_area_m2 else "fail",
                       deficit_m2=max(0, request.min_area_m2-area))
        except (ValueError, TypeError, KeyError, IndexError, OverflowError) as exc:
            row["reason"] = str(exc)
        results.append(row)
    return {"scope": "area screening only; user-supplied rule and metric coordinates",
            "rule_reference": request.rule_reference, "min_area_m2": request.min_area_m2,
            "counts": {s: sum(r["status"] == s for r in results) for s in ("pass","fail","needs_review")},
            "results": results}

