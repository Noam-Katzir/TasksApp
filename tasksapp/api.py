"""Personal TasksApp API. Run with uvicorn tasksapp.api:app behind HTTPS."""
from __future__ import annotations

import json
import os
import secrets
from contextlib import contextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from . import commands, db, sync, widget
from .repository import Repository
from .seed import ensure_seeded


def create_app(database: Path | None = None) -> FastAPI:
    app = FastAPI(title="TasksApp", docs_url=None, redoc_url=None, openapi_url=None)

    async def authenticate(request: Request) -> str:
        if request.url.scheme != "https":
            raise HTTPException(400, "HTTPS is required.")
        authorization = request.headers.get("authorization", "")
        token = authorization[7:] if authorization.startswith("Bearer ") else ""
        for role, variable in (("assistant", "TASKSAPP_API_KEYS"), ("phone", "TASKSAPP_PHONE_KEYS")):
            keys = [key.strip() for key in os.environ.get(variable, "").split(",") if key.strip()]
            if token and any(secrets.compare_digest(token, key) for key in keys):
                return role
        raise HTTPException(401, "A valid task API key is required.",
                            headers={"WWW-Authenticate": "Bearer"})

    @contextmanager
    def repository():
        path = database or Path(os.environ.get("TASKSAPP_SERVER_DB", "/data/tasks.db"))
        path.parent.mkdir(parents=True, exist_ok=True)
        connection = db.connect(path)
        try:
            repo = Repository(connection)
            ensure_seeded(repo)
            repo.random_ids = True
            sync.prepare(repo)
            yield repo
        finally:
            connection.close()

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/tasks", dependencies=[Depends(authenticate)])
    def tasks():
        with repository() as repo:
            return [commands.task_document(repo, row[0])
                    for row in repo.conn.execute("SELECT id FROM tasks ORDER BY id")]

    @app.get("/tasks/actionable", dependencies=[Depends(authenticate)])
    def actionable():
        with repository() as repo:
            return [commands.task_document(repo, task.id) for task in repo.get_actionable_tasks()]

    @app.get("/tasks/{task_id}", dependencies=[Depends(authenticate)])
    def task(task_id: int):
        with repository() as repo:
            if not 0 < task_id < 2**63 or repo.get_task(task_id) is None:
                raise HTTPException(404, "Task does not exist.")
            return commands.task_document(repo, task_id)

    @app.get("/lists", dependencies=[Depends(authenticate)])
    def lists():
        with repository() as repo:
            return [commands.list_document(repo, item.id) for item in repo.get_lists()]

    @app.get("/widget", dependencies=[Depends(authenticate)])
    def widget_state():
        with repository() as repo:
            return widget.document(repo)

    @app.post("/commands", dependencies=[Depends(authenticate)])
    def execute(document: dict):
        with repository() as repo:
            try:
                return commands.apply(repo, document)
            except commands.ConflictError as error:
                repo.conn.execute("CREATE TABLE IF NOT EXISTS api_conflicts "
                                  "(id INTEGER PRIMARY KEY, request TEXT NOT NULL, error TEXT NOT NULL)")
                cursor = repo.conn.execute("INSERT INTO api_conflicts (request,error) VALUES (?,?)",
                                            (json.dumps(document), str(error)))
                repo.conn.commit()
                return JSONResponse(status_code=409, content={
                    "error": str(error), "conflict_id": cursor.lastrowid,
                    "resolution": "Read the current object, review both edits, then submit a new request_id "
                                  "with its current expected_version.",
                })
            except (ValueError, TypeError) as error:
                raise HTTPException(422, str(error)) from error

    @app.post("/sync")
    def synchronize(document: dict, role: str = Depends(authenticate)):
        if role != "phone":
            raise HTTPException(403, "A phone sync key is required.")
        if set(document) != {"base", "state"}:
            raise HTTPException(422, "Sync requires base and state.")
        with repository() as repo:
            try:
                return sync.exchange(repo, document["base"], document["state"])
            except sync.SyncConflict as error:
                return JSONResponse(status_code=409, content={
                    "conflicts": error.conflicts, "state": sync.snapshot(repo)})
            except ValueError as error:
                return JSONResponse(status_code=409, content={
                    "force_review": True, "error": str(error), "state": sync.snapshot(repo)})
            except (TypeError, KeyError, AttributeError) as error:
                raise HTTPException(422, "Invalid sync state.") from error

    return app


app = create_app()
