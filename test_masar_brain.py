import unittest
from masar_brain.core import AGENTS, Finding, Status, orchestrate

def finding(status, rule="R1"):
    return Finding(rule, status, "parcel:1", "document:page:5")

def run(findings=(), agents=None, rules=("R1",)):
    if agents is None:
        agents = {name: lambda ctx: [] for name in AGENTS}
    return orchestrate({"deterministic_findings": findings}, agents, rules)

class BrainTests(unittest.TestCase):
    def test_pass(self):
        r = run([finding(Status.PASS)])
        self.assertEqual(r["decision"], "eligible_for_human_review")
        self.assertFalse(r["approval"])
    def test_fail(self):
        self.assertEqual(run([finding(Status.FAIL)])["failed"], 1)
    def test_missing(self):
        for findings in ([], [Finding("R1", Status.PASS)]):
            self.assertEqual(run(findings)["counts"][Status.MISSING.value], 1)
    def test_conflict_persists(self):
        r = run([finding(Status.PASS), finding(Status.FAIL), finding(Status.PASS)])
        self.assertEqual(r["counts"][Status.CONFLICT.value], 1)
    def test_agent_failure(self):
        r = run([finding(Status.PASS)], agents={})
        self.assertEqual(r["execution_status"], Status.ERROR.value)
        self.assertEqual(r["decision"], "blocked")
    def test_metrics(self):
        r = run([finding(Status.PASS), finding(Status.FAIL, "R2")], rules=("R1","R2","R3"))
        self.assertAlmostEqual(r["coverage"], 2/3)
        self.assertAlmostEqual(r["compliance_rate"], 1/3)
        self.assertEqual(r["resolved_compliance_rate"], .5)
    def test_empty_rules(self):
        self.assertEqual(run(rules=())["decision"], "blocked")
    def test_advisory_conflict(self):
        agents = {name: lambda ctx: [] for name in AGENTS}
        agents["independent_review"] = lambda ctx: [finding(Status.FAIL)]
        self.assertEqual(run([finding(Status.PASS)], agents)["counts"][Status.CONFLICT.value], 1)

if __name__ == "__main__":
    unittest.main()
