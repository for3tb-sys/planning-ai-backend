"""Regulatory graph: relationships never silently override legal obligations."""
from dataclasses import dataclass
from enum import Enum
from collections import deque
from datetime import date

class Relation(str, Enum):
    RELATED = "related"
    DEPENDS_ON = "depends_on"
    EXCEPTION = "exception"
    CONFLICT = "conflict"
    SUPERSEDES = "supersedes"

@dataclass(frozen=True)
class Edge:
    source: str
    target: str
    relation: Relation
    reference: str
    jurisdiction: str
    effective_from: date | None = None
    effective_until: date | None = None
    reviewer: str = ""
    condition: str = ""

class KnowledgeGraph:
    def __init__(self, nodes, edges=()):
        self._nodes = frozenset(nodes)
        if not self._nodes or any(not isinstance(n,str) or not n.strip() for n in self._nodes):
            raise ValueError("Invalid graph nodes")
        self._edges = []
        self._adj = {n:[] for n in self._nodes}
        for edge in edges:
            self.add(edge)

    def add(self, edge):
        if not isinstance(edge, Edge) or not isinstance(edge.relation, Relation):
            raise ValueError("Invalid relationship")
        if edge.source not in self._nodes or edge.target not in self._nodes or edge.source == edge.target:
            raise ValueError("Unknown endpoint or self relation")
        if not edge.reference.strip() or not edge.jurisdiction.strip():
            raise ValueError("Missing provenance")
        if edge.effective_until and (not edge.effective_from or edge.effective_until <= edge.effective_from):
            raise ValueError("Invalid validity interval")
        if edge in self._edges:
            raise ValueError("Duplicate relationship")
        if edge.relation in (Relation.DEPENDS_ON, Relation.SUPERSEDES):
            pending, seen = [edge.target], set()
            while pending:
                node = pending.pop()
                if node == edge.source:
                    raise ValueError("Cyclic directed relationship")
                if node in seen:
                    continue
                seen.add(node)
                pending.extend(e.target for e in self._adj[node] if e.source == node and e.relation == edge.relation)
        self._edges.append(edge)
        self._adj[edge.source].append(edge)
        self._adj[edge.target].append(edge)

    @staticmethod
    def state(edge, jurisdiction, as_of):
        if edge.jurisdiction != jurisdiction:
            return "outside_scope"
        if edge.effective_from and as_of < edge.effective_from:
            return "outside_scope"
        if edge.effective_until and as_of >= edge.effective_until:
            return "outside_scope"
        if not edge.reviewer.strip() or edge.effective_from is None:
            return "unverified"
        if edge.relation == Relation.EXCEPTION:
            return "condition_requires_evidence"
        return "reviewed_relationship"

    def neighborhood(self, root, *, jurisdiction, as_of, depth=2, limit=100):
        if root not in self._nodes or not jurisdiction or not isinstance(as_of,date):
            raise ValueError("Invalid graph query")
        if not 0 <= depth <= 8 or not 1 <= limit <= 1000:
            raise ValueError("Traversal bounds exceeded")
        queue, seen, emitted = deque([(root,0)]), {root}, set()
        rows = []
        while queue:
            node, distance = queue.popleft()
            if distance >= depth:
                continue
            for e in self._adj[node]:
                state = self.state(e,jurisdiction,as_of)
                if state == "outside_scope":
                    continue
                if e not in emitted:
                    if len(rows) >= limit:
                        return {"relations":rows,"truncated":True,"approval":False}
                    emitted.add(e)
                    rows.append({"edge":e,"state":state})
                other = e.target if e.source == node else e.source
                if other not in seen:
                    seen.add(other)
                    queue.append((other,distance+1))
        return {"relations":rows,"truncated":False,"approval":False}

    def review_flags(self, root, *, jurisdiction, as_of):
        result = self.neighborhood(root,jurisdiction=jurisdiction,as_of=as_of,depth=1,limit=1000)
        flags = [r for r in result["relations"] if r["edge"].relation in
                 (Relation.CONFLICT,Relation.EXCEPTION,Relation.SUPERSEDES,Relation.DEPENDS_ON)]
        return {"requires_review":bool(flags) or result["truncated"],"flags":flags,
                "truncated":result["truncated"],"automatic_override":False}
