"""A single interactive task row: complete toggle, title, due/recurrence chips, star.

Built as a function (not a subclass) since Flet 0.85 favors composition. The row calls
back into the AppShell for state changes, keeping all mutation in one place.
"""
from __future__ import annotations

from datetime import date

import flet as ft

from .. import theme
from ..models import Task
from . import components as C


def _chip(icon_name: str, label: str, color) -> ft.Container:
    return ft.Container(
        content=ft.Row(
            [ft.Icon(theme.icon(icon_name), size=13, color=color),
             ft.Text(label, size=12, color=color)],
            spacing=4, tight=True,
        ),
        padding=ft.Padding.only(right=8),
    )


def build_task_row(shell, task: Task) -> ft.Control:
    completed = task.is_completed

    check = ft.IconButton(
        icon=(ft.Icons.CHECK_CIRCLE_ROUNDED if completed
              else ft.Icons.RADIO_BUTTON_UNCHECKED_ROUNDED),
        icon_color=theme.SUCCESS if completed else ft.Colors.OUTLINE,
        icon_size=24,
        tooltip="Mark complete",
        on_click=lambda e: shell.toggle_complete(task),
        style=ft.ButtonStyle(padding=ft.Padding.all(4)),
    )

    # meta chips (due date, recurrence, and — in smart views — the source list)
    meta: list[ft.Control] = []
    if task.due_date is not None:
        overdue = (not completed) and task.due_date < date.today()
        col = theme.DANGER if overdue else ft.Colors.ON_SURFACE_VARIANT
        meta.append(_chip("EVENT_ROUNDED", C.format_due_date(task.due_date), col))
    if task.recurrence is not None:
        meta.append(_chip("REPEAT_ROUNDED", task.recurrence.label(), theme.ACCENT))
    # In a smart list (Today/Important/…), show which user list(s) the task belongs to,
    # making the "one task, many lists" connection visible.
    if shell.selected is not None and shell.selected.is_smart:
        for lid in (task.list_ids or []):
            src = shell.repo.get_list(lid)
            if src is not None and not src.is_smart:
                icon_name = "FOLDER_ROUNDED" if src.is_project else "LIST_ALT_ROUNDED"
                meta.append(_chip(icon_name, src.name, src.color or ft.Colors.ON_SURFACE_VARIANT))

    title_col = ft.Column(
        [
            ft.Text(
                task.title, size=15,
                color=ft.Colors.ON_SURFACE_VARIANT if completed else ft.Colors.ON_SURFACE,
                style=ft.TextStyle(
                    decoration=ft.TextDecoration.LINE_THROUGH if completed else None),
                max_lines=1, overflow=ft.TextOverflow.ELLIPSIS,
            ),
        ]
        + ([ft.Row(meta, spacing=0, tight=True)] if meta else []),
        spacing=2, tight=True,
    )

    body = ft.Container(
        content=title_col,
        expand=True,
        padding=ft.Padding.symmetric(vertical=2),
        on_click=lambda e: shell.open_detail(task),
    )

    star = ft.IconButton(
        icon=ft.Icons.STAR_ROUNDED if task.is_important else ft.Icons.STAR_OUTLINE_ROUNDED,
        icon_color=theme.WARNING if task.is_important else ft.Colors.OUTLINE,
        icon_size=20,
        tooltip="Important",
        on_click=lambda e: shell.toggle_important(task),
        style=ft.ButtonStyle(padding=ft.Padding.all(4)),
    )

    return ft.Container(
        content=ft.Row([check, body, star], spacing=6,
                       vertical_alignment=ft.CrossAxisAlignment.CENTER),
        padding=ft.Padding.symmetric(horizontal=8, vertical=4),
        margin=ft.Margin.only(bottom=6),
        bgcolor=ft.Colors.SURFACE_CONTAINER_HIGHEST,
        border_radius=ft.BorderRadius.all(theme.RADIUS),
    )
