"""Preliminary checks against a bounded subset of the supplied 2026 edition."""
import json
import re
from pathlib import Path
from fastapi import HTTPException

RULES = json.loads(Path(__file__).with_name("area_rules.json").read_text(encoding="utf8"))


def resolve_rule(code, confirmed, minimum, reference, *, per_unit=False, maximum=None, range_confirmed=False):
    if maximum is not None or range_confirmed:
        from parcel_engine import CATALOG
        area = RULES.get(code)
        item = CATALOG.get(code)
        if (per_unit or not confirmed or not range_confirmed or reference != code
                or code not in ("RYD-0980", "RYD-0985") or not area or not item
                or not area["review"] or item["op"] != "BETWEEN" or "RV-33" not in item["cases"]
                or item["target"] != [minimum, maximum] or item["source"] != area["source"]
                or [area["minimum"], area["maximum"]] != [minimum, maximum]):
            raise HTTPException(422, {"code":"scope_or_rule_conflict"})
        return dict(area, id=code, edition="1.0", year=2026, section=item.get("section","3.2.8"),
                    route="MP", range_confirmed=True, review_case="RV-33")
    if not code and not per_unit:
        return None
    if per_unit and code not in ("RYD-1016", "RYD-1022"):
        raise HTTPException(422, {"code": "scope_or_rule_conflict"})
    if per_unit:
        from parcel_engine import CATALOG
        if code not in CATALOG:
            raise HTTPException(422, {"code": "unit_profile_unavailable"})
        item = CATALOG[code]
        if not confirmed or reference != code or minimum != item["target"]:
            raise HTTPException(422, {"code": "scope_or_rule_conflict"})
        return dict(id=code, edition="1.0", year=2026, route="MP", section=item["section"],
                    source=item["source"], page=item["page"], per_unit=True,
                    minimum_per_unit_m2=minimum,
                    label="T4 الفلل المتلاصقة (تاون هاوس)" if code=="RYD-1016" else "T4 الوحدات المفروزة")
    rule = RULES.get(code)
    if (not confirmed or not rule or rule["review"] or rule["maximum"] is not None
            or rule["minimum"] != minimum or reference != code):
        raise HTTPException(422, {"code": "scope_or_rule_conflict"})
    return dict(rule, id=code, edition="1.0", year=2026, section="3.2.8", route="MP")


def layer_kind(layer):
    name = re.sub(r"[\s_.-]+", "", layer.casefold())
    groups = {
        "site": ("siteboundary","sitepoundary","sitebndy","حدودالموقع","حدودالمخطط","planboundary","plotboundaryoverall"),
        "annotation": ("anno","dimension","opening","أبعاد","ابعاد","تعليق","جدول","legend","titleblock"),
        "road": ("road","street","شوارع","طرق","شارع","طريق"),
        "park": ("parkland","garden","حديقة","حدائق","greenspace"),
        "block": ("block","بلوك"),
        "building": ("building","roof","أسطح","اسطح","مباني","مبنى"),
        "parcel": ("parcel","plot","قطع","قسيمة"),
    }
    for kind, terms in groups.items():
        if any(t in name for t in terms):
            return kind
    return "unknown"


def finish_review(features, analysis, kind, unit, rule, confirmed_parcels):
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    from shapely.errors import GEOSException
    rows=analysis["results"]
    reason = None
    if kind not in ("parcel","unknown") or not confirmed_parcels:
        reason = "Unconfirmed parcel layer"
    if not unit:
        reason = "Unknown drawing unit"
    rings=[]
    valid=set(analysis["relationships"]["evaluated_features"])
    budget=60000
    for i,row in enumerate(rows):
        ring=features[i]["geometry"]["coordinates"][0]
        if i in valid and len(ring)<=budget:
            rings.append(ring)
            budget-=len(ring)
        else:
            rings.append(None)
        if reason and row["status"]!="needs_review":
            row.update(status="needs_review",area_m2=None,reason=reason)
            row.pop("deficit_m2",None)
        if not unit and "measured_area_m2" in row:
            row.pop("measured_area_m2")
            row["reason"]=reason
    analysis["counts"]={k:sum(r["status"]==k for r in rows) for k in ("pass","fail","needs_review")}
    # Interior voids are candidates only. Streets and open spaces can be intentional.
    gaps=None
    if (unit and confirmed_parcels and kind in ("parcel","unknown") and
            analysis["relationships"]["complete"] and all(rings) and
            len(rows)<=500 and not any(r.get("issues") for r in rows)):
        try:
            merged=unary_union([Polygon(r) for r in rings])
            parts=getattr(merged,"geoms",[merged])
            holes=[Polygon(h).area for part in parts for h in part.interiors]
            gaps={"count":len(holes),"area_m2":sum(holes)}
        except (GEOSException,ValueError):
            pass
    return {"version":2,"rule":rule,"kind":kind,"unit_hint":unit,
            "parcel_confirmed":confirmed_parcels,"gaps":gaps,"rings":rings}


def spatial_context(doc, names, scale, features, analysis, review):
    """Explicit, separate DXF reference layers, never inferred from adjacency alone."""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    from shapely.errors import GEOSException
    from parcel_engine import street_edges
    if not any(names):
        return None
    site, roads=names
    if not review["unit_hint"] or not analysis["relationships"]["complete"]:
        return {"status":"incomplete"}
    grouped={name:[] for name in names if name}
    try:
        for name in grouped:
            if name not in doc.layers:
                return {"status":"incomplete"}
            layer=doc.layers.get(name)
            if layer.is_frozen() or layer.is_off():
                return {"status":"incomplete"}
        budget=15000
        for e in doc.modelspace():
            if e.dxf.layer not in grouped or e.dxftype() in ("TEXT","MTEXT","DIMENSION"):
                continue
            if (e.dxftype()!="LWPOLYLINE" or e.has_arc or not e.closed or e.dxf.get("invisible",0)
                    or e.dxf.elevation != 0 or e.has_width
                    or not e.dxf.extrusion.isclose((0,0,1)) or len(e)>500 or len(e)<3):
                return {"status":"incomplete"}
            budget-=len(e)
            if budget<0:
                return {"status":"incomplete"}
            points=[(x*scale,y*scale) for x,y in e.get_points("xy")]
            if not all(abs(v)<=1e8 for p in points for v in p):
                return {"status":"incomplete"}
            poly=Polygon(points)
            if not poly.is_valid or poly.area<=0:
                return {"status":"incomplete"}
            grouped[e.dxf.layer].append(poly)
        if (any(not group for group in grouped.values()) or (site and len(grouped[site])!=1)
                or len(features)>500 or not all(review["rings"])):
            return {"status":"incomplete"}
        boundary=grouped[site][0] if site else None
        streets=unary_union(grouped[roads]) if roads else None
        road_boundary=streets.boundary if roads else None
        results=[]
        for index, ring in enumerate(review["rings"]):
            p=Polygon(ring)
            results.append({
                "feature_index": index,
                **(street_edges(ring,road_boundary) if roads else {}),
                "outside":p.difference(boundary).area if site else None,
                "road_overlap":p.intersection(streets).area if roads else None,
                "road_contact":p.boundary.intersection(streets.boundary).length if roads else None})
        return {"status":"checked","rows":results}
    except (ValueError,GEOSException,OverflowError):
        return {"status":"incomplete"}


def gate_context(analysis,context):
    if not context:
        return
    for i,row in enumerate(analysis["results"]):
        if row["status"]=="needs_review":
            continue
        reason=None
        if context["status"]!="checked":
            reason="Reference layer incomplete"
        else:
            measurements=context["rows"][i]
            if (measurements["outside"] or measurements["road_overlap"] or measurements["road_contact"]==0):
                reason="Reference geometry conflict"
        if reason:
            row.update(status="needs_review",area_m2=None,reason=reason)
            row.pop("deficit_m2",None)
    analysis["counts"]={s:sum(r["status"]==s for r in analysis["results"]) for s in ("pass","fail","needs_review")}
