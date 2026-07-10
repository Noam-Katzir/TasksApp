"""TasksApp entry point.

Run natively (desktop window):      python main.py
Run in a browser (dev/screenshots): TASKSAPP_WEB=1 TASKSAPP_PORT=8550 python main.py
Point at a scratch database:        TASKSAPP_DB=/tmp/dev.db python main.py
"""
from __future__ import annotations

import os

import flet as ft

from tasksapp import db, theme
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
    page.add(shell.build())


def run() -> None:
    if os.environ.get("TASKSAPP_WEB") == "1":
        ft.run(main, view=ft.AppView.WEB_BROWSER,
               port=int(os.environ.get("TASKSAPP_PORT", "8550")))
    else:
        ft.run(main)


if __name__ == "__main__":
    run()
