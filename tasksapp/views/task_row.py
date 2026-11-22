"""A single interactive task row: complete toggle, title, chips, star — and, for tasks
with subtasks, an expand arrow that shows the subtasks inline underneath.

Chips explain the task graph at a glance:
  📅 due date · 🔁 recurrence · ☑ 2/5 subtask progress · ⏳ "Waiting on …" ·
  ↳ parent task(s) · 📁 the list(s) it comes from (in smart views)

Built as a function (not a subclass) since Flet 0.85 favors composition. Rows call back
into the AppShell for every state change, keeping all mutation in one place.
"""
from __future__ import annotations

from datetime import date
from typing import Optional

import flet as ft

from .. import theme
from ..models import Task
from . import components as C

MAX_DEPTH = 6          # nested subtasks shown inline (deeper ones open in the detail panel)


def _meta_chips(shell, task: Task, under_parent: Optional[int]) -> list[ft.Control]:
    completed = task.is_completed
    meta: list[ft.Control] = []
    if task.is_blocked:
        first = task.blocked_by[0]
        more = f" +{len(task.blocked_by) - 1}" if len(task.blocked_by) > 1 else ""
        meta.append(C.pill("HOURGLASS_TOP_ROUNDED", f"Waiting on {first.title}{more}",
                           theme.WARNING, on_click=lambda: shell.open_detail_id(first.id),
                           tooltip="Open the task it's waiting on"))
    if task.has_subtasks:
        all_done = task.subtask_done == task.subtask_total
        meta.append(C.pill("CHECKLIST_ROUNDED", f"{task.subtask_done}/{task.subtask_total}",
                           theme.SUCCESS if all_done else ft.Colors.ON_SURFACE_VARIANT,
                           tooltip="Subtasks done"))
    if task.due_date is not None:
        overdue = (not completed) and task.due_date < date.today()
        meta.append(C.pill("EVENT_ROUNDED", C.format_due_date(task.due_date),
                           theme.DANGER if overdue else ft.Colors.ON_SURFACE_VARIANT))
    if task.recurrence is not None:
        meta.append(C.pill("REPEAT_ROUNDED", task.recurrence.label(), theme.ACCENT))
    for p in task.parents:
        if p.id != under_parent:                  # nested rows already sit under it
            meta.append(C.pill("SUBDIRECTORY_ARROW_RIGHT_ROUNDED", p.title, theme.PRIMARY,
                               on_click=lambda pid=p.id: shell.open_detail_id(pid),
                               tooltip="Part of this task"))
    # In a smart list (Today/Next up/…), show which user list(s) the task lives in.
    if under_parent is None and shell.selected is not None and shell.selected.is_smart:
        for lid in (task.list_ids or []):
            src = shell.repo.get_list(lid)
            if src is not None and not src.is_smart:
                icon_name = "FOLDER_ROUNDED" if src.is_project else "LIST_ALT_ROUNDED"
                meta.append(C.pill(icon_name, src.name, src.color or ft.Colors.ON_SURFACE_VARIANT))
    return meta


def build_task_row(shell, task: Task, depth: int = 0,
                   under_parent: Optional[int] = None) -> ft.Control:
    completed = task.is_completed
    blocked = task.is_blocked
    expanded = task.has_subtasks and task.id in shell.expanded and depth < MAX_DEPTH

    check = ft.IconButton(
        icon=(ft.Icons.CHECK_CIRCLE_ROUNDED if completed
              else ft.Icons.RADIO_BUTTON_UNCHECKED_ROUNDED),
        icon_color=(theme.SUCCESS if completed else theme.WARNING if blocked
                    else ft.Colors.OUTLINE),
        icon_size=24,
        tooltip="Mark as not done" if completed else "Mark complete",
        on_click=lambda e: shell.toggle_complete(task),
        style=ft.ButtonStyle(padding=ft.Padding.all(4)),
    )

    meta = _meta_chips(shell, task, under_parent)
    title_col = ft.Column(
        [
            ft.Text(
                task.title, size=15,
                color=(ft.Colors.ON_SURFACE_VARIANT if completed or blocked
                       else ft.Colors.ON_SURFACE),
                style=ft.TextStyle(
                    decoration=ft.TextDecoration.LINE_THROUGH if completed else None),
                max_lines=2, overflow=ft.TextOverflow.ELLIPSIS,
            ),
        ]
        + ([ft.Row(meta, spacing=6, run_spacing=4, wrap=True)] if meta else []),
        spacing=4, tight=True,
    )

    body = ft.Container(
        content=title_col,
        expand=True,
        padding=ft.Padding.symmetric(vertical=4),
        on_click=lambda e: shell.open_detail(task),
    )

    trailing: list[ft.Control] = []
    if task.has_subtasks:
        trailing.append(ft.IconButton(
            icon=ft.Icons.EXPAND_LESS_ROUNDED if expanded else ft.Icons.EXPAND_MORE_ROUNDED,
            icon_size=20, icon_color=ft.Colors.ON_SURFACE_VARIANT,
            tooltip="Hide subtasks" if expanded else "Show subtasks",
            on_click=lambda e: shell.toggle_expanded(task.id),
            style=ft.ButtonStyle(padding=ft.Padding.all(4)),
        ))
    trailing.append(ft.IconButton(
        icon=ft.Icons.STAR_ROUNDED if task.is_important else ft.Icons.STAR_OUTLINE_ROUNDED,
        icon_color=theme.WARNING if task.is_important else ft.Colors.OUTLINE,
        icon_size=20,
        tooltip="Important",
        on_click=lambda e: shell.toggle_important(task),
        style=ft.ButtonStyle(padding=ft.Padding.all(4)),
    ))

    selected = shell.detail_task_id == task.id
    row = ft.Container(
        content=ft.Row([check, body, *trailing], spacing=4,
                       vertical_alignment=ft.CrossAxisAlignment.CENTER),
        padding=ft.Padding.symmetric(horizontal=10, vertical=5),
        margin=ft.Margin.only(left=depth * 28, bottom=8),
        bgcolor=(ft.Colors.with_opacity(0.10, theme.PRIMARY) if selected
                 else ft.Colors.with_opacity(0.06, theme.ACCENT)),
        border=ft.Border.all(1.5, theme.PRIMARY) if selected
               else ft.Border.all(1, ft.Colors.with_opacity(0.12, theme.PRIMARY)),
        border_radius=ft.BorderRadius.all(theme.RADIUS),
    )
    if not expanded:
        return row
    children = [build_task_row(shell, sub, depth + 1, under_parent=task.id)
                for sub in shell.repo.get_subtasks(task.id)]
    return ft.Column([row, *children], spacing=0)
