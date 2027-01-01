"""Keep site-wide measurements separate from parcel compliance decisions."""
import re


def apply_site_review(layer: str, result: dict) -> None:
    """Restrict possible site layers to measurements, preserving geometry issues."""
    compact = re.sub(r"[\s_-]+", "", layer.casefold())
    from plan_review import layer_kind
    if layer_kind(layer)!="site" and not any(marker in compact for marker in ("siteboundary", "sitepoundary", "sitebndy", "حدودالموقع")):
        return
    for row in result["results"]:
        if row["area_m2"] is not None:
            row["measured_area_m2"] = row["area_m2"]
            row.update(area_m2=None, status="needs_review", reason="Site boundary only")
            row.pop("deficit_m2", None)
    result["counts"] = {"pass": 0, "fail": 0, "needs_review": len(result["results"])}
    result["scope"] = "Possible site boundary; measurement only"
