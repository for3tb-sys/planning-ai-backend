"""Masar Brain screening; never issues statutory approval."""
from dataclasses import dataclass
from enum import Enum
from typing import Callable

class Status(str, Enum):
    PASS = "COMPLIANT"
    FAIL = "NON_COMPLIANT"
    MISSING = "INSUFFICIENT_DATA"
    CONFLICT = "CONFLICT_DETECTED"
    ERROR = "INCOMPLETE"

LABELS = {
    Status.PASS: "مطابق للاشتراط المحدد",
    Status.FAIL: "غير مطابق",
    Status.MISSING: "غير مطابق لوجود نقص في البيانات",
    Status.CONFLICT: "يحتاج تحققًا",
    Status.ERROR: "نتيجة غير مكتملة",
}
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
    if not isinstance(finding, Finding) or not isinstance(finding.status, Status):
        raise ValueError("Invalid finding")
    if finding.status in (Status.PASS, Status.FAIL) and not (
        finding.geometry_ref.strip() and finding.source_ref.strip()
    ):
        return Finding(finding.rule_id, Status.MISSING, explanation="Missing evidence references")
    return finding

def orchestrate(context: dict, agents: dict[str, Callable], required_rules: tuple[str,...]):
    required = tuple(dict.fromkeys(required_rules))
    checks = {}
    for raw in context.get("deterministic_findings", ()):
        f = verified(raw)
        checks.setdefault(f.rule_id, []).append(f)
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
    results = []
    for rule in required:
        candidates = checks.get(rule, [])
        statuses = {f.status for f in candidates}
        if len(statuses) > 1:
            f = Finding(rule, Status.CONFLICT, explanation="Conflicting deterministic results")
        elif candidates:
            f = candidates[0]
        else:
            f = Finding(rule, Status.MISSING, explanation="Required check absent")
        advisory = [a for review in reviews.values() for a in review["findings"] if a.rule_id == rule]
        if f.status in (Status.PASS, Status.FAIL) and any(
            a.status in (Status.PASS, Status.FAIL) and a.status != f.status for a in advisory
        ):
            f = Finding(rule, Status.CONFLICT, explanation="Advisory review disagrees with check")
        results.append(f)
    counts = {s.value:sum(f.status == s for f in results) for s in Status}
    passed, failed = counts[Status.PASS.value], counts[Status.FAIL.value]
    n = len(required)
    agents_complete = all(r["status"] == "completed" for r in reviews.values())
    ready = bool(n) and passed == n and agents_complete and not any(
        f.status != Status.PASS for r in reviews.values() for f in r["findings"])
    return {"decision":"eligible_for_human_review" if ready else "blocked",
            "approval":False,"required_count":n,"counts":counts,"passed":passed,"failed":failed,
            "unknown":n-passed-failed,"coverage":(passed+failed)/n if n else None,
            "compliance_rate":passed/n if n else None,
            "resolved_compliance_rate":passed/(passed+failed) if passed+failed else None,
            "agents_complete":agents_complete,
            "execution_status":"completed" if agents_complete else Status.ERROR.value,
            "findings":results,"agent_reviews":reviews,"audit_inputs":checks}
