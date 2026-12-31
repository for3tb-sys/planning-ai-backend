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
    for face in faces.geoms:
        if face.interiors or face.exterior.normalize().wkb in holes:
            nested+=1
        elif any(face.relate_pattern(lines[i],"T********") for i in tree.query(face)):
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
