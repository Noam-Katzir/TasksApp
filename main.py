"""TasksApp entry point.

Run natively (desktop window):      python main.py
Run in a browser (dev/screenshots): TASKSAPP_WEB=1 TASKSAPP_PORT=8550 python main.py
Point at a scratch database:        TASKSAPP_DB=/tmp/dev.db python main.py
"""
from __future__ import annotations

import os
import asyncio
from pathlib import Path

import flet as ft

from tasksapp import db, theme, widget, sync, widget_queue
from tasksapp.repository import Repository
from tasksapp.seed import ensure_seeded
from tasksapp.views.app_shell import AppShell


def main(page: ft.Page) -> None:
    page.title = "TasksApp"
    page.padding = 0
    page.window.width = 1100
    page.window.height = 760
    page.window.min_width = 380
    page.window.min_height = 560

    theme.apply_theme(page, mode=os.environ.get("TASKSAPP_THEME", "system"))

    conn = db.connect()
    repo = Repository(conn)
    ensure_seeded(repo)

    shell = AppShell(page, repo)
    storage = Path(os.environ.get("FLET_APP_STORAGE_DATA", str(db.default_db_path().parent)))
    shell.sync_client = sync.Client(repo, storage)
    page.add(shell.build())

    async def synchronize():
        while True:
            before = conn.total_changes
            await widget_queue.drain(shell.sync_client)
            await shell.sync_client.once()
            if conn.total_changes != before:
                shell.refresh()
            await asyncio.sleep(30)

    sync_task = page.run_task(synchronize)
    page.on_close = lambda event: sync_task.cancel()
    if widget.enable(repo, lambda: page.theme_mode.value):
        def refresh_widget(event: ft.AppLifecycleStateChangeEvent) -> None:
            if event.state == ft.AppLifecycleState.RESUME and repo.on_commit is not None:
                shell.refresh()
                repo.on_commit()

        page.on_route_change = lambda event: widget.open_route(shell, event.route)
        page.on_app_lifecycle_state_change = refresh_widget
        widget.open_route(shell, page.route)


def run() -> None:
    if os.environ.get("TASKSAPP_WEB") == "1":
        ft.run(main, view=ft.AppView.WEB_BROWSER,
               port=int(os.environ.get("TASKSAPP_PORT", "8550")))
    else:
        ft.run(main)


if __name__ == "__main__":
    run()
