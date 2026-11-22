import json

import pytest

from tasksapp import commands, importer, json_help


def batch(*operations, request_id="test"):
    return {"version": 2, "request_id": request_id, "operations": list(operations)}


def test_commands_create_repeat_shared_links_and_retry(repo):
    document = json.loads(json_help.reference().split("Runnable example:\n")[1])
    result = commands.apply(repo, document)
    assert commands.apply(repo, document) == result
    assert repo.conn.execute("SELECT count(*) FROM tasks").fetchone()[0] == 2
    task = result["results"][-1]
    assert task["repeat"] == {"frequency": "monthly", "interval": 2}
    assert task["parents"] == [result["results"][1]["id"]]


def test_command_conflict_preserves_existing_edit_and_rolls_back_batch(repo):
    task = repo.create_task("Original")
    old = commands.task_document(repo, task.id)["version"]
    repo.update_task(task.id, title="Phone edit")
    with pytest.raises(commands.ConflictError):
        commands.apply(repo, batch(
            {"action": "create_task", "fields": {"title": "Should roll back"}},
            {"action": "update_task", "id": task.id, "expected_version": old,
             "fields": {"title": "Assistant edit"}}))
    assert repo.get_task(task.id).title == "Phone edit"
    assert repo.conn.execute("SELECT count(*) FROM tasks").fetchone()[0] == 1


def test_command_completion_requires_explicit_parent_and_blocker_choices(repo):
    parent = repo.create_task("Parent")
    child = repo.create_subtask(parent.id, "Child")
    prerequisite = repo.create_task("Prerequisite")
    repo.add_dependency(child.id, prerequisite.id)
    for task in (parent, child):
        with pytest.raises(commands.CommandError):
            commands.apply(repo, batch({"action": "complete_task", "id": task.id,
                "expected_version": commands.task_document(repo, task.id)["version"]}))


def test_command_cycles_rollback_and_version_one_still_imports(repo):
    a = repo.create_task("A")
    b = repo.create_subtask(a.id, "B")
    with pytest.raises(ValueError):
        commands.apply(repo, batch({"action": "update_task", "id": a.id,
            "expected_version": commands.task_document(repo, a.id)["version"],
            "fields": {"parents": [b.id]}}))
    assert repo.get_parents(a.id) == []
    assert importer.import_text(repo, '{"tasks":[{"id":"old","title":"Old format"}]}').ok


def test_command_request_id_cannot_be_reused_for_different_work(repo):
    commands.apply(repo, batch({"action": "create_task", "fields": {"title": "One"}}))
    with pytest.raises(commands.ConflictError):
        commands.apply(repo, batch({"action": "create_task", "fields": {"title": "Two"}}))
