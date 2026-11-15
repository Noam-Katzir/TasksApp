"""Shared subtasks, hybrid parent completion, and recurring parents/subtasks."""
from __future__ import annotations

from datetime import date, timedelta


def test_shared_subtask_progress_counts_for_every_parent(repo, make):
    p1, p2 = make("Phase one"), make("Phase two")
    shared = repo.create_subtask(p1.id, "Order materials")
    repo.add_subtask(p2.id, shared.id)
    repo.create_subtask(p1.id, "Clear the room")

    assert repo.subtask_progress(p1.id) == (0, 2)
    assert repo.subtask_progress(p2.id) == (0, 1)
    repo.complete_task(shared.id)                       # tick it once…
    assert repo.subtask_progress(p1.id) == (1, 2)       # …both parents see it
    assert repo.subtask_progress(p2.id) == (1, 1)
    hydrated = repo.get_task(p2.id)
    assert (hydrated.subtask_done, hydrated.subtask_total) == (1, 1)


def test_parents_ready_offers_parent_only_when_all_subtasks_done(repo, make):
    p1, p2 = make("Phase one"), make("Phase two")
    shared = repo.create_subtask(p1.id, "Order materials")
    repo.add_subtask(p2.id, shared.id)
    clear = repo.create_subtask(p1.id, "Clear the room")

    repo.complete_task(shared.id)
    assert [r.title for r in repo.parents_ready(shared.id)] == ["Phase two"]   # p1 still open
    repo.complete_task(clear.id)
    assert [r.title for r in repo.parents_ready(clear.id)] == ["Phase one"]
    # Hybrid rule: nothing was completed automatically.
    assert not repo.get_task(p1.id).is_completed and not repo.get_task(p2.id).is_completed


def test_complete_with_subtasks_finishes_every_open_level(repo, make):
    phase = make("Build phase one")
    design = repo.create_subtask(phase.id, "Design the room")
    sketch = repo.create_subtask(design.id, "Sketch layout")
    done = repo.create_subtask(phase.id, "Already done")
    repo.complete_task(done.id)

    open_titles = {t.title for t in repo.get_open_subtasks(phase.id)}
    assert open_titles == {"Design the room", "Sketch layout"}
    repo.complete_task(phase.id, include_subtasks=True)
    for t in (phase, design, sketch):
        assert repo.get_task(t.id).is_completed


def test_open_subtasks_expose_other_parents_for_shared_warning(repo, make):
    p1, p2 = make("Phase one"), make("Phase two")
    shared = repo.create_subtask(p1.id, "Order materials")
    repo.add_subtask(p2.id, shared.id)
    [only] = repo.get_open_subtasks(p1.id)
    assert {r.title for r in only.parents} == {"Phase one", "Phase two"}


def test_reopening_a_subtask_does_not_cascade(repo, make):
    phase = make("Phase")
    sub = repo.create_subtask(phase.id, "Sub")
    repo.complete_task(phase.id, include_subtasks=True)
    repo.uncomplete_task(sub.id)
    assert repo.get_task(phase.id).is_completed            # parent untouched
    assert repo.subtask_progress(phase.id) == (0, 1)


def test_completing_twice_logs_once(repo, make):
    t = make("Once")
    repo.complete_task(t.id)
    repo.complete_task(t.id)
    n = repo.conn.execute("SELECT COUNT(*) FROM task_completions WHERE task_id = ?",
                          (t.id,)).fetchone()[0]
    assert n == 1


def test_recurring_parent_resets_its_own_checklist_but_not_shared(repo, make):
    weekly = make("Weekly cleaning", due_date=date.today())
    repo.set_recurrence(weekly.id, "weekly", 1)
    kitchen = repo.create_subtask(weekly.id, "Kitchen")
    shelf = repo.create_subtask(kitchen.id, "Wipe shelves")         # nested, owned
    other = make("Move-out checklist")
    shared = repo.create_subtask(weekly.id, "Bathroom")
    repo.add_subtask(other.id, shared.id)                           # shared → not reset
    repo.complete_task(weekly.id, include_subtasks=True)

    after = repo.get_task(weekly.id)
    assert after.is_completed is False
    assert after.due_date == date.today() + timedelta(weeks=1)
    assert not repo.get_task(kitchen.id).is_completed               # reopened
    assert not repo.get_task(shelf.id).is_completed                 # reopened (owned, nested)
    assert repo.get_task(shared.id).is_completed                    # left alone
    assert repo.subtask_progress(weekly.id) == (1, 2)


def test_recurring_subtask_counts_once_per_parent_cycle(repo, make):
    weekly = make("Weekly review", due_date=date.today())
    repo.set_recurrence(weekly.id, "weekly", 1)
    inbox = repo.create_subtask(weekly.id, "Empty inbox", due_date=date.today())
    repo.set_recurrence(inbox.id, "daily", 1)

    assert repo.subtask_progress(weekly.id) == (0, 1)
    repo.complete_task(inbox.id)                    # recurring child done this cycle
    assert repo.subtask_progress(weekly.id) == (1, 1)
    repo.complete_task(weekly.id)                   # parent rolls over → fresh cycle
    assert repo.subtask_progress(weekly.id) == (0, 1)
