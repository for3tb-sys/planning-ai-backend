"""Read model-space geometry from LibreDWG when minimal DXF has no matches."""
import math
import shutil
import subprocess
from decimal import Decimal

import ijson
from fastapi import HTTPException

# $INSUNITS is an insertion hint, not a verified coordinate system.
METERS = {1:0.0254, 2:0.3048, 4:0.001, 5:0.01, 6:1, 7:1000, 14:0.1}
NON_PLAN = {"table", "tables", "legend", "titleblock", "title block", "جدول", "الجداول"}

def check_scale(code, scale):
    expected = METERS.get(code)
    if expected is not None and not math.isclose(expected, scale, rel_tol=1e-9):
        raise HTTPException(422, {"code":"unit_conflict","meters_per_unit":expected})

def recover(source, layer, scale, names):
    reader = shutil.which("dwgread")
    if not reader:
        raise HTTPException(503, "DWG object reader unavailable")
    output = source.with_suffix(".json")
    subprocess.run([reader,"-O","JSON","-o",str(output),str(source)],
                   check=True,timeout=55,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    if output.stat().st_size > 128*1024*1024:
        raise HTTPException(413, "DWG object data exceeds processing limit")
    # Separate passes allow layer records to appear after entities. Stream rather
    # than materializing the entire drawing, including unrelated block geometry.
    layers = {}
    with output.open("rb") as stream:
        check_scale(next(ijson.items(stream,"HEADER.INSUNITS"),0),scale)
        stream.seek(0)
        for item in ijson.items(stream,"OBJECTS.item"):
            if item.get("object") == "LAYER":
                handle = item["handle"][-1]
                if handle in layers:
                    raise ValueError("Ambiguous layer")
                layers[handle] = item["name"]
    features, skipped = [], 0
    with output.open("rb") as stream:
        for item in ijson.items(stream,"OBJECTS.item"):
            if item.get("entity") != "LWPOLYLINE" or item.get("entmode") != 2:
                continue
            current = layers.get(item["layer"][-1])
            pts = item.get("points", [])
            eligible = (item.get("flag",0) & 512 and not any(item.get("bulges",[]))
                        and item.get("extrusion",[0,0,1]) == [0,0,1] and len(pts)>=3)
            if eligible and current:
                names.add(current)
            if current != layer:
                continue
            if not eligible:
                skipped += 1
                continue
            if len(features)>=2000:
                raise HTTPException(422,"More than 2000 supported parcels")
            if len(pts)>500 or any(len(p)!=2 or any(type(v) not in (int,Decimal) for v in p) for p in pts):
                raise ValueError("Unsupported coordinates")
            ring = [[float(x)*scale,float(y)*scale] for x,y in pts]
            if ring[0]!=ring[-1]:
                ring.append(ring[0])
            features.append({"type":"Feature","geometry":{"type":"Polygon","coordinates":[ring]}})
    return features, skipped
