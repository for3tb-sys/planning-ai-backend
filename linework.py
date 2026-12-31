"""Preliminary review of a single layer of straight model-space LINE entities.

No snapping, arc interpolation, block expansion, or regulatory decisions.
"""
import math
from decimal import Decimal
from shapely import LineString, STRtree, polygonize_full, get_num_geometries

def review_lines(segments, meters_per_unit):
    if type(meters_per_unit) not in (float,int) or not 0 < meters_per_unit <= 1000:
        raise ValueError("Confirm meters per unit")
    unique = {}
    invalid = duplicates = 0
    for index, edge in enumerate(segments):
        if index >= 20000:
            raise ValueError("Split layers over 20000 lines")
        try:
            a,b = edge
            if len(a) != len(b) or len(a) not in (2,3) or (len(a)==3 and (a[2]!=0 or b[2]!=0)):
                raise ValueError
            if not all(type(v) in (int,float,Decimal) for p in (a,b) for v in p):
                raise ValueError
            pair=tuple(sorted(tuple(float(v)*meters_per_unit for v in p[:2]) for p in (a,b)))
            if pair[0]==pair[1] or not all(math.isfinite(v) and abs(v)<=1e8 for p in pair for v in p):
                raise ValueError
        except (TypeError,ValueError,OverflowError):
            invalid+=1
            continue
        if pair in unique:
            duplicates+=1
        else:
            unique[pair]=LineString(pair)
    lines=list(unique.values())
    faces,cuts,dangles,bad=polygonize_full(lines)
    tree=STRtree(lines)
    holes={ring.normalize().wkb for face in faces.geoms for ring in face.interiors}
    areas=[]
    nested=ambiguous=0
    comparisons=0
    for face in faces.geoms:
        candidates=tree.query(face)
        comparisons+=len(candidates)
        if comparisons>100000:
            raise ValueError("Split dense linework for manual review")
        if face.interiors or face.exterior.normalize().wkb in holes:
            nested+=1
        elif any(face.relate_pattern(lines[i],"T********") for i in candidates):
            ambiguous+=1
        else:
            areas.append(face.area)
    return dict(status="needs_review",areas_m2=sorted(areas),nested_faces=nested,
                ambiguous_faces=ambiguous,invalid_edges=invalid,duplicate_edges=duplicates,
                dangling_edges=int(get_num_geometries(dangles)),cut_edges=int(get_num_geometries(cuts)),
                invalid_rings=int(get_num_geometries(bad)))

def review_dwg_json(path, layer, meters_per_unit):
    """Consume local LibreDWG JSON for one named model-space layer only."""
    import ijson
    from dwg_objects import check_scale, NON_PLAN
    if not layer.strip() or layer.strip().casefold() in NON_PLAN:
        raise ValueError("Select a geometry layer")
    with open(path,"rb") as source:
        check_scale(next(ijson.items(source,"HEADER.INSUNITS"),0),meters_per_unit)
        source.seek(0)
        handles=[item["handle"][-1] for item in ijson.items(source,"OBJECTS.item")
                 if item.get("object")=="LAYER" and item.get("name")==layer]
        if len(handles)!=1:
            raise ValueError("Missing or ambiguous layer")
        source.seek(0)
        excluded=0
        def lines():
            nonlocal excluded
            for item in ijson.items(source,"OBJECTS.item"):
                if not item.get("entity") or item.get("entmode")!=2 or item.get("layer",[None])[-1]!=handles[0]:
                    continue
                if item["entity"]!="LINE":
                    excluded+=1
                    continue
                yield item["start"],item["end"]
        result=review_lines(lines(),meters_per_unit)
        result["excluded_other_entities"]=excluded
        return result

def review_relationships(rings):
    """Compare closed projected XY rings in meters. Never infer road frontage."""
    from shapely import Polygon
    if not 1<=len(rings)<=2000:
        raise ValueError("Expected 1 to 2000 rings")
    polygons=[]
    for ring in rings:
        if not 4<=len(ring)<=500 or ring[0]!=ring[-1] or not all(
            len(p)==2 and all(type(v) in (int,float) and abs(v)<=1e8 for v in p) for p in ring
        ):
            raise ValueError("Invalid metric ring")
        poly=Polygon(ring)
        if not poly.is_valid or poly.area<=0 or len(set(map(tuple,ring[:-1])))!=len(ring)-1:
            raise ValueError("Repair invalid parcel before comparing")
        polygons.append(poly)
    index=STRtree(polygons)
    issues=[set() for _ in polygons]
    edges,points,conflicts=[],[],[]
    pairs=0
    for i,a in enumerate(polygons):
        for j in sorted(int(k) for k in index.query(a) if k>i):
            pairs+=1
            if pairs>50000:
                raise ValueError("Dense layer: split and review cross-boundary pairs")
            b=polygons[j]
            if a.disjoint(b):
                continue
            if a.equals(b):
                left=right="duplicate"
            elif a.covers(b):
                left,right="contains","inside"
            elif b.covers(a):
                left,right="inside","contains"
            elif a.touches(b):
                length=a.intersection(b).length
                if length:
                    edges.append([i,j,length])
                else:
                    points.append([i,j])
                continue
            else:
                left=right="overlap"
            conflicts.append((i,j,left,right))
            issues[i].add(left)
            issues[j].add(right)
    return dict(conflicts=conflicts,issues=[sorted(group) for group in issues],shared_edges=edges,point_contacts=points)
