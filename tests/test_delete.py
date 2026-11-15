"""Deleting tasks and lists with shared subtasks, dependents and recurrence."""
from __future__ import annotations

from datetime import date

from .conftest import count


def exists(repo, task) -> bool:
    return repo.get_task(task.id) is not None


def test_delete_list_no_longer_wipes_unrelated_tasks(repo, make):
    # Regression: tasks added from smart views have no list membership. Deleting an
    # unrelated (even empty) list used to delete every one of them.
    loose = make("Call the plumber", due_date=date.today())
    scratch = repo.create_list("Scratch")
    repo.delete_list(scratch.id)
    assert exists(repo, loose)


def test_delete_list_removes_its_tasks_and_their_owned_subtasks(repo, make):
    reno = repo.create_list("Renovation", kind="project")
    work = repo.create_list("Work")
    phase = make("Build phase one", list_id=reno.id)
    owned = repo.create_subtask(phase.id, "Design the room")
    nested = repo.create_subtask(owned.id, "Sketch layout")
    in_list = repo.create_subtask(phase.id, "Order tiles")
    repo.add_task_to_list(in_list.id, work.id)                  # also lives in Work
    other_parent = make("Kitchen plan", list_id=work.id)
    shared = repo.create_subtask(phase.id, "Hire electrician")
    repo.add_subtask(other_parent.id, shared.id)                # shared with Kitchen plan
    keeper = make("Report", list_id=reno.id)
    repo.add_task_to_list(keeper.id, work.id)                   # in both lists

    repo.delete_list(reno.id)

    assert not exists(repo, phase)
    assert not exists(repo, owned) and not exists(repo, nested)
    for survivor in (in_list, shared, other_parent, keeper):
        assert exists(repo, survivor)
    assert repo.get_task(shared.id).parents[0].title == "Kitchen plan"


def test_delete_list_keeps_member_that_is_a_subtask_elsewhere(repo, make):
    reno = repo.create_list("Renovation", kind="project")
    parent = make("Big goal")                                    # not in the list
    sub = make("Step", list_id=reno.id)
    repo.add_subtask(parent.id, sub.id)
    repo.delete_list(reno.id)
    assert exists(repo, sub)                                     # still lives under Big goal


def test_delete_task_keeps_subtasks_by_default_and_unblocks_dependents(repo, make):
    phase = make("Phase")
    sub = repo.create_subtask(phase.id, "Sub")
    waiter = make("Waits on phase")
    repo.add_dependency(waiter.id, phase.id)
    assert repo.get_task(waiter.id).is_blocked

    repo.delete_task(phase.id)
    assert exists(repo, sub) and repo.get_task(sub.id).parents == []
    assert not repo.get_task(waiter.id).is_blocked              # prerequisite is gone
    assert count(repo, "task_links") == 0


def test_delete_task_with_subtasks_spares_shared_and_listed(repo, make):
    work = repo.create_list("Work")
    phase = make("Phase")
    owned = repo.create_subtask(phase.id, "Owned")
    deep = repo.create_subtask(owned.id, "Owned deeper")
    listed = repo.create_subtask(phase.id, "Listed")
    repo.add_task_to_list(listed.id, work.id)
    other = make("Other parent")
    shared = repo.create_subtask(phase.id, "Shared")
    repo.add_subtask(other.id, shared.id)

    impact = repo.preview_delete(phase.id)
    assert {t.title for t in impact.owned_subtasks} == {"Owned", "Owned deeper"}
    assert {t.title for t in impact.kept_subtasks} == {"Listed", "Shared"}

    repo.delete_task(phase.id, with_subtasks=True)
    assert not exists(repo, phase) and not exists(repo, owned) and not exists(repo, deep)
    assert exists(repo, listed) and exists(repo, shared)


def test_preview_lists_dependents(repo, make):
    design, inspect = make("Design"), make("Inspect")
    repo.add_dependency(inspect.id, design.id)
    assert [t.title for t in repo.preview_delete(design.id).dependents] == ["Inspect"]


def test_deleting_a_recurring_task_removes_its_recurrence(repo, make):
    t = make("Daily", due_date=date.today())
    repo.set_recurrence(t.id, "daily", 1)
    assert count(repo, "recurrences") == 1
    repo.delete_task(t.id)
    assert count(repo, "recurrences") == 0
