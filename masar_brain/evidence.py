"""Masar-owned domain contracts; independent of any language model provider."""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from .core import Finding, Status

@dataclass(frozen=True)
class Rule:
    id: str
    document_id: str
    article: str
    jurisdiction: str
    effective_from: date
    effective_until: date | None
    metric: str
    unit: str
    operator: str
    threshold: Decimal

@dataclass(frozen=True)
class Measurement:
    id: str
    plan_id: str
    feature_id: str
    metric: str
    unit: str
    value: Decimal

class EvidenceRegistry:
    """Populate only from trusted ingestion, never directly from agent output."""
    def __init__(self, rules, measurements):
        self.rules = self._index(rules)
        self.measurements = self._index(measurements)

    @staticmethod
    def _index(items):
        result = {}
        for item in items:
            if not item.id or item.id in result:
                raise ValueError("Empty or duplicate evidence identifier")
            result[item.id] = item
        return result

    def evaluate(self, rule_id, measurement_id, *, plan_id, jurisdiction, as_of):
        rule = self.rules.get(rule_id)
        m = self.measurements.get(measurement_id)
        def missing(reason):
            return Finding(rule_id, Status.MISSING, explanation=reason)
        if rule is None or m is None:
            return missing("Evidence absent from registry")
        if not rule.document_id or not rule.article:
            return missing("Incomplete regulatory provenance")
        if rule.jurisdiction != jurisdiction or as_of < rule.effective_from or (
            rule.effective_until is not None and as_of >= rule.effective_until
        ):
            return missing("Rule applicability not established")
        if m.plan_id != plan_id or not m.feature_id or m.metric != rule.metric or m.unit != rule.unit:
            return missing("Measurement scope or unit mismatch")
        try:
            v, t = Decimal(m.value), Decimal(rule.threshold)
            if not v.is_finite() or not t.is_finite():
                return missing("Non-finite numeric evidence")
            operations = {">=": lambda: v >= t, "<=": lambda: v <= t, "==": lambda: v == t}
            if rule.operator not in operations:
                return missing("Unsupported operator")
            passed = operations[rule.operator]()
        except (InvalidOperation, ValueError, TypeError):
            return missing("Invalid numeric evidence")
        return Finding(rule_id, Status.PASS if passed else Status.FAIL,
                       m.id, rule.id, f"{v} {rule.operator} {t} {rule.unit}")
