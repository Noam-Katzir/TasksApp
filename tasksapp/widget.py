"""Read-only Android widget data and task navigation."""
from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TYPE_CHECKING
from typing import Callable
from urllib.parse import urlsplit

from .repository import Repository
from . import commands

if TYPE_CHECKING:
    from .views.app_shell import AppShell

SNAPSHOT_NAME = "tasksapp-widget.json"
ROUTE = re.compile(r"/widget/list/([1-9][0-9]{0,18})/task/([1-9][0-9]{0,18})")
logger = logging.getLogger(__name__)


def document(repo: Repository, theme_mode: str = "system") -> dict:
    today = repo.get_list_by_slug("today")
    lists = ([today] if today else []) + repo.get_user_lists()
    entries = []
    for task_list in lists:
        tasks, _ = repo.get_tasks_for_list(task_list, include_completed=False)
        entries.append({
            "id": task_list.id,
            "name": "Daily (Today)" if task_list is today else task_list.name,
            "tasks": [{"id": task.id, "title": task.title,
                       "due_date": task.due_date.isoformat() if task.due_date else None,
                       "repeat": task.recurrence.label() if task.recurrence else None,
                       "version": commands.task_document(repo, task.id)["version"],
                       "can_complete": not task.is_blocked and not repo.get_open_subtasks(task.id)}
                      for task in tasks],
        })
    return {"theme": theme_mode, "lists": entries}


def publish(repo: Repository, path: Path, theme_mode: str = "system") -> None:
    payload = json.dumps(document(repo, theme_mode), ensure_ascii=False).encode("utf-8")
    if path.exists() and path.read_bytes() == payload:
        return
    with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        temporary_path = Path(temp.name)
        try:
            temp.write(payload)
        except BaseException:
            temp.close()
            temporary_path.unlink(missing_ok=True)
            raise
    try:
        temporary_path.replace(path)
    finally:
        temporary_path.unlink(missing_ok=True)


def enable(repo: Repository, theme_mode: Callable[[], str] = lambda: "system") -> bool:
    app_data = os.environ.get("FLET_APP_STORAGE_DATA")
    if os.environ.get("FLET_PLATFORM") != "android" or not app_data:
        return False
    path = Path(app_data) / SNAPSHOT_NAME

    def refresh() -> None:
        try:
            publish(repo, path, theme_mode())
        except (OSError, sqlite3.Error):
            logger.exception("Could not refresh the Android widget")

    repo.on_commit = refresh
    refresh()
    return True


def open_route(shell: AppShell, route: str) -> None:
    try:
        path = urlsplit(route).path
    except ValueError:
        return
    match = ROUTE.fullmatch(path)
    if not match:
        return
    list_id, task_id = map(int, match.groups())
    if max(list_id, task_id) > 2**63 - 1:
        return
    task_list = shell.repo.get_list(list_id)
    if task_list:
        shell._select(task_list)
    if shell.repo.get_task(task_id) is None:
        shell.toast("This task is no longer available.")
        return
    shell.open_detail_id(task_id)
