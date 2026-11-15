"""Graph validation: self-links, cycles per relationship, and mixed 'waits on itself'."""
from __future__ import annotations

import sqlite3

import pytest

from tasksapp import graph
from tasksapp.graph import DEPENDS_ON, PART_OF, Edge, GraphError

from .conftest import count


# ---- pure rules (tasksapp/graph.py) -------------------------------------------------
def codes(edges):
    return [e.code for e in graph.validate(edges)]


def test_valid_graph_has_no_errors():
    # Design and Inspect are both part of Phase 1; Inspect waits on Design.
    edges = [Edge(PART_OF, "design", "phase1"), Edge(PART_OF, "inspect", "phase1"),
             Edge(DEPENDS_ON, "inspect", "design")]
    assert graph.validate(edges) == []


@pytest.mark.parametrize("kind", [PART_OF, DEPENDS_ON])
def test_self_link_rejected(kind):
    assert codes([Edge(kind, "a", "a")]) == ["self_link"]


def test_part_of_cycle_rejected_with_readable_path():
    errs = graph.validate([Edge(PART_OF, "a", "b"), Edge(PART_OF, "b", "c"),
                           Edge(PART_OF, "c", "a")])
    assert [e.code for e in errs] == ["cycle"]
    assert "subtask" in errs[0].message and "→" in errs[0].message
    assert errs[0].path[0] == errs[0].path[-1]


def test_depends_on_cycle_rejected():
    assert codes([Edge(DEPENDS_ON, "a", "b"), Edge(DEPENDS_ON, "b", "a")]) == ["cycle"]


def test_subtask_depending_on_its_own_parent_waits_on_itself():
    assert codes([Edge(PART_OF, "c", "p"), Edge(DEPENDS_ON, "c", "p")]) == ["waits_on_itself"]


def test_parent_depending_on_its_own_subtask_waits_on_itself():
    # Waiting is inherited, so the subtask would wait on itself through its parent.
    assert codes([Edge(PART_OF, "c", "p"), Edge(DEPENDS_ON, "p", "c")]) == ["waits_on_itself"]


def test_longer_mixed_chain_detected():
    # x waits on q; q is inside r; r waits on x  ->  q inherits "wait on x" and x waits on q.
    edges = [Edge(DEPENDS_ON, "x", "q"), Edge(PART_OF, "q", "r"), Edge(DEPENDS_ON, "r", "x")]
    assert codes(edges) == ["waits_on_itself"]


def test_closure_skips_shared_children():
    parents = {"a": ["p"], "b": ["p", "other"], "a1": ["a"]}
    children = {"p": ["a", "b"], "a": ["a1"]}
    owned = graph.closure({"p"}, lambda n: children.get(n, []), lambda n: parents.get(n, []))
    assert owned == {"p", "a", "a1"}           # 'b' is shared with 'other'


# ---- repository enforcement ---------------------------------------------------------
def test_repository_rejects_self_link(repo, make):
    t = make("Solo")
    with pytest.raises(GraphError) as exc:
        repo.add_subtask(t.id, t.id)
    assert exc.value.code == "self_link"


def test_repository_rejects_part_of_cycle(repo, make):
    a, b, c = make("A"), make("B"), make("C")
    repo.add_subtask(b.id, a.id)      # A part of B
    repo.add_subtask(c.id, b.id)      # B part of C
    with pytest.raises(GraphError) as exc:
        repo.add_subtask(a.id, c.id)  # C part of A  -> cycle
    assert exc.value.code == "cycle"
    assert "A" in exc.value.message and "C" in exc.value.message
    assert count(repo, "task_links") == 2          # nothing written


def test_repository_rejects_dependency_cycle(repo, make):
    a, b = make("A"), make("B")
    repo.add_dependency(a.id, b.id)
    with pytest.raises(GraphError) as exc:
        repo.add_dependency(b.id, a.id)
    assert exc.value.code == "cycle"


def test_repository_rejects_mixed_cycle(repo, make):
    phase, inspect = make("Build phase one"), make("Inspect the room")
    repo.add_subtask(phase.id, inspect.id)
    with pytest.raises(GraphError) as exc:
        repo.add_dependency(inspect.id, phase.id)
    assert exc.value.code == "waits_on_itself"


def test_example_from_spec_is_allowed(repo, make):
    phase, design, inspect = make("Build phase one"), make("Design the room"), make("Inspect the room")
    repo.add_subtask(phase.id, design.id)
    repo.add_subtask(phase.id, inspect.id)
    repo.add_dependency(inspect.id, design.id)
    assert [t.title for t in repo.get_subtasks(phase.id)] == ["Design the room", "Inspect the room"]
    assert [t.title for t in repo.get_prerequisites(inspect.id)] == ["Design the room"]
    assert [t.title for t in repo.get_dependents(design.id)] == ["Inspect the room"]


def test_duplicate_link_is_a_noop(repo, make):
    p, c = make("P"), make("C")
    assert repo.add_subtask(p.id, c.id) is True
    assert repo.add_subtask(p.id, c.id) is False
    assert count(repo, "task_links") == 1


def test_link_to_missing_task_rejected(repo, make):
    t = make("Real")
    with pytest.raises(GraphError) as exc:
        repo.add_dependency(t.id, 9999)
    assert exc.value.code == "missing"


def test_schema_enforces_links_even_without_repository(repo, make):
    a, b = make("A"), make("B")
    ins = ("INSERT INTO task_links (from_task_id, to_task_id, kind, created_at) "
           "VALUES (?, ?, ?, '2026-01-01T00:00:00')")
    with pytest.raises(sqlite3.IntegrityError):              # self-link CHECK
        repo.conn.execute(ins, (a.id, a.id, "part_of"))
    with pytest.raises(sqlite3.IntegrityError):              # unknown kind CHECK
        repo.conn.execute(ins, (a.id, b.id, "blocks"))
    with pytest.raises(sqlite3.IntegrityError):              # foreign key
        repo.conn.execute(ins, (a.id, 9999, "part_of"))
    repo.conn.execute(ins, (a.id, b.id, "part_of"))
    with pytest.raises(sqlite3.IntegrityError):              # unique link
        repo.conn.execute(ins, (a.id, b.id, "part_of"))
    repo.conn.rollback()


def test_link_candidates_never_offer_invalid_choices(repo, make):
    phase, design, inspect, other = (make("Phase"), make("Design"), make("Inspect"), make("Other"))
    repo.add_subtask(phase.id, design.id)
    repo.add_subtask(phase.id, inspect.id)
    # Inspect can't depend on its own parent; it can depend on its sibling.
    prereqs = {t.title for t in repo.link_candidates(inspect.id, "prerequisite")}
    assert "Phase" not in prereqs and {"Design", "Other"} <= prereqs
    # Phase can't become a subtask of its own subtask.
    parents = {t.title for t in repo.link_candidates(phase.id, "parent")}
    assert "Design" not in parents and "Other" in parents


def test_shared_subtask_is_one_task(repo, make):
    p1, p2 = make("Phase one"), make("Phase two")
    shared = repo.create_subtask(p1.id, "Order materials")
    repo.add_subtask(p2.id, shared.id)
    assert [t.id for t in repo.get_subtasks(p1.id)] == [shared.id]
    assert [t.id for t in repo.get_subtasks(p2.id)] == [shared.id]
    assert {r.title for r in repo.get_task(shared.id).parents} == {"Phase one", "Phase two"}
    repo.complete_task(shared.id)
    assert repo.get_subtasks(p1.id)[0].is_completed
    assert repo.get_subtasks(p2.id)[0].is_completed


def test_transaction_rolls_back_everything(repo, make):
    before = count(repo, "tasks")
    with pytest.raises(RuntimeError):
        with repo.transaction():
            p = repo.create_task("Inside", None)
            repo.create_subtask(p.id, "Nested")
            raise RuntimeError("boom")
    assert count(repo, "tasks") == before
    assert count(repo, "task_links") == 0
