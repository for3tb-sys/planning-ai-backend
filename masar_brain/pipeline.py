"""Trusted screening entry point. Agent output cannot supply deterministic checks."""
from dataclasses import dataclass
from datetime import date
from .core import Finding, Status, orchestrate
from .evidence import EvidenceRegistry

@dataclass(frozen=True)
class Check:
    rule_id: str
    measurement_id: str

def screen(registry: EvidenceRegistry, checks, required_rules, *, plan_id: str,
           jurisdiction: str, as_of: date, agents):
    required = tuple(dict.fromkeys(required_rules))
    if not plan_id or not jurisdiction or not isinstance(as_of, date):
        raise ValueError("Explicit plan, jurisdiction and assessment date required")
    findings = []
    for check in checks:
        if check.rule_id not in required:
            raise ValueError("Check outside required scope")
        findings.append(registry.evaluate(check.rule_id, check.measurement_id,
                        plan_id=plan_id, jurisdiction=jurisdiction, as_of=as_of))
    context = {"plan_id":plan_id,"jurisdiction":jurisdiction,
               "as_of":as_of.isoformat(),"deterministic_findings":tuple(findings)}
    result = orchestrate(context, agents, required)
    # Empty agent output is not evidence of completed review.
    empty = [name for name, review in result["agent_reviews"].items()
             if review["status"] == "completed" and not review["findings"]]
    if empty:
        result["decision"] = "blocked"
        result["agents_complete"] = False
        result["execution_status"] = Status.ERROR.value
    result["empty_agent_reviews"] = empty
    return result
