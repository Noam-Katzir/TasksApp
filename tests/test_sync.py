import json
import asyncio
import io
from urllib.error import HTTPError

import pytest

from tasksapp import db, sync
from tasksapp.repository import Repository
from tasksapp.seed import ensure_seeded


def other_repo(tmp_path):
    connection = db.connect(tmp_path / "cloud.db")
    repo = Repository(connection)
    ensure_seeded(repo)
    sync.prepare(repo)
    repo.random_ids = True
    return repo


def test_bootstrap_preserves_ids_graph_repeat_and_completion(repo, tmp_path):
    sync.prepare(repo)
    parent = repo.create_task("Parent")
    child = repo.create_subtask(parent.id, "Shared")
    other = repo.create_task("Other")
    repo.add_subtask(other.id, child.id)
    repo.set_recurrence(child.id, "weekly", 2)
    repo.complete_task(child.id)
    local = sync.snapshot(repo)
    cloud = other_repo(tmp_path)
    try:
        result = sync.exchange(cloud, {g: {} for g in sync.GROUPS}, local)
        assert result == local
        assert cloud.get_task(child.id).recurrence.interval == 2
        assert {p.id for p in cloud.get_parents(child.id)} == {parent.id, other.id}
    finally:
        cloud.conn.close()


def test_independent_edits_merge_and_same_task_conflicts(repo, tmp_path):
    sync.prepare(repo)
    first, second = repo.create_task("First"), repo.create_task("Second")
    base = sync.snapshot(repo)
    cloud = other_repo(tmp_path)
    try:
        sync.exchange(cloud, {g: {} for g in sync.GROUPS}, base)
        repo.update_task(first.id, title="Phone")
        cloud.update_task(second.id, title="Assistant")
        merged = sync.exchange(cloud, base, sync.snapshot(repo))
        assert merged["tasks"][str(first.id)]["tasks"][0]["title"] == "Phone"
        assert merged["tasks"][str(second.id)]["tasks"][0]["title"] == "Assistant"
        base = merged
        with repo.transaction():
            sync.restore(repo, base)
        repo.update_task(first.id, title="Phone again")
        cloud.update_task(first.id, title="Assistant again")
        with pytest.raises(sync.SyncConflict):
            sync.exchange(cloud, base, sync.snapshot(repo))
        assert cloud.get_task(first.id).title == "Assistant again"
    finally:
        cloud.conn.close()


def test_sync_delete_and_edit_are_explicit_conflicts(repo):
    sync.prepare(repo)
    task = repo.create_task("Keep?")
    base = sync.snapshot(repo)
    repo.delete_task(task.id)
    deleted = sync.snapshot(repo)
    with repo.transaction():
        sync.restore(repo, base)
    repo.update_task(task.id, title="Edited")
    with pytest.raises(sync.SyncConflict):
        sync.merge(base, deleted, sync.snapshot(repo))


def test_sync_rejects_combined_graph_cycle_atomically(repo, tmp_path):
    sync.prepare(repo)
    a, b = repo.create_task("A"), repo.create_task("B")
    base = sync.snapshot(repo)
    cloud = other_repo(tmp_path)
    try:
        sync.exchange(cloud, {g: {} for g in sync.GROUPS}, base)
        repo.add_dependency(a.id, b.id)
        cloud.add_dependency(b.id, a.id)
        before = sync.snapshot(cloud)
        with pytest.raises(ValueError):
            sync.exchange(cloud, base, sync.snapshot(repo))
        assert sync.snapshot(cloud) == before
    finally:
        cloud.conn.close()


def test_phone_retries_and_persists_conflict_until_review(repo, tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from tasksapp.api import create_app
    from tasksapp import commands

    monkeypatch.setenv("TASKSAPP_PHONE_KEYS", "p" * 32)
    monkeypatch.setenv("TASKSAPP_API_KEYS", "a" * 32)
    server = TestClient(create_app(tmp_path / "server.db"), base_url="https://example.test")
    phone = sync.Client(repo, tmp_path)
    phone.configure("https://example.test", "p" * 32)

    def send(request):
        response = server.post("/sync", json=json.loads(request.data),
                               headers={"Authorization": "Bearer " + "p" * 32})
        if response.status_code != 200:
            raise HTTPError(request.full_url, response.status_code, "", {}, io.BytesIO(response.content))
        return response.json()

    monkeypatch.setattr(phone, "_send", send)
    task = repo.create_task("Original")
    asyncio.run(phone.once())
    assert phone.status == "Synced."
    cloud_task = server.get("/tasks", headers={"Authorization": "Bearer " + "a" * 32}).json()[0]
    server.post("/commands", headers={"Authorization": "Bearer " + "a" * 32}, json={
        "version": 2, "request_id": "assistant", "operations": [
            {"action": "update_task", "id": task.id, "expected_version": cloud_task["version"],
             "fields": {"title": "Cloud"}}]})
    repo.update_task(task.id, title="Phone")
    asyncio.run(phone.once())
    assert phone.conflict()
    assert repo.get_task(task.id).title == "Phone"
    phone.resolve({f"tasks/{task.id}": "local"})
    asyncio.run(phone.once())
    assert phone.status == "Synced."
    assert server.get("/tasks", headers={"Authorization": "Bearer " + "a" * 32}).json()[0]["title"] == "Phone"


def test_widget_queue_completes_recurrence_once(repo, tmp_path):
    from tasksapp import commands, widget_queue
    client = sync.Client(repo, tmp_path)
    task = repo.create_task("Repeat")
    repo.set_recurrence(task.id, "daily")
    queue = tmp_path / "widget-requests"
    queue.mkdir()
    command = {"version": 2, "request_id": "widget-tap", "operations": [
        {"action": "complete_task", "id": task.id,
         "expected_version": commands.task_document(repo, task.id)["version"],
         "include_subtasks": False}]}
    for name in ("first", "retry"):
        (queue / f"{name}.json").write_text(json.dumps(command))
        asyncio.run(widget_queue.drain(client))
    assert repo.conn.execute("SELECT count(*) FROM task_completions").fetchone()[0] == 1
