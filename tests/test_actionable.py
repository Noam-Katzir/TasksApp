"""The actionable ("Next up") query and dependency satisfaction."""
from __future__ import annotations

from datetime import date, timedelta


def titles(tasks):
    return [t.title for t in tasks]


def build_phase(repo, make):
    phase = make("Build phase one")
    design = repo.create_subtask(phase.id, "Design the room")
    inspect = repo.create_subtask(phase.id, "Inspect the room")
    repo.add_dependency(inspect.id, design.id)
    return phase, design, inspect


def test_spec_example_flows_through_next_up(repo, make):
    phase, design, inspect = build_phase(repo, make)
    # Phase is a container with open subtasks; Inspect waits on Design.
    assert titles(repo.get_actionable_tasks()) == ["Design the room"]
    assert [r.title for r in repo.get_task(inspect.id).blocked_by] == ["Design the room"]

    repo.complete_task(design.id)
    assert titles(repo.get_actionable_tasks()) == ["Inspect the room"]
    repo.complete_task(inspect.id)
    assert titles(repo.get_actionable_tasks()) == ["Build phase one"]   # ready to tick


def test_reopening_a_prerequisite_blocks_dependents_again(repo, make):
    _, design, inspect = build_phase(repo, make)
    repo.complete_task(design.id)
    assert "Inspect the room" in titles(repo.get_actionable_tasks())
    repo.uncomplete_task(design.id)
    assert "Inspect the room" not in titles(repo.get_actionable_tasks())
    assert repo.get_task(inspect.id).is_blocked


def test_waiting_is_inherited_by_subtasks(repo, make):
    phase1, phase2 = make("Phase one"), make("Phase two")
    repo.add_dependency(phase2.id, phase1.id)
    pour = repo.create_subtask(phase2.id, "Pour foundation")
    assert "Pour foundation" not in titles(repo.get_actionable_tasks())
    assert [r.title for r in repo.get_task(pour.id).blocked_by] == ["Phase one"]
    repo.complete_task(phase1.id)
    assert "Pour foundation" in titles(repo.get_actionable_tasks())


def test_recurring_prerequisite_satisfied_after_link_created(repo, make):
    clean = make("Weekly cleaning", due_date=date.today())
    repo.set_recurrence(clean.id, "weekly", 1)
    guests = make("Host guests")
    repo.add_dependency(guests.id, clean.id)
    assert repo.get_task(guests.id).is_blocked

    repo.complete_task(clean.id)                       # logs completion, rolls forward
    assert repo.get_task(clean.id).is_completed is False
    assert not repo.get_task(guests.id).is_blocked     # still satisfied after advancing
    assert "Host guests" in titles(repo.get_actionable_tasks())


def test_recurring_task_done_for_this_cycle_leaves_next_up(repo, make):
    water = make("Water plants", due_date=date.today())
    repo.set_recurrence(water.id, "daily", 1)
    assert "Water plants" in titles(repo.get_actionable_tasks())
    repo.complete_task(water.id)                       # now due tomorrow
    assert repo.get_task(water.id).due_date == date.today() + timedelta(days=1)
    assert "Water plants" not in titles(repo.get_actionable_tasks())


def test_include_containers_option(repo, make):
    phase, _, _ = build_phase(repo, make)
    assert "Build phase one" in titles(repo.get_actionable_tasks(include_containers=True))


def test_next_up_smart_list_and_count(repo, make):
    build_phase(repo, make)
    nxt = repo.get_list_by_slug("next")
    assert nxt is not None and nxt.is_smart
    active, _ = repo.get_tasks_for_list(nxt)
    assert titles(active) == ["Design the room"]
    assert repo.count_active(nxt) == 1
    order = [l.slug for l in repo.get_smart_lists()]
    assert order == ["today", "next", "important", "planned", "all"]
