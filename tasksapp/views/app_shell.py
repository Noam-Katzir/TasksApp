"""The app shell: a sidebar of lists on the left and the selected list's content on the
right. Owns selection state and the refresh cycle. Phase B extends `_build_content`
with interactive task rows and creation; Phase A renders navigation + read-only content.
"""
from __future__ import annotations

from itertools import cycle
from typing import Optional

import flet as ft

from .. import theme
from ..models import TaskList
from ..repository import Repository
from . import components as C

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

        header = ft.Row(
            [
                ft.Icon(theme.icon(lst.icon, "LIST_ALT_ROUNDED"),
                        color=lst.color or theme.PRIMARY, size=30),
                ft.Text(lst.name, size=28, weight=ft.FontWeight.BOLD),
            ],
            spacing=12,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )

        active, done = self.repo.get_tasks_for_list(lst)
        if not active and not done:
            body: ft.Control = C.empty_state(
                "CHECK_CIRCLE_OUTLINE_ROUNDED", "All clear",
                "No tasks here yet. Add one to get started.")
        else:
            # Phase A: read-only preview; Phase B replaces with interactive rows.
            rows = [self._preview_row(t) for t in active]
            if done:
                rows.append(C.section_header(f"Completed ({len(done)})"))
                rows.extend(self._preview_row(t, dim=True) for t in done)
            body = ft.Column(rows, spacing=4, scroll=ft.ScrollMode.AUTO, expand=True)

        self.content.content = ft.Column(
            [header, ft.Container(height=8), body], expand=True, spacing=0)

    def _preview_row(self, task, dim: bool = False) -> ft.Control:
        color = ft.Colors.ON_SURFACE_VARIANT if dim else ft.Colors.ON_SURFACE
        return ft.Container(
            content=ft.Row(
                [
                    ft.Icon(
                        ft.Icons.CHECK_CIRCLE_ROUNDED if task.is_completed
                        else ft.Icons.RADIO_BUTTON_UNCHECKED_ROUNDED,
                        color=theme.SUCCESS if task.is_completed else ft.Colors.OUTLINE,
                        size=22,
                    ),
                    ft.Text(task.title, size=15, color=color, expand=True),
                ],
                spacing=12,
            ),
            padding=ft.Padding.symmetric(horizontal=10, vertical=11),
            margin=ft.Margin.only(bottom=2),
            bgcolor=ft.Colors.SURFACE_CONTAINER_HIGHEST,
            border_radius=ft.BorderRadius.all(theme.RADIUS_SM),
        )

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
