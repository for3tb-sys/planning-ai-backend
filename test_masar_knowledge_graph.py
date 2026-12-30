import unittest
from dataclasses import replace
from datetime import date
from masar_brain.knowledge_graph import Edge, Relation, KnowledgeGraph

class GraphTests(unittest.TestCase):
    def setUp(self):
        self.edge = Edge("A","B",Relation.DEPENDS_ON,"synthetic:p5","Riyadh",date(2025,1,1),reviewer="test")
        self.scope = dict(jurisdiction="Riyadh",as_of=date(2026,1,1))
    def test_cycle(self):
        g=KnowledgeGraph(["A","B","C"],[self.edge,replace(self.edge,source="B",target="C")])
        with self.assertRaises(ValueError):
            g.add(replace(self.edge,source="C",target="A"))
    def test_unknown(self):
        with self.assertRaises(ValueError):
            KnowledgeGraph(["A","B"],[replace(self.edge,target="X")])
    def test_duplicate(self):
        with self.assertRaises(ValueError):
            KnowledgeGraph(["A","B"],[self.edge,self.edge])
    def test_provenance(self):
        with self.assertRaises(ValueError):
            KnowledgeGraph(["A","B"],[replace(self.edge,reference="")])
    def test_scope(self):
        g=KnowledgeGraph(["A","B"],[self.edge])
        self.assertEqual(g.neighborhood("A",jurisdiction="Other",as_of=self.scope["as_of"])["relations"],[])
    def test_expiry(self):
        g=KnowledgeGraph(["A","B"],[replace(self.edge,effective_until=date(2026,1,1))])
        self.assertEqual(g.neighborhood("A",**self.scope)["relations"],[])
    def test_unreviewed(self):
        g=KnowledgeGraph(["A","B"],[replace(self.edge,reviewer="")])
        self.assertEqual(g.neighborhood("A",**self.scope)["relations"][0]["state"],"unverified")
    def test_exception(self):
        g=KnowledgeGraph(["A","B"],[replace(self.edge,relation=Relation.EXCEPTION)])
        r=g.review_flags("A",**self.scope)
        self.assertTrue(r["requires_review"])
        self.assertFalse(r["automatic_override"])
        self.assertEqual(r["flags"][0]["state"],"condition_requires_evidence")
    def test_conflict(self):
        g=KnowledgeGraph(["A","B"],[replace(self.edge,relation=Relation.CONFLICT)])
        self.assertTrue(g.review_flags("B",**self.scope)["requires_review"])
    def test_truncation(self):
        g=KnowledgeGraph(["A","B","C"],[self.edge,replace(self.edge,target="C")])
        self.assertTrue(g.neighborhood("A",limit=1,**self.scope)["truncated"])

if __name__=="__main__":
    unittest.main()
