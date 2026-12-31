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
