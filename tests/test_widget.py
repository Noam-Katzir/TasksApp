import json
from unittest.mock import Mock

import pytest

from tasksapp import widget, commands


def test_snapshot_has_daily_and_user_lists_with_open_tasks(repo, tmp_path):
    daily = repo.get_list_by_slug("today")
    work = repo.create_list("Work")
    task = repo.create_task("Shared")
    repo.add_task_to_list(task.id, daily.id)
    repo.add_task_to_list(task.id, work.id)
    done = repo.create_task("Done", work.id)
    repo.complete_task(done.id)
    path = tmp_path / widget.SNAPSHOT_NAME

    widget.publish(repo, path)

    row = {"id": task.id, "title": "Shared", "due_date": None, "repeat": None,
           "version": commands.task_document(repo, task.id)["version"], "can_complete": True}
    assert json.loads(path.read_bytes()) == {"theme": "system", "lists": [
        {"id": daily.id, "name": "Daily (Today)", "tasks": [row]},
        {"id": work.id, "name": "Work", "tasks": [row]},
    ]}


def test_widget_refresh_follows_commits_and_ignores_rollback(repo, tmp_path, monkeypatch):
    monkeypatch.setenv("FLET_PLATFORM", "android")
    monkeypatch.setenv("FLET_APP_STORAGE_DATA", str(tmp_path))
    assert widget.enable(repo)
    path = tmp_path / widget.SNAPSHOT_NAME
    before = path.read_bytes()

    with pytest.raises(RuntimeError), repo.transaction():
        repo.create_list("Rolled back")
        assert path.read_bytes() == before
        raise RuntimeError("test rollback")
    assert path.read_bytes() == before

    with repo.transaction():
        work = repo.create_list("Work")
        task = repo.create_task("Draft", work.id)
        assert path.read_bytes() == before
    assert b"Draft" in path.read_bytes()

    repo.complete_task(task.id)
    assert b"Draft" not in path.read_bytes()
    repo.delete_list(work.id)
    assert b"Work" not in path.read_bytes()


def test_widget_is_disabled_outside_packaged_android(repo, monkeypatch):
    monkeypatch.setenv("FLET_PLATFORM", "windows")
    assert not widget.enable(repo)
    assert repo.on_commit is None


def test_widget_route_opens_task_and_handles_stale_rows(repo):
    shell = Mock(repo=repo)
    work = repo.create_list("Work")
    task = repo.create_task("Draft", work.id)
    route = f"tasksapp://widget/widget/list/{work.id}/task/{task.id}?tap=1"

    widget.open_route(shell, route)
    shell._select.assert_called_once_with(repo.get_list(work.id))
    shell.open_detail_id.assert_called_once_with(task.id)

    shell.reset_mock()
    repo.delete_task(task.id)
    widget.open_route(shell, route)
    shell.open_detail_id.assert_not_called()
    shell.toast.assert_called_once()

    shell.reset_mock()
    widget.open_route(shell, "/widget/list/1/task/9999999999999999999")
    assert not shell.mock_calls
