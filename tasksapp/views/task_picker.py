"""Search dialog for linking an existing task as a subtask, parent or prerequisite.

Only valid choices are listed (no self-links, no duplicates, nothing that would create a
cycle — see tasksapp/graph.py), so the user can't build an impossible plan by accident.
For subtasks you can also type a new title and create it on the spot.
"""
from __future__ import annotations

import flet as ft

from .. import theme
from ..graph import GraphError
from . import components as C

_TEXT = {
    "subtask": ("Add a subtask", "Search tasks, or type a new subtask"),
    "parent": ("Add to a bigger task", "Search for the parent task"),
    "prerequisite": ("This task waits on…", "Search for the task that must finish first"),
}


def open_task_picker(shell, task_id: int, role: str) -> None:
    page, repo = shell.page, shell.repo
    title, hint = _TEXT[role]
    candidates = repo.link_candidates(task_id, role)
    results = ft.Column(spacing=2, scroll=ft.ScrollMode.AUTO, height=320)

    def link(candidate_id: int):
        page.pop_dialog()
        try:
            if role == "subtask":
                repo.add_subtask(task_id, candidate_id)
            elif role == "parent":
                repo.add_subtask(candidate_id, task_id)
            else:
                repo.add_dependency(task_id, candidate_id)
        except GraphError as err:          # defensive: the list is pre-filtered
            shell.toast(err.message, error=True)
        shell.refresh()

    def create(new_title: str):
        page.pop_dialog()
        repo.create_subtask(task_id, new_title)
        shell.refresh()

    def item(icon, label: str, sub: str, on_click) -> ft.Control:
        return ft.Container(
            content=ft.Row([
                ft.Icon(icon, size=20, color=theme.PRIMARY),
                ft.Column([ft.Text(label, size=14, max_lines=2, overflow=ft.TextOverflow.ELLIPSIS)]
                          + ([ft.Text(sub, size=12, color=ft.Colors.ON_SURFACE_VARIANT)] if sub else []),
                          spacing=0, tight=True, expand=True),
            ], spacing=10),
            padding=ft.Padding.symmetric(horizontal=10, vertical=8),
            border_radius=ft.BorderRadius.all(theme.RADIUS_SM),
            on_click=lambda e: on_click(), ink=True,
        )

    def matches() -> list:
        q = (search.value or "").strip().casefold()
        return [c for c in candidates if q in c.title.casefold()]

    def render(e=None):
        typed = (search.value or "").strip()
        items: list[ft.Control] = []
        if role == "subtask" and typed and not any(c.title.casefold() == typed.casefold()
                                                   for c in candidates):
            items.append(item(ft.Icons.ADD_TASK_ROUNDED, f'Create "{typed}"', "New subtask",
                              lambda: create(typed)))
        for c in matches()[:60]:
            sub = f"Due {C.format_due_date(c.due_date)}" if c.due_date else ""
            items.append(item(ft.Icons.TASK_ALT_ROUNDED, c.title, sub, lambda cid=c.id: link(cid)))
        if not items:
            items.append(ft.Container(
                ft.Text("No matching tasks. Tasks that would create a loop aren't shown.",
                        size=13, color=ft.Colors.ON_SURFACE_VARIANT),
                padding=ft.Padding.all(12)))
        results.controls = items
        page.update()

    def submit(e=None):
        found = matches()
        typed = (search.value or "").strip()
        if len(found) == 1:
            link(found[0].id)
        elif role == "subtask" and typed and not found:
            create(typed)

    search = ft.TextField(hint_text=hint, autofocus=True, prefix_icon=ft.Icons.SEARCH_ROUNDED,
                          border_radius=theme.RADIUS_SM, on_change=render, on_submit=submit)
    page.show_dialog(ft.AlertDialog(
        modal=True,
        title=ft.Text(title, size=18, weight=ft.FontWeight.W_600),
        content=ft.Container(width=420, content=ft.Column([search, results], spacing=8, tight=True)),
        actions=[ft.TextButton("Cancel", on_click=lambda e: page.pop_dialog())],
    ))
    render()
