import unittest
from linework import review_lines

def box(x=0, size=20):
    pts=[(x,0),(x+size,0),(x+size,size),(x,size),(x,0)]
    return list(zip(pts,pts[1:]))

class LineworkTests(unittest.TestCase):
    def test_closed_scaled(self):
        report=review_lines(box(),0.5)
        self.assertEqual(report["areas_m2"],[100])
        self.assertEqual(report["status"],"needs_review")

    def test_duplicate_edges_and_neighbors(self):
        result=review_lines(box()+box(20),1)
        self.assertEqual(result["duplicate_edges"],1)
        self.assertEqual(result["areas_m2"],[400,400])

    def test_gap_never_snapped(self):
        edges=box()
        edges[-1]=((0,20),(0,0.0001))
        result=review_lines(edges,1)
        self.assertEqual(result["areas_m2"],[])
        self.assertEqual(result["dangling_edges"],4)

    def test_holes_withheld(self):
        inner=[((x+5,y+5),(a+5,b+5)) for (x,y),(a,b) in box(size=5)]
        result=review_lines(box()+inner,1)
        self.assertEqual(result["areas_m2"],[])
        self.assertEqual(result["nested_faces"],2)

    def test_nonplanar_lines(self):
        result=review_lines([[(0,0,0),(2,3,1)],[(1,1),(1,1)]],1)
        self.assertEqual(result["invalid_edges"],2)

    def test_no_crossing_inference(self):
        result=review_lines(box()+[((10,-2),(10,22))],1)
        self.assertEqual(result["areas_m2"],[])
        self.assertEqual(result["ambiguous_faces"],1)

    def test_limits(self):
        for scale in [0,True,float("nan"),1001]:
            with self.assertRaises(ValueError):
                review_lines(box(),scale)
        with self.assertRaises(ValueError):
            review_lines([box()[0]]*20001,1)

    def test_dwg_layer_isolation(self):
        from linework import review_dwg_json
        import tempfile,json
        with tempfile.NamedTemporaryFile(mode="w") as tmp:
            rows=[dict(object="LAYER",name="A",handle=[0,1,10])]
            for mode, layer in [(2,10),(0,10),(2,20)]:
                rows.extend(dict(entity="LINE",entmode=mode,layer=[5,1,layer,layer],start=a,end=b) for a,b in box())
            rows.append(dict(entity="ARC",entmode=2,layer=[5,1,10,10]))
            json.dump(dict(HEADER=dict(INSUNITS=6),OBJECTS=rows),tmp)
            tmp.flush()
            result=review_dwg_json(tmp.name,"A",1)
            json.dumps(result,allow_nan=False)
            self.assertEqual(result["areas_m2"],[400])
            self.assertEqual(result["excluded_other_entities"],1)
            self.assertEqual(result["duplicate_edges"],0)

class SpatialConflicts(unittest.TestCase):
    def inspect(self, rings):
        from linework import review_relationships
        return review_relationships([a for a in rings])
    def ring(self,x,size=20):
        return [a for a,b in box(x,size)]+[(x,0)]

    def test_overlap(self):
        self.assertEqual(self.inspect([self.ring(0),self.ring(10)])["issues"],[["overlap"],["overlap"]])

    def test_containment(self):
        small=[(x,y+5) for x,y in self.ring(5,5)]
        self.assertEqual(self.inspect([self.ring(0),small])["issues"],[["contains"],["inside"]])

    def test_shared_frontage(self):
        report=self.inspect([self.ring(0),self.ring(20)])
        self.assertEqual(report["issues"],[[],[]])
        self.assertEqual(report["shared_edges"],[[0,1,20.0]])

    def test_point_contact(self):
        corner=[(x,y+20) for x,y in self.ring(20)]
        report=self.inspect([self.ring(0),corner])
        self.assertEqual(report["shared_edges"],[])
        self.assertEqual(report["point_contacts"],[[0,1]])

    def test_resegmented_duplicate(self):
        ring=self.ring(0)
        self.assertEqual(self.inspect([ring,ring[:1]+[(10,0)]+ring[1:]])["issues"],[["duplicate"],["duplicate"]])
