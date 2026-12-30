"""Provider-independent urban graph extensions. All inference is advisory."""
from dataclasses import dataclass
from enum import Enum
from datetime import date
from math import isfinite
from .knowledge import tokens
from .knowledge_graph import Relation

class Kind(str, Enum):
    RULE="rule"
    DOCUMENT="document"
    PARCEL="parcel"
    ROAD="road"
    LAND_USE="land_use"
    SERVICE="service"
    PLAN="plan"
    EVIDENCE="evidence"
    JURISDICTION="jurisdiction"

@dataclass(frozen=True)
class Concept:
    id: str
    kind: Kind
    label: str
    aliases: tuple[str,...]=()

class Ontology:
    def __init__(self, concepts):
        self.concepts={}
        for c in concepts:
            if not isinstance(c.kind,Kind) or not c.id.strip() or not c.label.strip() or c.id in self.concepts:
                raise ValueError("Invalid concept")
            self.concepts[c.id]=c
    def resolve(self, text, kind=None):
        q=set(tokens(text))
        matches=[]
        for c in self.concepts.values():
            if kind is not None and c.kind!=kind:
                continue
            terms=[set(tokens(s)) for s in (c.label,*c.aliases)]
            score=max((len(q&t)/len(q|t) if q|t else 0 for t in terms),default=0)
            if score:
                matches.append((score,c.id))
        return sorted(matches,key=lambda x:(-x[0],x[1]))

@dataclass(frozen=True)
class Authority:
    document_id: str
    jurisdiction: str
    rank: int
    reference: str
    reviewer: str
    start: date
    end: date | None=None

def active(record, jurisdiction, as_of):
    if record.end is not None and record.end<=record.start:
        raise ValueError("Invalid validity interval")
    return record.jurisdiction==jurisdiction and record.start<=as_of and (record.end is None or as_of<record.end)

def hierarchy(records, jurisdiction, as_of):
    """Rank is supplied by an authorized reviewer, never inferred from title."""
    valid=[r for r in records if active(r,jurisdiction,as_of) and r.reference.strip() and r.reviewer.strip()]
    return {"candidates":sorted(valid,key=lambda r:(-r.rank,r.document_id)),
            "automatic_override":False,"requires_review":True}

def temporal_diff(records, jurisdiction, before, after):
    if after<before:
        raise ValueError("Reversed timeline")
    a={r for r in records if active(r,jurisdiction,before)}
    b={r for r in records if active(r,jurisdiction,after)}
    key=lambda r:(r.document_id,r.start,r.rank,r.reference)
    return {"added":sorted(b-a,key=key),"removed":sorted(a-b,key=key),"unchanged":sorted(a&b,key=key)}

def spatial_relation(a,b,*,crs_a,crs_b):
    """Shapely geometry inputs; no silent CRS conversion."""
    if not crs_a or crs_a!=crs_b:
        raise ValueError("Matching explicit CRS required")
    for g in (a,b):
        if g.is_empty or not g.is_valid or not all(isfinite(x) for x in g.bounds):
            raise ValueError("Invalid geometry")
    return {"intersects":a.intersects(b),"touches":a.touches(b),
            "contains":a.contains(b),"within":a.within(b),"overlaps":a.overlaps(b),
            "crs":crs_a,"advisory_only":True}

def infer(graph, root, *, jurisdiction, as_of):
    result=graph.neighborhood(root,jurisdiction=jurisdiction,as_of=as_of,depth=4,limit=500)
    candidates=[]
    for row in result["relations"]:
        e=row["edge"]
        if e.relation in (Relation.DEPENDS_ON,Relation.CONFLICT,Relation.EXCEPTION,Relation.SUPERSEDES):
            candidates.append({"source":e.source,"target":e.target,"relation":e.relation.value,
                               "reference":e.reference,"state":row["state"]})
    return {"candidates":candidates,"truncated":result["truncated"],"advisory_only":True,
            "automatic_override":False}

def graph_rag(index,graph,query,*,jurisdiction,as_of,route=None,limit=10):
    hits=index.search(query,limit=limit,route=route)
    evidence=[]
    for hit in hits:
        key=str(hit["rule"]["معرف القاعدة"]).strip()
        try:
            relations=infer(graph,key,jurisdiction=jurisdiction,as_of=as_of)
        except ValueError:
            relations={"candidates":[],"graph_unavailable":True}
        related=[]
        for edge in relations["candidates"]:
            for candidate in (edge["source"],edge["target"]):
                if candidate==key or any(x["معرف القاعدة"]==candidate for x in related):
                    continue
                try:
                    related.append(index.get(candidate))
                except KeyError:
                    continue
                if len(related)>=20:
                    break
            if len(related)>=20:
                break
        evidence.append({"retrieved":hit,"relations":relations,"related_rules":related})
    return {"evidence":evidence,"advisory_only":True,"approval":False}
