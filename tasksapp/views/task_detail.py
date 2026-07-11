"""Task detail editor, shown as a modal dialog.

Phase B scope: title, notes, due date, important, delete. Phase C adds list membership
and Phase D adds the recurrence editor (hooks are marked with TODO).
"""
from __future__ import annotations

from datetime import date, datetime

import flet as ft

from .. import theme
from ..models import Task
from . import components as C


def open_detail(shell, task: Task) -> None:
    page = shell.page
    state = {"due": task.due_date, "important": task.is_important}

    title_field = ft.TextField(
        value=task.title, label="Title", autofocus=True,
        border_radius=theme.RADIUS_SM,
    )
    notes_field = ft.TextField(
        value=task.notes or "", label="Notes", multiline=True, min_lines=3, max_lines=6,
        border_radius=theme.RADIUS_SM,
    )

    due_btn = ft.OutlinedButton(
        icon=ft.Icons.EVENT_ROUNDED,
        content=C.format_due_date(state["due"]) if state["due"] else "Add due date",
    )
    clear_due = ft.IconButton(
        icon=ft.Icons.CLOSE_ROUNDED, icon_size=18, tooltip="Clear due date",
        visible=state["due"] is not None,
    )

    def on_date_change(e):
        val = e.control.value
        if isinstance(val, datetime):
            val = val.date()
        state["due"] = val
        due_btn.content = C.format_due_date(val)
        clear_due.visible = True
        page.update()

    def pick_date(e):
        dp = ft.DatePicker(
            value=state["due"] or date.today(),
            first_date=date(2020, 1, 1),
            last_date=date(2100, 12, 31),
            on_change=on_date_change,
        )
        page.show_dialog(dp)

    def clear_date(e):
        state["due"] = None
        due_btn.content = "Add due date"
        clear_due.visible = False
        page.update()

    due_btn.on_click = pick_date
    clear_due.on_click = clear_date

    important_switch = ft.Switch(
        label="Important", value=state["important"], active_color=theme.WARNING,
    )

    def save(e=None):
        title = (title_field.value or "").strip()
        if not title:
            title_field.error_text = "Title can't be empty"
            page.update()
            return
        shell.repo.update_task(
            task.id,
            title=title,
            notes=notes_field.value or "",
            due_date=state["due"],
            clear_due=state["due"] is None,
            is_important=important_switch.value,
        )
        page.pop_dialog()
        shell.refresh()

    def delete(e=None):
        shell.repo.delete_task(task.id)
        page.pop_dialog()
        shell.refresh()

    dlg = ft.AlertDialog(
        modal=True,
        title=ft.Text("Task details"),
        content=ft.Container(
            width=420,
            content=ft.Column(
                [
                    title_field,
                    notes_field,
                    ft.Row([due_btn, clear_due], spacing=4,
                           vertical_alignment=ft.CrossAxisAlignment.CENTER),
                    important_switch,
                ],
                spacing=14, tight=True,
            ),
        ),
        actions=[
            ft.TextButton(
                "Delete", icon=ft.Icons.DELETE_OUTLINE_ROUNDED,
                style=ft.ButtonStyle(color=theme.DANGER), on_click=delete,
            ),
            ft.Container(expand=True),  # spacer pushes Save to the right
            ft.TextButton("Cancel", on_click=lambda e: page.pop_dialog()),
            ft.FilledButton("Save", on_click=save),
        ],
        actions_alignment=ft.MainAxisAlignment.START,
    )
    page.show_dialog(dlg)
