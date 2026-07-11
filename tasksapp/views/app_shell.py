"""The app shell: a sidebar of lists on the left and the selected list's content on the
right. Owns selection state and the refresh cycle. Phase B extends `_build_content`
with interactive task rows and creation; Phase A renders navigation + read-only content.
"""
from __future__ import annotations

from datetime import date
from itertools import cycle
from typing import Optional

import flet as ft

from .. import theme
from ..models import Task, TaskList
from ..repository import Repository
from . import components as C
from .task_detail import open_detail
from .task_row import build_task_row

# colors cycled through when the user creates a new list/project
_LIST_COLORS = ["#6366F1", "#8B5CF6", "#EC4899", "#F59E0B", "#10B981", "#06B6D4", "#EF4444"]


class AppShell:
    def __init__(self, page: ft.Page, repo: Repository):
        self.page = page
        self.repo = repo
        self._color_cycle = cycle(_LIST_COLORS)
        self.selected: Optional[TaskList] = repo.get_list_by_slug("today")

        self.sidebar_body = ft.Column(spacing=0, scroll=ft.ScrollMode.AUTO, expand=True)
        self.content = ft.Container(expand=True, padding=ft.Padding.all(24))

    # ---- layout ----------------------------------------------------------------
    def build(self) -> ft.Control:
        sidebar = ft.Container(
            width=290,
            bgcolor=ft.Colors.with_opacity(0.4, ft.Colors.SURFACE_CONTAINER_HIGHEST),
            content=ft.Column(
                [
                    ft.Container(
                        content=ft.Row(
                            [
                                ft.Icon(ft.Icons.TASK_ALT_ROUNDED, color=theme.PRIMARY, size=26),
                                ft.Text("TasksApp", size=20, weight=ft.FontWeight.BOLD),
                            ],
                            spacing=10,
                        ),
                        padding=ft.Padding.only(left=18, top=18, bottom=8, right=12),
                    ),
                    self.sidebar_body,
                    self._sidebar_footer(),
                ],
                spacing=0,
                expand=True,
            ),
        )
        root = ft.Row(
            [sidebar, ft.VerticalDivider(width=1), self.content],
            spacing=0,
            expand=True,
        )
        self.refresh()
        return root

    def _sidebar_footer(self) -> ft.Control:
        return ft.Container(
            padding=ft.Padding.symmetric(horizontal=10, vertical=10),
            content=ft.Row(
                [
                    ft.TextButton(
                        "New list",
                        icon=ft.Icons.ADD_ROUNDED,
                        on_click=lambda e: self._prompt_new_list("list"),
                    ),
                    ft.TextButton(
                        "New project",
                        icon=ft.Icons.CREATE_NEW_FOLDER_ROUNDED,
                        on_click=lambda e: self._prompt_new_list("project"),
                    ),
                ],
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            ),
        )

    # ---- refresh ---------------------------------------------------------------
    def refresh(self) -> None:
        self._rebuild_sidebar()
        self._rebuild_content()
        self.page.update()

    def _rebuild_sidebar(self) -> None:
        items: list[ft.Control] = []
        for lst in self.repo.get_smart_lists():
            items.append(self._nav_item(lst))

        user_lists = [l for l in self.repo.get_user_lists() if l.kind == "list"]
        projects = [l for l in self.repo.get_user_lists() if l.kind == "project"]

        if user_lists:
            items.append(C.section_header("Lists"))
            items.extend(self._nav_item(l) for l in user_lists)
        if projects:
            items.append(C.section_header("Projects"))
            items.extend(self._nav_item(l) for l in projects)

        self.sidebar_body.controls = items

    def _nav_item(self, lst: TaskList) -> ft.Control:
        return C.sidebar_item(
            label=lst.name,
            icon_name=lst.icon or ("FOLDER_ROUNDED" if lst.is_project else "LIST_ALT_ROUNDED"),
            color=lst.color,
            count=self.repo.count_active(lst),
            selected=self.selected is not None and lst.id == self.selected.id,
            on_click=lambda l=lst: self._select(l),
        )

    def _select(self, lst: TaskList) -> None:
        self.selected = lst
        self.refresh()

    def _rebuild_content(self) -> None:
        lst = self.selected
        if lst is None:
            self.content.content = C.empty_state(
                "INBOX_ROUNDED", "No list selected", "Pick a list on the left.")
            return

        active, done = self.repo.get_tasks_for_list(lst)

        header = ft.Row(
            [
                ft.Icon(theme.icon(lst.icon, "LIST_ALT_ROUNDED"),
                        color=lst.color or theme.PRIMARY, size=30),
                ft.Text(lst.name, size=28, weight=ft.FontWeight.BOLD),
                ft.Container(expand=True),
                ft.Text(f"{len(active)} open", size=13,
                        color=ft.Colors.ON_SURFACE_VARIANT),
            ],
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=12,
        )

        if not active and not done:
            body: ft.Control = C.empty_state(
                "CHECK_CIRCLE_OUTLINE_ROUNDED", "All clear",
                "No tasks here yet. Add one below to get started.")
        else:
            rows = [build_task_row(self, t) for t in active]
            if done:
                rows.append(C.section_header(f"Completed ({len(done)})"))
                rows.extend(build_task_row(self, t) for t in done)
            body = ft.Column(rows, spacing=0, scroll=ft.ScrollMode.AUTO, expand=True)

        self.content.content = ft.Column(
            [header, ft.Container(height=12), self._add_task_box(), ft.Container(height=12), body],
            expand=True, spacing=0,
        )

    def _add_task_box(self) -> ft.Control:
        field = ft.TextField(
            hint_text="Add a task…",
            border_radius=theme.RADIUS,
            filled=True,
            prefix_icon=ft.Icons.ADD_ROUNDED,
            on_submit=lambda e: self._submit_new_task(field),
        )
        self._add_field = field
        return field

    def _submit_new_task(self, field: ft.TextField) -> None:
        title = (field.value or "").strip()
        if not title:
            return
        self.add_task(title)
        # refresh() rebuilds the content (and the field); focus the fresh one.
        if getattr(self, "_add_field", None) is not None:
            self._add_field.focus()
            self.page.update()

    # ---- task mutations (single place all rows call into) ----------------------
    def add_task(self, title: str) -> None:
        lst = self.selected
        if lst is None:
            return
        kwargs: dict = {}
        list_id: Optional[int] = None
        if lst.kind == "smart":
            if lst.slug in ("today", "planned"):
                kwargs["due_date"] = date.today()
            elif lst.slug == "important":
                kwargs["is_important"] = True
        else:
            list_id = lst.id
        self.repo.create_task(title, list_id, **kwargs)
        self.refresh()

    def toggle_complete(self, task: Task) -> None:
        if task.is_completed:
            self.repo.uncomplete_task(task.id)
        else:
            self.repo.complete_task(task.id)
        self.refresh()

    def toggle_important(self, task: Task) -> None:
        self.repo.toggle_important(task.id)
        self.refresh()

    def open_detail(self, task: Task) -> None:
        open_detail(self, task)

    # ---- dialogs ---------------------------------------------------------------
    def _prompt_new_list(self, kind: str) -> None:
        field = ft.TextField(
            label="Name", autofocus=True, on_submit=lambda e: save(),
            border_radius=theme.RADIUS_SM,
        )

        def save(e=None):
            name = (field.value or "").strip()
            if not name:
                return
            new = self.repo.create_list(
                name, kind=kind, color=next(self._color_cycle),
                icon="FOLDER_ROUNDED" if kind == "project" else "LIST_ALT_ROUNDED",
            )
            self.page.pop_dialog()
            self.selected = new
            self.refresh()

        dlg = ft.AlertDialog(
            modal=True,
            title=ft.Text("New project" if kind == "project" else "New list"),
            content=ft.Container(width=340, content=field),
            actions=[
                ft.TextButton("Cancel", on_click=lambda e: self.page.pop_dialog()),
                ft.FilledButton("Create", on_click=save),
            ],
        )
        self.page.show_dialog(dlg)
