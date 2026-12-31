"""Preliminary checks against a bounded subset of the supplied 2026 edition."""
import json
import re
from pathlib import Path
from fastapi import HTTPException

RULES = json.loads(Path(__file__).with_name("area_rules.json").read_text(encoding="utf8"))


def resolve_rule(code, confirmed, minimum, reference):
    if not code:
        return None
    rule = RULES.get(code)
    if (not confirmed or not rule or rule["review"] or rule["maximum"] is not None
            or rule["minimum"] != minimum or reference != code):
        raise HTTPException(422, {"code": "scope_or_rule_conflict"})
    return dict(rule, id=code, edition="1.0", year=2026, section="3.2.8", route="MP")


def layer_kind(layer):
    name = re.sub(r"[\s_.-]+", "", layer.casefold())
    groups = {
        "site": ("siteboundary","sitepoundary","sitebndy","حدودالموقع","حدودالمخطط","planboundary","plotboundaryoverall"),
        "road": ("road","street","شوارع","طرق","شارع","طريق"),
        "park": ("parkland","garden","حديقة","حدائق","greenspace"),
        "block": ("block","بلوك"),
        "building": ("building","مباني","مبنى"),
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
