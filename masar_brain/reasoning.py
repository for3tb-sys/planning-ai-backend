"""Deterministic task planning with optional provider-neutral advisory reasoning."""
from dataclasses import dataclass
from typing import Callable
import json

@dataclass(frozen=True)
class Task:
    id: str
    question: str
    dependencies: tuple[str, ...] = ()

def plan(tasks):
    tasks = tuple(tasks)
    if len(tasks) > 256:
        raise ValueError("Task limit exceeded")
    index = {t.id:t for t in tasks}
    if len(index) != len(tasks) or any(not t.id or not t.question for t in tasks):
        raise ValueError("Invalid or duplicate task")
    ordered, done, active = [], set(), set()
    def visit(key):
        if key in done:
            return
        if key in active or key not in index:
            raise ValueError("Cyclic or unknown dependency")
        active.add(key)
        for dep in index[key].dependencies:
            visit(dep)
        active.remove(key)
        done.add(key)
        ordered.append(index[key])
    for key in index:
        visit(key)
    return ordered

def reason(tasks, context, primary, critic):
    """Advisory only. No generated assertion becomes deterministic evidence."""
    ordered = plan(tasks)
    if len(json.dumps(context, ensure_ascii=False)) > 200000:
        raise ValueError("Context limit exceeded")
    results = {}
    for task in ordered:
        if any(results[d]["status"] != "reviewed" for d in task.dependencies):
            results[task.id] = {"status":"blocked_dependency"}
            continue
        try:
            payload = {"context":context,"dependencies":{d:results[d] for d in task.dependencies}}
            draft = primary.reason(task.question,payload)
            if not isinstance(draft,str) or not draft.strip() or len(draft)>16000:
                raise ValueError("Invalid advisory output")
            review = critic.reason("Identify unsupported assertions, missing evidence and contradictions.",
                                  {"question":task.question,"draft":draft,"context":context})
            if not isinstance(review,str) or not review.strip() or len(review)>16000:
                raise ValueError("Invalid critique")
            results[task.id] = {"status":"reviewed","draft":draft,"critique":review}
        except Exception:
            results[task.id] = {"status":"incomplete"}
    return {"advisory_only":True,"approval":False,"results":results}
