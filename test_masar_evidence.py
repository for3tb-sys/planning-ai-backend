import unittest
from dataclasses import replace
from datetime import date
from decimal import Decimal
from masar_brain.core import AGENTS, Status
from masar_brain.evidence import Rule, Measurement, EvidenceRegistry
from masar_brain.pipeline import Check, screen

class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.rule = Rule("R1","synthetic-doc","5","Riyadh",date(2025,1,1),None,"area","m2",">=",Decimal("400"))
        self.m = Measurement("M1","P1","parcel1","area","m2",Decimal("400"))
        self.scope = dict(plan_id="P1",jurisdiction="Riyadh",as_of=date(2026,1,1))
    def evaluate(self, rule=None, m=None, **scope):
        return EvidenceRegistry([rule or self.rule],[m or self.m]).evaluate("R1","M1",**(self.scope | scope))
    def test_boundary(self):
        self.assertEqual(self.evaluate().status,Status.PASS)
        self.assertEqual(self.evaluate(m=replace(self.m,value=Decimal("399.999"))).status,Status.FAIL)
    def test_invalid_evidence(self):
        for m in [replace(self.m,unit="mm2"),replace(self.m,plan_id="P2"),replace(self.m,value=Decimal("NaN")),replace(self.m,feature_id="")]:
            self.assertEqual(self.evaluate(m=m).status,Status.MISSING)
    def test_expired(self):
        self.assertEqual(self.evaluate(rule=replace(self.rule,effective_until=date(2026,1,1))).status,Status.MISSING)
    def test_wrong_jurisdiction(self):
        self.assertEqual(self.evaluate(jurisdiction="Other").status,Status.MISSING)
    def test_unknown_reference(self):
        self.assertEqual(EvidenceRegistry([self.rule],[]).evaluate("R1","fake",**self.scope).status,Status.MISSING)
    def test_duplicate(self):
        with self.assertRaises(ValueError):
            EvidenceRegistry([self.rule,self.rule],[])
    def test_empty_agents(self):
        result=screen(EvidenceRegistry([self.rule],[self.m]),[Check("R1","M1")],["R1"],agents={a:lambda ctx:[] for a in AGENTS},**self.scope)
        self.assertEqual(result["decision"],"blocked")
        self.assertEqual(len(result["empty_agent_reviews"]),10)
    def test_conflicting_measurements(self):
        m2=replace(self.m,id="M2",value=Decimal("399"))
        result=screen(EvidenceRegistry([self.rule],[self.m,m2]),[Check("R1","M1"),Check("R1","M2")],["R1"],agents={},**self.scope)
        self.assertEqual(result["counts"][Status.CONFLICT.value],1)

if __name__ == "__main__":
    unittest.main()
