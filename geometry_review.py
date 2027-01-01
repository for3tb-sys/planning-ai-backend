"""Non-regulatory diagnostics for unsupported geometry on a selected CAD layer."""
from collections import Counter
from linework import review_lines

class GeometryReview:
    def __init__(self):
        self.excluded=Counter()
        self.segments=[]
        self.count=0

    def line(self, start, end):
        self.count+=1
        if self.count<=20000:
            self.segments.append((start,end))

    def summary(self, scale):
        report={"excluded":dict(self.excluded),"line_count":self.count}
        if self.count>20000:
            report["line_error"]="line_limit"
        elif self.count:
            try:
                report["lines"]=review_lines(self.segments,scale)
            except ValueError:
                report["line_error"]="review_limit"
        return report


def auxiliary_paths(doc, layer, scale):
    """Approximate DXF arcs and single inserts for visual review only, never as parcel facts."""
    import math
    from ezdxf.path import make_path
    paths=[]
    budget=8000
    truncated=False
    def add(entity):
        nonlocal budget,truncated
        if entity.dxftype() not in ("ARC","CIRCLE","LINE","LWPOLYLINE"):
            return
        if entity.dxftype()=="LWPOLYLINE" and len(entity)>500:
            truncated=True
            return
        if entity.dxf.get("invisible",0):
            return
        pts=[]
        for v in make_path(entity).flattening(distance=0.05/scale,segments=4):
            budget-=1
            if budget<0:
                truncated=True
                return
            if not all(math.isfinite(a) and abs(a*scale)<=1e8 for a in v) or v.z!=0:
                truncated=True
                return
            pts.append([v.x*scale,v.y*scale])
        if len(pts)>1:
            paths.append(pts)
    try:
        inserts=0
        for e in doc.modelspace():
            if e.dxf.layer!=layer or e.dxf.get("invisible",0):
                continue
            if budget<=0 or len(paths)>=300:
                truncated=True
                break
            kind=e.dxftype()
            if kind in ("ARC","CIRCLE") or (kind=="LWPOLYLINE" and e.has_arc):
                add(e)
            elif kind=="INSERT":
                inserts+=1
                if inserts>50 or e.mcount!=1 or not e.block() or len(e.block())>300:
                    truncated=True
                    continue
                for child in e.virtual_entities():
                    if budget<=0 or len(paths)>=300:
                        truncated=True
                        break
                    if child.dxf.layer in ("0",layer):
                        add(child)
    except Exception:
        truncated=True
    return {"paths":paths,"partial":truncated}
