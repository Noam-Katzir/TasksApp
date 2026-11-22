import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient

from tasksapp.api import create_app


def test_api_requires_https_and_keys_and_detects_stale_versions(tmp_path, monkeypatch):
    monkeypatch.setenv("TASKSAPP_API_KEYS", "old-key,new-key")
    monkeypatch.setenv("TASKSAPP_PHONE_KEYS", "phone-key")
    client = TestClient(create_app(tmp_path / "server.db"), base_url="https://testserver")
    assert client.get("/tasks").status_code == 401
    headers = {"Authorization": "Bearer old-key"}
    document = {"version": 2, "request_id": "create", "operations": [
        {"action": "create_task", "fields": {"title": "Original"}}]}
    response = client.post("/commands", json=document, headers=headers)
    assert response.status_code == 200
    task = response.json()["results"][0]
    update = {"version": 2, "request_id": "update", "operations": [
        {"action": "update_task", "id": task["id"], "expected_version": task["version"],
         "fields": {"title": "Changed"}}]}
    assert client.post("/commands", json=update, headers=headers).status_code == 200
    update["request_id"] = "stale"
    assert client.post("/commands", json=update, headers=headers).status_code == 409
    assert client.get("/tasks/actionable", headers=headers).json()[0]["title"] == "Changed"
    monkeypatch.setenv("TASKSAPP_API_KEYS", "new-key")
    assert client.get("/tasks", headers=headers).status_code == 401
    assert client.get("/tasks", headers={"Authorization": "Bearer phone-key"}).status_code == 200
    insecure = TestClient(client.app, base_url="http://testserver")
    assert insecure.get("/tasks", headers=headers).status_code == 400
