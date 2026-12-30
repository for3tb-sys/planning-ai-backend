"""Masar Brain: independent orchestration contract, no external API calls."""
from dataclasses import dataclass
from enum import Enum
from typing import Callable

class Status(str, Enum):
    PASS = "pass"
    FAIL = "fail"
    UNKNOWN = "needs_review"
    ERROR = "error"

AGENTS = ("quality","plan_understanding","regulations","land_use","mobility",
          "infrastructure","environment","public_services","urban_design","independent_review")

@dataclass(frozen=True)
class Finding:
    rule_id: str
    status: Status
    geometry_ref: str = ""
    source_ref: str = ""
    explanation: str = ""

def verified(finding):
    if finding.status in (Status.PASS, Status.FAIL) and not (
        finding.geometry_ref.strip() and finding.source_ref.strip()
    ):
        return Finding(finding.rule_id, Status.UNKNOWN, explanation="Missing evidence")
    return finding

def orchestrate(context: dict, agents: dict[str, Callable], required_rules: tuple[str,...]):
    """Agent findings are advisory. Only trusted deterministic checks determine screening."""
    checks = {}
    for raw in context.get("deterministic_findings", ()):
        f = verified(raw)
        if f.rule_id in checks and checks[f.rule_id] != f:
            checks[f.rule_id] = Finding(f.rule_id, Status.UNKNOWN, explanation="Conflicting evidence")
        else:
            checks[f.rule_id] = f
    reviews = {}
    for name in AGENTS:
        try:
            if name not in agents:
                reviews[name] = {"status":"unavailable","findings":[]}
                continue
            findings = [verified(f) for f in agents[name](context)]
            reviews[name] = {"status":"completed","findings":findings}
        except Exception:
            reviews[name] = {"status":"error","findings":[]}
    required = tuple(dict.fromkeys(required_rules))
    results = [checks.get(rule, Finding(rule, Status.UNKNOWN, explanation="No check")) for rule in required]
    passed = sum(f.status == Status.PASS for f in results)
    failed = sum(f.status == Status.FAIL for f in results)
    unknown = len(results)-passed-failed
    ready = bool(required) and passed == len(required) and all(
        review["status"] == "completed" for review in reviews.values()
    ) and not any(f.status != Status.PASS for review in reviews.values() for f in review["findings"])
    return {"decision":"eligible_for_human_review" if ready else "blocked" if failed else "needs_review",
            "approval":False,"required_count":len(required),"passed":passed,"failed":failed,
            "unknown":unknown,"coverage":(passed+failed)/len(required) if required else None,
            "findings":results,"agent_reviews":reviews}
