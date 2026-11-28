"""Dependency-graph validation and scheduling with NetworkX (spec 6.3).

Detects: cycles, invalid task references, missing prerequisites, contradictory scheduling,
unassigned owners, missing/infeasible deadlines and overloaded owners. Produces a topological
sequence and a schedule for the Gantt view.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

import networkx as nx

DEFAULT_TASK_DAYS = 3


@dataclass
class TaskNode:
    task_id: str
    description: str
    owner: str
    deadline: date | None
    status: str = "todo"
    created: date | None = None


@dataclass
class Dep:
    task_id: str
    depends_on: str
    kind: str = "inferred"  # explicit | inferred
    rationale: str | None = None


@dataclass
class ValidationReport:
    issues: list[dict] = field(default_factory=list)
    sequence: dict[str, int] = field(default_factory=dict)
    schedule: dict[str, dict] = field(default_factory=dict)
    valid_dependencies: list[Dep] = field(default_factory=list)
    removed_dependencies: list[Dep] = field(default_factory=list)
    is_dag: bool = True

    def add(self, type_: str, severity: str, message: str, task_ids: list[str] | None = None):
        self.issues.append({"type": type_, "severity": severity, "message": message, "task_ids": task_ids or []})

    def to_dict(self) -> dict:
        return {
            "is_dag": self.is_dag,
            "error_count": sum(1 for i in self.issues if i["severity"] == "error"),
            "warning_count": sum(1 for i in self.issues if i["severity"] == "warning"),
            "issues": self.issues,
            "removed_dependencies": [d.__dict__ for d in self.removed_dependencies],
        }


def validate_plan(tasks: dict[str, TaskNode], deps: list[Dep], *, today: date,
                  known_unapproved: set[str] | None = None, overload_threshold: int = 5) -> ValidationReport:
    rep = ValidationReport()
    known_unapproved = known_unapproved or set()
    g = nx.DiGraph()
    g.add_nodes_from(tasks)

    seen = set()
    for d in deps:
        key = (d.depends_on, d.task_id)
        if key in seen:
            continue
        seen.add(key)
        if d.task_id == d.depends_on:
            rep.add("invalid_reference", "error", f"{d.task_id} depends on itself", [d.task_id])
            continue
        missing = [t for t in (d.task_id, d.depends_on) if t not in tasks]
        if missing:
            for m in missing:
                if m in known_unapproved:
                    rep.add("missing_prerequisite", "warning",
                            f"{d.task_id} depends on {m}, which is not an approved task", [d.task_id, m])
                else:
                    rep.add("invalid_reference", "error", f"Dependency references unknown task {m}", [m])
            continue
        g.add_edge(d.depends_on, d.task_id, kind=d.kind, rationale=d.rationale)

    # cycles: report, then break them (inferred edges first) so a schedule can still be produced
    cycles = list(nx.simple_cycles(g))
    if cycles:
        rep.is_dag = False
        for cyc in cycles[:20]:
            rep.add("cycle", "error", "Cyclic dependency: " + " -> ".join(cyc + [cyc[0]]), list(cyc))
        while True:
            try:
                cycle_edges = nx.find_cycle(g)
            except nx.NetworkXNoCycle:
                break
            edges = [(u, v) for u, v, *_ in cycle_edges]
            edges.sort(key=lambda e: 0 if g.edges[e].get("kind") == "inferred" else 1)
            u, v = edges[0]
            rep.removed_dependencies.append(Dep(task_id=v, depends_on=u, kind=g.edges[u, v].get("kind", "inferred"),
                                                rationale="removed to break a cycle"))
            g.remove_edge(u, v)

    rep.valid_dependencies = [Dep(task_id=v, depends_on=u, kind=a.get("kind", "inferred"), rationale=a.get("rationale"))
                              for u, v, a in g.edges(data=True)]

    for i, generation in enumerate(nx.topological_generations(g), start=1):
        for t in sorted(generation):
            rep.sequence[t] = i

    for u, v in g.edges():
        du, dv = tasks[u].deadline, tasks[v].deadline
        if du and dv and dv < du:
            rep.add("contradictory_schedule", "error",
                    f"{v} is due {dv} but its prerequisite {u} is due later ({du})", [u, v])

    for t in tasks.values():
        if t.owner in (None, "", "Unassigned"):
            rep.add("unassigned_owner", "warning", f"{t.task_id} has no owner", [t.task_id])
        if t.deadline is None:
            rep.add("missing_deadline", "warning", f"{t.task_id} has no deadline", [t.task_id])
        elif t.deadline < today and t.status != "done":
            rep.add("overdue", "warning", f"{t.task_id} was due {t.deadline} and is not done", [t.task_id])

    by_owner: dict[str, list[str]] = {}
    for t in tasks.values():
        if t.owner not in (None, "", "Unassigned") and t.status != "done":
            by_owner.setdefault(t.owner, []).append(t.task_id)
    for owner, ids in by_owner.items():
        if len(ids) > overload_threshold:
            rep.add("overloaded_owner", "warning", f"{owner} owns {len(ids)} open tasks", ids)

    rep.schedule = _schedule(tasks, g, today)
    for tid, s in rep.schedule.items():
        if s["infeasible"]:
            rep.add("infeasible_deadline", "error",
                    f"{tid} cannot start until {s['start_date']} (after prerequisites) but is due {tasks[tid].deadline}", [tid])
    return rep


def _schedule(tasks: dict[str, TaskNode], g: nx.DiGraph, today: date) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for tid in nx.topological_sort(g):
        t = tasks[tid]
        prereq_ends = [date.fromisoformat(out[p]["end_date"]) for p in g.predecessors(tid) if p in out]
        start = max(prereq_ends) if prereq_ends else (t.created or today)
        estimated = t.deadline is None
        end = t.deadline or start + timedelta(days=DEFAULT_TASK_DAYS)
        infeasible = bool(prereq_ends) and t.deadline is not None and max(prereq_ends) > t.deadline
        if start >= end:
            start = end - timedelta(days=1)
        out[tid] = {"start_date": start.isoformat(), "end_date": end.isoformat(),
                    "schedule_estimated": estimated, "infeasible": infeasible}
    return out
