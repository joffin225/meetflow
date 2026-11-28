from datetime import date

from backend.services.dependency_service import Dep, TaskNode, validate_plan

TODAY = date(2026, 11, 25)


def _tasks(**deadlines):
    return {k: TaskNode(task_id=k, description=k, owner="Asha", deadline=v, created=TODAY) for k, v in deadlines.items()}


def test_linear_chain_sequence_and_schedule():
    tasks = _tasks(collect=date(2026, 11, 30), clean=date(2026, 12, 5), analyse=date(2026, 12, 12))
    rep = validate_plan(tasks, [Dep("clean", "collect", "explicit"), Dep("analyse", "clean")], today=TODAY)
    assert rep.is_dag and rep.sequence == {"collect": 1, "clean": 2, "analyse": 3}
    assert rep.schedule["clean"]["start_date"] == "2026-11-30"
    assert not [i for i in rep.issues if i["severity"] == "error"]


def test_cycle_detected_and_broken_preferring_inferred_edges():
    tasks = _tasks(a=None, b=None, c=None)
    deps = [Dep("b", "a", "explicit"), Dep("c", "b", "explicit"), Dep("a", "c", "inferred")]
    rep = validate_plan(tasks, deps, today=TODAY)
    assert not rep.is_dag
    assert any(i["type"] == "cycle" for i in rep.issues)
    assert [(d.task_id, d.depends_on, d.kind) for d in rep.removed_dependencies] == [("a", "c", "inferred")]
    assert rep.sequence == {"a": 1, "b": 2, "c": 3}


def test_invalid_reference_and_unapproved_prerequisite():
    tasks = _tasks(a=None)
    rep = validate_plan(tasks, [Dep("a", "ghost"), Dep("a", "pending1")], today=TODAY, known_unapproved={"pending1"})
    types = {i["type"] for i in rep.issues}
    assert "invalid_reference" in types and "missing_prerequisite" in types


def test_contradictory_schedule_and_infeasible_deadline():
    tasks = _tasks(first=date(2026, 12, 10), second=date(2026, 12, 1))
    rep = validate_plan(tasks, [Dep("second", "first")], today=TODAY)
    types = {i["type"] for i in rep.issues}
    assert {"contradictory_schedule", "infeasible_deadline"} <= types


def test_unassigned_overdue_and_overloaded():
    tasks = {f"t{i}": TaskNode(f"t{i}", "x", "Ravi", date(2026, 12, 20)) for i in range(7)}
    tasks["late"] = TaskNode("late", "x", "Unassigned", date(2026, 11, 1))
    rep = validate_plan(tasks, [], today=TODAY, overload_threshold=5)
    types = {i["type"] for i in rep.issues}
    assert {"unassigned_owner", "overdue", "overloaded_owner"} <= types


def test_self_dependency_rejected():
    rep = validate_plan(_tasks(a=None), [Dep("a", "a")], today=TODAY)
    assert rep.issues[0]["type"] == "invalid_reference"
