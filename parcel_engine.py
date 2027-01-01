"""MP parcel screening; every rule occurrence retains scope, evidence and disposition."""
import hashlib
import os
import json
import math
import re
from collections import Counter
from pathlib import Path

CATALOG = json.loads(Path(__file__).with_name("parcel_rules.json").read_text(encoding="utf-8"))

def unit_rules(path, packed=None):
    """Project pinned MP checks from a privately mounted Riyadh_Rules.json."""
    if path and packed:
        raise ValueError("Configure a single private registry")
    if packed:
        import base64
        import zlib
        decoder = zlib.decompressobj()
        raw = decoder.decompress(base64.b64decode(packed, validate=True), 131072)
        if not decoder.eof or decoder.unused_data:
            raise ValueError("Invalid private registry")
        records = json.loads(raw)
        if not isinstance(records, list) or len(records) != 18:
            raise ValueError("Expected 18 pinned records")
    elif path:
        records = json.loads(Path(path).read_text(encoding="utf-8"))["tables"]["rules"]
    else:
        return {}
    result, selected = {}, []
    for start in (1016, 1022):
        keys = ("unit_areas", "plot_width", "units", "subdivision", "partition")
        for n, key in enumerate(keys, start):
            code = f"RYD-{n:04d}"
            rule, = (r for r in records if r["rule_id"] == code)
            selected.append(rule)
            if (rule["binding"] is not True or rule["route"] != "MP" or rule["exceptions"]
                    or rule["min_inclusive"] is False or rule["max_inclusive"] is False):
                raise ValueError("Review unit rule scope")
            result[code] = dict(profile=f"RYD-{start}", key=key, op=rule["operator"],
                                target=rule["value"], unit=rule["unit"], page=rule["page_pdf"],
                                section=rule["section"], source=rule["source_id"], cases=rule["case_ids"])
    if hashlib.sha256(json.dumps(selected, sort_keys=True).encode()).hexdigest() != (
            "66871898d18d7fe7021dee62619c14741bc3fe0f1d9399dcc2c936b007da2ee7"):
        raise ValueError("Review changed unit rules before enabling")
    # Keep the original T4-only registry usable. Never enable partial ranges.
    wanted = {f"RYD-{i:04}" for start in (980,985) for i in range(start,start+4)}
    selected = sorted((r for r in records if r["rule_id"] in wanted), key=lambda r:r["rule_id"])
    if selected or packed:
        digest = hashlib.sha256(json.dumps(selected, sort_keys=True).encode()).hexdigest()
        if digest != "2987c5177874b8cc230f6e118700033f20b0d42bf5fc1cdca63bb30604d1fb8c":
            raise ValueError("Review changed area range rules before enabling")
        for index, rule in enumerate(selected):
            key = ("plot_area","plot_width","subdivision","partition")[index % 4]
            result[rule["rule_id"]] = dict(profile=selected[index-index%4]["rule_id"],
                key=key, op=rule["operator"], target=rule["value"], unit=rule["unit"],
                page=rule["page_pdf"], section=rule["section"], source=rule["source_id"],
                cases=rule["case_ids"])
    return result


CATALOG.update(unit_rules(os.getenv("MASAR_RIYADH_RULES"), os.getenv("MASAR_PRIVATE_CATALOG")))
DECLARED = {"rear_sides", "units", "entrances", "collector_direct", "junction_direct", "partition", "subdivision", "unit_areas"}
FLAGS = DECLARED - {"rear_sides", "units", "entrances", "unit_areas"}
STATES = ("pass", "fail", "missing", "verify", "incomplete", "excluded")


def parse_label(text):
    """Only structured fields on MASAR_FACTS. No inference from absence of a label."""
    facts = {}
    if len(text) > 200:
        raise ValueError("label limit")
    # R2000 stores Arabic digits as DXF Unicode escapes. Decode digits and the Arabic decimal separator
    # only, never escaped delimiters, markup or arbitrary field names.
    text = re.sub(r"\\U\+(066[0-9Bb]|06[Ff][0-9]|003[0-9])",
                  lambda m: chr(int(m[1], 16)), text)
    for field in text.split(";"):
        key, sep, value = field.partition("=")
        key, value = key.strip().lower(), value.strip()
        # Explicit land allocations in square metres, never inferred from an average.
        if key == "unit_areas" and key not in facts and sep:
            parts = value.split(",")
            if not all(re.fullmatch(r"[0-9٠-٩۰-۹]{1,9}(?:[.٫][0-9٠-٩۰-۹]{1,6})?", x) for x in parts):
                raise ValueError("invalid allocation")
            areas = tuple(sorted(float(x.replace("٫", ".")) for x in parts))
            if not areas[0]:
                raise ValueError("zero allocation")
            facts[key] = areas
            continue
        if not sep or key not in DECLARED or key in facts or not re.fullmatch(r"[0-9٠-٩۰-۹]{1,5}", value):
            raise ValueError("invalid label")
        n = int(value)
        if (key in FLAGS and n > 1) or (key == "units" and n == 0):
            raise ValueError("invalid value")
        facts[key] = bool(n) if key in FLAGS else n
    return facts


def read_fields(entity):
    if entity.dxftype() == "TEXT":
        return parse_label(entity.dxf.text)
    # Only plain paragraphs. Do not strip formatting or evaluate CAD fields.
    raw = entity.text
    if len(raw) > 200:
        raise ValueError("label limit")
    return parse_label(raw.replace(r"\P", ";").replace("\n", ";"))


def labels(doc, rings, scale):
    values, ambiguous, sources = {}, {}, {}

    def reject(owner, keys):
        ambiguous.setdefault(owner, set()).update(keys)

    if doc is None or "MASAR_FACTS" not in doc.layers:
        return values, ambiguous, sources
    layer = doc.layers.get("MASAR_FACTS")
    if layer.is_off() or layer.is_frozen():
        return values, ambiguous, sources
    from shapely import STRtree, Polygon, Point
    polygons = [Polygon(r) if r else None for r in rings]
    tree = STRtree(polygons)
    count = 0
    for entity in doc.modelspace():
        if entity.dxf.layer.casefold() != "masar_facts" or entity.dxftype() not in ("TEXT", "MTEXT") or entity.dxf.get("invisible",0):
            continue
        count += 1
        if count > 4000:
            return {}, dict.fromkeys(range(len(rings)), DECLARED), {}
        pos = entity.dxf.insert if entity.dxftype() == "MTEXT" else entity.get_placement()[1]
        if not entity.dxf.extrusion.isclose((0,0,1)) or not all(math.isfinite(v) for v in pos):
            # Cannot safely associate this declaration with a parcel.
            return {}, dict.fromkeys(range(len(rings)), DECLARED), {}
        point = Point(pos.x*scale, pos.y*scale)
        owners = [int(i) for i in tree.query(point, predicate="intersects")]
        if len(owners)!=1 or not point.within(polygons[owners[0]]):
            for owner in owners:
                reject(owner, DECLARED)
            continue
        i = owners[0]
        try:
            fields = read_fields(entity)
        except ValueError:
            reject(i, DECLARED)
            continue
        known = values.setdefault(i, {})
        for key, value in fields.items():
            if key in known and known[key] != value:
                reject(i, [key])
            known[key] = value
            handle = entity.dxf.handle or ""
            if re.fullmatch("[0-9A-Fa-f]{1,16}", handle):
                refs = sources.setdefault((i, key), [])
                if len(refs) < 4:
                    refs.append(handle.upper())
    return values, ambiguous, sources


def vertices(ring):
    # Ignore intermediate points on a straight side. Preserve actual turns.
    pts = ring[:-1]
    kept = []
    for i, (x,y) in enumerate(pts):
        a,b = pts[i-1]
        c,d = pts[(i+1)%len(pts)]
        incoming, outgoing = (x-a,y-b),(c-x,d-y)
        cross = incoming[0]*outgoing[1]-incoming[1]*outgoing[0]
        dot = incoming[0]*outgoing[0]+incoming[1]*outgoing[1]
        if abs(cross) <= 1e-12*abs(dot) and dot > 0:
            continue
        kept.append((x,y,math.degrees(math.atan2(cross,dot))))
    return kept


def angles(ring):
    corners = vertices(ring)
    if len(corners)<3:
        raise ValueError("missing corners")
    sign = 1 if sum(c[2] for c in corners)>0 else -1
    values = [180-sign*c[2] for c in corners]
    rectangle = len(values)==4 and all(abs(a-90)<1e-8 for a in values)
    # A tiny turn can be CAD segmentation noise; do not silently remove it
    # or turn it into an automatic violation. This is not a legal tolerance.
    near_straight = any(abs(a-180)<=0.05 for a in values)
    return {"rectangle":rectangle, "angle_min":min(values), "angle_max":max(values),
            "uncertain_turn":near_straight}


def street_edges(ring, boundary):
    from shapely.geometry import LineString
    sides = [(x,y) for x,y,_ in vertices(ring)]
    lengths = []
    partial = False
    for a,b in zip(sides, sides[1:]+sides[:1]):
        edge = LineString([a,b])
        shared = edge.intersection(boundary).length
        if not shared:
            continue
        if not math.isclose(shared,edge.length,rel_tol=1e-10,abs_tol=1e-9):
            partial = True
        else:
            lengths.append(edge.length)
    different = bool(lengths) and not math.isclose(
        max(lengths), min(lengths), rel_tol=1e-10, abs_tol=1e-9)
    return {"different_frontages":different, "full_edges":len(lengths), "partial_edge":partial,
            "shortest_edge":min(lengths) if lengths and not partial else None}


def compare(rule, value):
    if value is None:
        return "missing"
    target, op = rule["target"], rule["op"]
    if op in ("REQUIRED","PROHIBITED"):
        if type(value) is not bool:
            return "verify"
        ok = value is target
    else:
        if type(value) not in (int,float) or not math.isfinite(value) or value < 0:
            return "verify"
        if rule["unit"]=="عدد" and type(value) is not int:
            return "verify"
        if "CF-25" in rule["cases"] and abs(value-target)<=1e-7:
            return "verify"
        if op == "BETWEEN":
            if "RV-33" in rule.get("cases", ()) and any(0 < abs(value-b) < 1e-7 for b in target):
                return "verify"
            ok = target[0] <= value <= target[1]
        elif op == "=":
            ok = value == target
        elif op == ">=":
            ok = value >= target
        elif op == "<=":
            ok = value <= target
        else:
            return "incomplete"
    return "pass" if ok else "fail"


def summarize(rows):
    counts = Counter(item["state"] for row in rows for item in row)
    decided = counts["pass"]+counts["fail"]
    total = sum(counts.values())-counts["excluded"]
    return {"counts":{k:counts[k] for k in STATES}, "applicable":total, "decided":decided,
            "compliance":round(100*counts["pass"]/decided,2) if decided else None,
            "coverage":round(100*decided/total,2) if total else None}


def evidence_gaps(rows, rules, unit_hint):
    """Group missing inputs once per feature. Keep the response bounded."""
    gaps = {}
    for row in rows:
        missing = set()
        for item in row:
            if item["state"] != "missing":
                continue
            if item["reason"] == "scope":
                missing.add("scope" if unit_hint else "drawing_units")
                continue
            key = rules[item["id"]]["key"]
            if item["reason"] == "unit_count_required":
                key = "units"
            if key in ("plot_width", "road_edges"):
                key = "road_contact"
            elif key in ("inner_many", "inner_triangle"):
                key = "inner_outline"
            missing.add(key)
        for key in sorted(missing):
            entry = gaps.setdefault(key, {"count":0, "sample_features":[]})
            entry["count"] += 1
            if len(entry["sample_features"]) < 10:
                entry["sample_features"].append(row[0]["feature_index"])
    return gaps


EXTRA = {"rear_sides", "inner_many", "inner_triangle"}


def inner_rectangles(doc, rings, scale):
    """Only explicit straight closed outlines in the reserved DXF layer."""
    layer = "MASAR_INNER"
    if doc is None or layer not in doc.layers:
        return {}
    info = doc.layers.get(layer)
    if info.is_off() or info.is_frozen():
        return {}
    from shapely import Polygon, STRtree
    from shapely.errors import GEOSException
    owners = [Polygon(r) if r else None for r in rings]
    tree = STRtree(owners)
    found = {}
    def uncertain():
        return dict.fromkeys(range(len(rings)), (None, None))
    count = 0
    for e in doc.modelspace():
        if e.dxf.layer.upper() != layer or e.dxf.get("invisible",0):
            continue
        count += 1
        if (count > 2000 or e.dxftype() != "LWPOLYLINE" or not e.closed
                or not 3 <= len(e) <= 64 or not e.dxf.extrusion.isclose((0,0,1))
                or e.has_arc or e.has_width or e.dxf.elevation != 0):
            return uncertain()
        pts = [(float(x)*scale,float(y)*scale) for x,y in e.get_points("xy")]
        if not all(math.isfinite(v) for xy in pts for v in xy):
            return uncertain()
        try:
            outline = Polygon(pts)
            if not outline.is_valid or outline.area <= 0:
                return uncertain()
            hits = tree.query(outline, predicate="intersects")
            covered = [int(i) for i in hits if owners[i].covers(outline)]
            if len(covered) != 1:
                for i in hits:
                    if owners[i].intersection(outline).area > 0:
                        found[int(i)] = (None, None)
                continue
            i = covered[0]
            if i in found or owners[i].equals(outline):
                found[i] = (None, None)
                continue
            ring = list(outline.exterior.coords)
            if len(set(ring[:-1])) != len(ring)-1:
                return uncertain()
            shape = angles(ring)
            handle = e.dxf.handle or ""
            if shape["uncertain_turn"] or not re.fullmatch("[0-9A-Fa-f]{1,16}", handle):
                found[i] = (None, None)
            else:
                found[i] = (shape["rectangle"], handle.upper())
        except (ValueError, GEOSException, OverflowError):
            return uncertain()
    return found


def boundary_handle(parcel):
    raw = parcel.get("dxf_handle")
    if isinstance(raw, str) and re.fullmatch("[0-9A-Fa-f]{1,16}", raw) and int(raw, 16):
        return format(int(raw, 16), "X")


def evidence_kind(key):
    if key in DECLARED:
        return "declaration"
    if key in ("inner_many", "inner_triangle"):
        return "inner_outline"
    if key in ("plot_width", "road_edges"):
        return "road_contact"
    return "boundary"


def deviation(rule, value):
    """Signed distance outside the accepted interval in the rule's own unit."""
    target = rule["target"]
    if rule["op"] == "BETWEEN":
        low, high = target
        return value - min(max(value, low), high)
    if rule["op"] in ("=", ">=", "<="):
        return value - target


def parcel_declarations(data, layer, review, analysis, sheet, expanded):
    """Blank CSV template and sparse declarations tied to this drawing and scope."""
    import csv
    import io
    profile = review["rule"]["id"]
    fields = sorted({r["key"] for r in CATALOG.values()
                     if r["profile"] in ("common",profile) and r["key"] in DECLARED
                     and (expanded or r["key"] not in EXTRA)})
    header = ["feature_index","parcel_key","boundary_handle","area_m2",*fields]
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(header)
    if (not review["parcel_confirmed"] or not review["unit_hint"]
            or review["kind"] not in ("parcel","unknown")
            or not analysis["relationships"]["complete"]):
        raise ValueError("invalid sheet scope")
    base = hashlib.sha256(data).hexdigest()
    expected = {}
    rows = analysis["results"]
    ids = Counter(boundary_handle(p) for p in rows)
    for i,(p,ring) in enumerate(zip(rows,review["rings"],strict=True)):
        handle = boundary_handle(p)
        if (p.get("feature_index") != i or p.get("issues") or not ring or p.get("area_m2") is None
                or ("dxf_handle" in p and (not handle or ids[handle]!=1))):
            continue
        binding = json.dumps([base,layer,profile,i,handle,ring],allow_nan=False)
        key = "P-" + hashlib.sha256(binding.encode()).hexdigest()
        identity = [key, "H-"+handle if handle else "", f"m2:{p['area_m2']:.6f}"]
        expected[str(i)] = identity
        writer.writerow([i,*identity,*([""]*len(fields))])
    result = {}
    if sheet:
        reader = csv.reader(io.StringIO(sheet.removeprefix("\ufeff")),strict=True)
        if next(reader,None) != header:
            raise ValueError("sheet header")
        seen = set()
        for row in reader:
            if len(row)!=len(header) or row[0] in seen or expected.get(row[0]) != row[1:4]:
                raise ValueError("sheet identity")
            seen.add(row[0])
            values = {}
            for field,raw in zip(fields,row[4:],strict=True):
                if raw.strip():
                    parsed = parse_label(field+"="+raw.strip())
                    if set(parsed) != {field}:
                        raise ValueError("unexpected field")
                    values.update(parsed)
            if values:
                result[int(row[0])] = values
    return output.getvalue(), result


def evaluate(analysis, review, doc, scale, roads_complete=False, expanded=False, external=None):
    profile = review["rule"]["id"]
    rules = {k:v for k,v in CATALOG.items() if (expanded or v["key"] not in EXTRA) and v["profile"] in ("common",profile)}
    rings = review["rings"]
    parcels = analysis["results"]
    context = review.get("context") or {}
    references = context.get("rows") or []
    indexed = len(parcels) > 1 or any("feature_index" in p for p in parcels)
    mismatch = len(rings) != len(parcels) or any(
        type(p.get("feature_index")) is not int or p["feature_index"] != i
        for i, p in enumerate(parcels) if indexed)
    if context.get("status") == "checked":
        mismatch |= len(references) != len(parcels) or any(
            type(c.get("feature_index")) is not int or c["feature_index"] != i
            for i, c in enumerate(references))
    if mismatch:
        # Do not read declarations, geometry or references from an unrelated row.
        rings = [None] * len(parcels)
        doc = None
    handles = Counter(boundary_handle(p) for p in parcels)
    inner = inner_rectangles(doc, rings, scale) if expanded else {}
    declared, ambiguous, sources = labels(doc, rings, scale)
    rows = []
    for i,parcel in enumerate(parcels):
        evidence, hold, exclude = {}, {}, {}
        incoming = (external or {}).get(i,{})
        ring = rings[i]
        block = None
        handle = boundary_handle(parcel)
        if mismatch:
            block = ("incomplete", "feature_alignment")
        elif "dxf_handle" in parcel and (not handle or handles[handle] != 1):
            block = ("verify", "boundary_identity")
        elif not analysis["relationships"]["complete"]:
            block = ("incomplete","spatial")
        elif not review["unit_hint"] or not review["parcel_confirmed"]:
            block = ("missing","scope")
        elif review["kind"] not in ("parcel","unknown") or parcel.get("issues"):
            block = ("verify","geometry")
        elif not ring:
            block = ("incomplete","geometry")
        if not block:
            evidence.update(angles(ring))
            evidence.update(declared.get(i,{}))
            for field, value in incoming.items():
                if field in evidence and evidence[field] != value:
                    ambiguous.setdefault(i,set()).add(field)
                else:
                    evidence[field] = value
            evidence["plot_area"] = parcel.get("area_m2")
            if i in ambiguous:
                for key in ambiguous[i]:
                    evidence.pop(key, None)
                    hold[key] = "ambiguous"
                if "entrances" in ambiguous[i]:
                    hold.update(collector_direct="ambiguous", junction_direct="ambiguous")
            allocations = evidence.pop("unit_areas", None)
            if "units" in hold:
                hold["unit_areas"] = "ambiguous"
            elif allocations and "units" in evidence and profile in ("RYD-1016", "RYD-1022"):
                if len(allocations) != evidence["units"]:
                    hold.update(units="unit_count_conflict", unit_areas="unit_count_conflict")
                elif not evidence.get("plot_area") or not math.isclose(
                        math.fsum(allocations), evidence["plot_area"], rel_tol=0, abs_tol=1e-6):
                    hold["unit_areas"] = "allocation_mismatch"
                else:
                    evidence["unit_areas"] = min(allocations)
            if evidence.get("entrances")==0 and (evidence.get("collector_direct") or evidence.get("junction_direct")):
                hold.update({key:"ambiguous" for key in ("entrances","collector_direct","junction_direct")})
            if context.get("status")=="checked":
                c = context["rows"][i]
                if c["road_overlap"] or c["outside"]:
                    block = ("verify","geometry")
                elif c["road_contact"] is not None:
                    if c["full_edges"] or roads_complete:
                        evidence["road_edges"]=c["full_edges"]
                    if c["partial_edge"]:
                        hold.update(road_edges="partial",plot_width="partial")
                    elif c.get("different_frontages"):
                        hold["plot_width"] = "frontage_selection"
                    elif evidence["rectangle"] and roads_complete:
                        evidence["plot_width"]=c["shortest_edge"]
                    elif not evidence["rectangle"]:
                        hold["plot_width"]="irregular"
            elif context:
                block = ("incomplete","reference")
            if expanded:
                sides = len(vertices(ring))
                if evidence["uncertain_turn"]:
                    hold.update(dict.fromkeys(EXTRA, "uncertain_turn"))
                else:
                    if evidence["rectangle"]:
                        exclude["rear_sides"] = "regular"
                    for k, applies in (("inner_many", sides>4), ("inner_triangle", sides==3)):
                        if not applies:
                            exclude[k] = "sides"
                        elif i in inner:
                            valid, inner_handle = inner[i]
                            if valid is None:
                                hold[k] = "inner_conflict"
                            else:
                                evidence[k] = valid
                                sources[i,k] = [inner_handle]
            if evidence["uncertain_turn"]:
                hold.update({k:"uncertain_turn" for k in
                             ("rectangle","angle_min","angle_max","road_edges","plot_width")})
        row=[]
        for code,rule in rules.items():
            key = rule["key"]
            value = evidence.get(key)
            reason = None
            if block:
                state,reason=block
                value=None
            elif "RV-33" in rule.get("cases", ()) and review["rule"].get("range_confirmed") is not True:
                state,reason,value="verify","RV-33",None
            elif key in exclude:
                state,reason,value="excluded",exclude[key],None
            elif key in hold:
                state,reason="verify",hold[key]
            elif key=="rectangle" and not value:
                state,reason="excluded","EX-18"
            elif key in ("angle_min","angle_max") and evidence["rectangle"]:
                state,reason="excluded","regular"
                value=None
            elif key == "unit_areas" and allocations and "units" not in evidence:
                state, reason = "missing", "unit_count_required"
            elif key=="plot_area" and value is None:
                state,reason="verify","geometry"
            else:
                state=compare(rule,value)
                if state=="verify" and "CF-25" in rule["cases"]:
                    reason="CF-25"
                elif state=="verify" and "RV-33" in rule["cases"]:
                    reason="area_precision"
            item = {"id":code,"state":state,"value":value,"reason":reason}
            if not mismatch:
                item["feature_index"] = i
                if handle and handles[handle] == 1:
                    item["boundary_handle"] = handle
            if value is not None and state != "excluded":
                item["evidence_kind"] = evidence_kind(key)
            if state == "fail" and type(value) in (float, int):
                item["deviation"] = deviation(rule, value)
            if not block and key not in exclude and (i, key) in sources:
                item["handles"] = sources[i, key]
            if not block and key not in exclude and key in incoming:
                item["declaration_source"] = "cad_and_sheet" if key in declared.get(i,{}) else "sheet"
            row.append(item)
        rows.append(row)
    by_rule = {code: summarize([column]) for code, column in zip(rules, zip(*rows))}
    return {"by_rule":by_rule, "evidence_gaps":evidence_gaps(rows, rules, review.get("unit_hint")),
            "version":2 if expanded else 1,"profile":profile,"rules":rules,"rows":rows,
            "summary":summarize(rows),"roads_complete":roads_complete}
