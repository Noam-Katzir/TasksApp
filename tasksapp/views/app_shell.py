"""The app shell: lists on the left, the selected list's tasks in the middle, and the
task detail panel on the right. Owns selection state, the refresh cycle, and the
user-facing flows (completing, deleting, importing).

Layout by window width:
  ≥ 1100   sidebar | tasks | detail
  760–1100 sidebar | tasks       (detail open → tasks | detail)
  < 760    one pane at a time: lists → tasks → detail, with a back arrow (phones)
"""
from __future__ import annotations

from datetime import date
from itertools import cycle
from typing import Optional

import flet as ft

from .. import importer, theme, commands, json_help
import json
from ..models import Task, TaskList
from ..repository import Repository
from . import components as C
from .task_detail import build_detail_panel
from .task_row import build_task_row
from . import sync_settings

# colors cycled through when the user creates a new list/project
_LIST_COLORS = ["#6366F1", "#8B5CF6", "#EC4899", "#F59E0B", "#10B981", "#06B6D4", "#EF4444"]

_SUBTITLES = {
    "today": "Due today, overdue, or added to My Day",
    "next": "Ready to start — nothing is blocking these",
    "important": "Starred tasks",
    "planned": "Everything with a due date",
    "all": "Every task, wherever it lives",
}


class AppShell:
    NARROW_BP = 760   # below: single-pane phone layout
    WIDE_BP = 1100    # at/above: sidebar + tasks + detail side by side

    def __init__(self, page: ft.Page, repo: Repository):
        self.page = page
        self.repo = repo
        self._color_cycle = cycle(_LIST_COLORS)
        self.selected: Optional[TaskList] = repo.get_list_by_slug("today")

        self.mobile_pane = "tasks"      # 'lists' | 'tasks' | 'detail' (phones)
        self._narrow = False
        self.detail_task_id: Optional[int] = None
        self.detail_stack: list[int] = []    # back history inside the detail panel
        self.expanded: set[int] = set()      # tasks whose subtasks are shown inline
        self.focus_add_subtask = False

        # Persistent containers, so a refresh updates them in place (keeps focus).
        self.root = ft.Container(expand=True)
        self.layout = ft.Row(spacing=0, expand=True)
        self.sidebar_body = ft.Column(spacing=0, scroll=ft.ScrollMode.AUTO, expand=True)
        self.content = ft.Container(expand=True, padding=ft.Padding.all(24))
        self.detail_box = ft.Container(expand=True, padding=ft.Padding.all(16))
        self.detail_pane = ft.Container(
            width=400, content=self.detail_box,
            bgcolor=ft.Colors.with_opacity(0.35, ft.Colors.SURFACE_CONTAINER_HIGHEST))
        self.file_picker = ft.FilePicker()

    # ---- layout ----------------------------------------------------------------
    def build(self) -> ft.Control:
        self.page.on_resize = lambda e: self.refresh()
        self.refresh()
        return self.root

    def _sidebar_header(self) -> ft.Control:
        return ft.Container(
            padding=ft.Padding.only(left=18, top=16, bottom=8, right=6),
            content=ft.Row(
                [
                    ft.Icon(ft.Icons.TASK_ALT_ROUNDED, color=theme.PRIMARY, size=26),
                    ft.Text("TasksApp", size=20, weight=ft.FontWeight.BOLD, expand=True),
                    self._import_button(),
                    self._theme_toggle(),
                ],
                spacing=4, vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
        )

    def _import_button(self) -> ft.Control:
        if self._narrow:
            return ft.TextButton("Import JSON", on_click=self._import_clicked)
        return ft.IconButton(ft.Icons.UPLOAD_FILE_ROUNDED, icon_size=20,
                             tooltip="Import JSON", on_click=self._import_clicked)

    def _theme_toggle(self) -> ft.Control:
        dark = self.page.theme_mode == ft.ThemeMode.DARK
        return ft.IconButton(
            icon=ft.Icons.LIGHT_MODE_ROUNDED if dark else ft.Icons.DARK_MODE_ROUNDED,
            icon_size=20, tooltip="Toggle light / dark",
            on_click=lambda e: self._toggle_theme(),
        )

    def _toggle_theme(self) -> None:
        self.page.theme_mode = (
            ft.ThemeMode.LIGHT if self.page.theme_mode == ft.ThemeMode.DARK
            else ft.ThemeMode.DARK)
        theme.save_mode(self.page.theme_mode.value)
        self.refresh()
        if self.repo.on_commit:
            self.repo.on_commit()

    def _sidebar_footer(self) -> ft.Control:
        return ft.Container(
            padding=ft.Padding.symmetric(horizontal=10, vertical=10),
            content=ft.Row(
                [
                    ft.IconButton(ft.Icons.CODE_ROUNDED, tooltip="JSON guide",
                                  on_click=lambda e: self._json_guide()),
                    ft.IconButton(ft.Icons.CLOUD_SYNC_ROUNDED, tooltip="Cloud sync",
                                  on_click=lambda e: sync_settings.show(self)),
                    ft.TextButton("New list", icon=ft.Icons.ADD_ROUNDED,
                                  on_click=lambda e: self._prompt_new_list("list")),
                    ft.TextButton("New project", icon=ft.Icons.CREATE_NEW_FOLDER_ROUNDED,
                                  on_click=lambda e: self._prompt_new_list("project")),
                ],
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN, wrap=True,
            ),
        )

    def _json_guide(self) -> None:
        guide = json_help.reference()
        clipboard = ft.Clipboard()

        async def copy_guide(e=None):
            await clipboard.set(guide)
            self.toast("JSON guide copied")

        async def copy_data(e=None):
            data = {
                "tasks": [commands.task_document(self.repo, row[0])
                          for row in self.repo.conn.execute("SELECT id FROM tasks ORDER BY id")],
                "lists": [commands.list_document(self.repo, item.id)
                          for item in self.repo.get_lists()],
            }
            await clipboard.set(json.dumps(data, indent=2, ensure_ascii=False))
            self.toast("Current IDs and versions copied")

        self.page.show_dialog(ft.AlertDialog(
            title=ft.Text("JSON guide"),
            content=ft.Container(width=520, height=400, content=ft.Column([
                ft.Text(guide, selectable=True, size=12),
            ], scroll=ft.ScrollMode.AUTO)),
            actions=[ft.TextButton("Copy guide", on_click=copy_guide),
                     ft.TextButton("Copy current data", on_click=copy_data),
                     ft.TextButton("Close", on_click=lambda e: self.page.pop_dialog())],
        ))

    def _sidebar_panel(self, width: Optional[int]) -> ft.Control:
        """The lists panel — fixed-width on desktop, full-width as the phone 'lists' pane."""
        return ft.Container(
            width=width,
            expand=width is None,
            bgcolor=ft.Colors.with_opacity(0.4, ft.Colors.SURFACE_CONTAINER_HIGHEST),
            content=ft.Column(
                [self._sidebar_header(), self.sidebar_body, self._sidebar_footer()],
                spacing=0, expand=True,
            ),
        )

    # ---- refresh (responsive) --------------------------------------------------
    def refresh(self, rebuild_detail: bool = True) -> None:
        width = self.page.width or 1100
        self._narrow = width < self.NARROW_BP
        if self.detail_task_id is not None and self.repo.get_task(self.detail_task_id) is None:
            self._reset_detail()                       # it was deleted
        self.content.padding = ft.Padding.all(16 if self._narrow else 24)
        self._rebuild_sidebar()
        self._rebuild_content()
        if rebuild_detail or self.detail_box.content is None:
            panel = None
            if self.detail_task_id is not None:
                panel = build_detail_panel(self, self.detail_task_id)
                if not self._narrow:                  # phones use the app bar instead
                    panel = ft.Column([self._detail_topbar(), panel], spacing=4, expand=True)
            self.detail_box.content = panel

        if self._narrow:
            self.root.content = self._narrow_layout()
        else:
            self.page.appbar = None
            panes: list[ft.Control] = []
            show_detail = self.detail_task_id is not None
            if width >= self.WIDE_BP or not show_detail:
                panes += [self._sidebar_panel(280), ft.VerticalDivider(width=1)]
            panes.append(self.content)
            if show_detail:
                self.detail_pane.width = 400 if width >= self.WIDE_BP else 380
                self.detail_pane.expand = False
                panes += [ft.VerticalDivider(width=1), self.detail_pane]
            self.layout.controls = panes
            self.root.content = self.layout
        self.page.update()

    def _narrow_layout(self) -> ft.Control:
        """Phone layout: one pane at a time."""
        if self.mobile_pane == "detail" and self.detail_task_id is not None:
            self.page.appbar = ft.AppBar(
                leading=ft.IconButton(ft.Icons.ARROW_BACK_ROUNDED, tooltip="Back",
                                      on_click=lambda e: self.detail_back()),
                title=ft.Text("Task", size=18, weight=ft.FontWeight.W_600),
                center_title=False, bgcolor=ft.Colors.SURFACE_CONTAINER_HIGHEST,
            )
            self.detail_pane.width = None
            self.detail_pane.expand = True
            return self.detail_pane
        if self.mobile_pane == "lists" or self.selected is None:
            self.page.appbar = None
            return self._sidebar_panel(None)

        lst = self.selected
        self.page.appbar = ft.AppBar(
            leading=ft.IconButton(ft.Icons.ARROW_BACK_ROUNDED, tooltip="Lists",
                                  on_click=lambda e: self._show_lists_pane()),
            leading_width=48,
            title=ft.Row(
                [ft.Icon(theme.icon(lst.icon, "LIST_ALT_ROUNDED"),
                         color=lst.color or theme.PRIMARY, size=22),
                 ft.Text(lst.name, size=18, weight=ft.FontWeight.W_600, expand=True,
                         max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)],
                spacing=8),
            center_title=False,
            actions=[self._import_button(),
                     ft.IconButton(ft.Icons.CLOUD_SYNC_ROUNDED, tooltip="Cloud sync",
                                   on_click=lambda e: sync_settings.show(self)),
                     self._theme_toggle()],
            bgcolor=ft.Colors.SURFACE_CONTAINER_HIGHEST,
        )
        return self.content

    def _detail_topbar(self) -> ft.Control:
        return ft.Row([
            ft.IconButton(ft.Icons.ARROW_BACK_ROUNDED, icon_size=20, tooltip="Back",
                          visible=bool(self.detail_stack), on_click=lambda e: self.detail_back()),
            ft.Text("Task details", size=13, weight=ft.FontWeight.W_600,
                    color=ft.Colors.ON_SURFACE_VARIANT, expand=True),
            ft.IconButton(ft.Icons.CLOSE_ROUNDED, icon_size=20, tooltip="Close",
                          on_click=lambda e: self.close_detail()),
        ], vertical_alignment=ft.CrossAxisAlignment.CENTER)

    def _show_lists_pane(self) -> None:
        self.mobile_pane = "lists"
        self.refresh()

    def _rebuild_sidebar(self) -> None:
        items: list[ft.Control] = [self._nav_item(l) for l in self.repo.get_smart_lists()]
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
        self._reset_detail()
        if self._narrow:
            self.mobile_pane = "tasks"   # drill into the list on a phone
        self.refresh()

    def _rebuild_content(self) -> None:
        lst = self.selected
        if lst is None:
            self.content.content = C.empty_state(
                "INBOX_ROUNDED", "No list selected", "Pick a list on the left.")
            return

        active, done = self.repo.get_tasks_for_list(lst)
        header = ft.Column([
            ft.Row(
                [
                    ft.Icon(theme.icon(lst.icon, "LIST_ALT_ROUNDED"),
                            color=lst.color or theme.PRIMARY, size=30),
                    ft.Text(lst.name, size=28, weight=ft.FontWeight.BOLD),
                    ft.Container(expand=True),
                    ft.Text(f"{len(active)} open", size=13, color=ft.Colors.ON_SURFACE_VARIANT),
                ],
                vertical_alignment=ft.CrossAxisAlignment.CENTER, spacing=12,
            ),
            *([ft.Text(_SUBTITLES[lst.slug], size=13, color=ft.Colors.ON_SURFACE_VARIANT)]
              if lst.slug in _SUBTITLES else []),
        ], spacing=2, tight=True)

        if not active and not done:
            if lst.slug == "next":
                body: ft.Control = C.empty_state(
                    "BOLT_ROUNDED", "Nothing ready right now",
                    "Tasks show up here when nothing is blocking them.")
            else:
                body = C.empty_state(
                    "CHECK_CIRCLE_OUTLINE_ROUNDED", "All clear",
                    "No tasks here yet. Add one below to get started.")
        else:
            rows = [build_task_row(self, t) for t in active]
            if done:
                rows.append(C.section_header(f"Completed ({len(done)})"))
                rows.extend(build_task_row(self, t) for t in done)
            body = ft.Column(rows, spacing=0, scroll=ft.ScrollMode.AUTO, expand=True)

        # On a phone the app bar already shows the list name, so drop the big header.
        children: list[ft.Control] = []
        if not self._narrow:
            children += [header, ft.Container(height=12)]
        children += [self._add_task_box(), ft.Container(height=12), body]
        self.content.content = ft.Column(children, expand=True, spacing=0)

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
        if getattr(self, "_add_field", None) is not None:
            self._add_field.focus()
            self.page.update()

    # ---- detail panel navigation -------------------------------------------------
    def open_detail(self, task: Task) -> None:
        self.open_detail_id(task.id)

    def open_detail_id(self, task_id: int, push: bool = False) -> None:
        """Show a task in the detail panel. ``push`` remembers the current one so the
        back arrow returns to it (used when jumping to a subtask/prerequisite)."""
        if push and self.detail_task_id not in (None, task_id):
            self.detail_stack.append(self.detail_task_id)   # type: ignore[arg-type]
        elif not push:
            self.detail_stack.clear()
        self.detail_task_id = task_id
        if self._narrow:
            self.mobile_pane = "detail"
        self.refresh()

    def detail_back(self) -> None:
        if self.detail_stack:
            self.detail_task_id = self.detail_stack.pop()
            self.refresh()
        else:
            self.close_detail()

    def close_detail(self) -> None:
        self._reset_detail()
        self.refresh()

    def _reset_detail(self) -> None:
        self.detail_task_id = None
        self.detail_stack.clear()
        self.detail_box.content = None
        if self.mobile_pane == "detail":
            self.mobile_pane = "tasks"

    def toggle_expanded(self, task_id: int) -> None:
        self.expanded ^= {task_id}
        self.refresh(rebuild_detail=False)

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
        """Complete or reopen a task, following the hybrid rules:
        waiting task → confirm; parent with open subtasks → ask whether to include
        them; afterwards offer a one-tap "Complete parent" when its subtasks are done."""
        task = self.repo.get_task(task.id) or task          # use fresh state
        if task.is_completed:
            self.repo.uncomplete_task(task.id)
            self.refresh()
            return
        if task.is_blocked:
            names = ", ".join(b.title for b in task.blocked_by)
            C.dialog(self.page, "Still waiting", [
                ft.Text(f"“{task.title}” is waiting on: {names}."),
                ft.Text("Complete it anyway?", color=ft.Colors.ON_SURFACE_VARIANT),
            ], [("Cancel", lambda: None, "text"),
                ("Complete anyway", lambda: self._complete_checking_subtasks(task), "filled")])
            return
        self._complete_checking_subtasks(task)

    def _complete_checking_subtasks(self, task: Task) -> None:
        open_subs = self.repo.get_open_subtasks(task.id) if task.has_subtasks else []
        if not open_subs:
            self._do_complete(task, include_subtasks=False)
            return
        family = {task.id} | {s.id for s in open_subs}
        shared = [s for s in open_subs if any(p.id not in family for p in s.parents)]
        body: list[ft.Control] = [
            ft.Text(f"“{task.title}” still has {len(open_subs)} open "
                    f"subtask{'s' if len(open_subs) != 1 else ''}:"),
            ft.Column([ft.Text(f"•  {s.title}", size=13) for s in open_subs[:8]]
                      + ([ft.Text(f"…and {len(open_subs) - 8} more", size=13)]
                         if len(open_subs) > 8 else []), spacing=2, tight=True),
        ]
        if shared:
            body.append(ft.Container(
                ft.Text(f"{len(shared)} of them also belong to other tasks — completing "
                        f"them counts there too.", size=12, color=theme.WARNING),
                padding=ft.Padding.all(8), border_radius=ft.BorderRadius.all(8),
                bgcolor=ft.Colors.with_opacity(0.12, theme.WARNING)))
        C.dialog(self.page, "Complete with subtasks?", body, [
            ("Cancel", lambda: None, "text"),
            ("Only this task", lambda: self._do_complete(task, include_subtasks=False), "text"),
            ("Complete all", lambda: self._do_complete(task, include_subtasks=True), "filled"),
        ])

    def _do_complete(self, task: Task, include_subtasks: bool) -> None:
        after = self.repo.complete_task(task.id, include_subtasks=include_subtasks)
        ready = self.repo.parents_ready(task.id)
        self.refresh()
        if ready:
            names = " and ".join(f"“{r.title}”" for r in ready[:2])
            more = f" (+{len(ready) - 2})" if len(ready) > 2 else ""
            self.toast(f"All subtasks of {names}{more} are done.",
                       action=("Complete" if len(ready) == 1 else "Complete all",
                               lambda: self._complete_ready(ready)))
        elif task.recurrence is not None and after.due_date:
            self.toast(f"Done — “{task.title}” is next due "
                       f"{C.format_due_date(after.due_date).lower()}.")

    def _complete_ready(self, refs) -> None:
        for r in refs:
            t = self.repo.get_task(r.id)
            if t is not None and not t.is_completed:
                self._do_complete(t, include_subtasks=False)

    def toggle_important(self, task: Task) -> None:
        self.repo.toggle_important(task.id)
        self.refresh()

    def confirm_delete(self, task_id: int) -> None:
        impact = self.repo.preview_delete(task_id)
        if impact is None:
            return
        body: list[ft.Control] = [ft.Text(f"“{impact.task.title}” will be deleted.")]
        if impact.owned_subtasks:
            body.append(ft.Text(
                f"{len(impact.owned_subtasks)} subtask(s) belong only to it: "
                + ", ".join(t.title for t in impact.owned_subtasks[:5])
                + ("…" if len(impact.owned_subtasks) > 5 else ""), size=13))
        if impact.kept_subtasks:
            body.append(ft.Text(
                f"{len(impact.kept_subtasks)} subtask(s) are shared or in a list and will be "
                f"kept.", size=13, color=ft.Colors.ON_SURFACE_VARIANT))
        if impact.dependents:
            body.append(ft.Text(
                f"{len(impact.dependents)} task(s) waiting on it will stop waiting: "
                + ", ".join(t.title for t in impact.dependents[:5]), size=13,
                color=ft.Colors.ON_SURFACE_VARIANT))

        def do(with_subtasks: bool):
            self.repo.delete_task(task_id, with_subtasks=with_subtasks)
            if self.detail_task_id == task_id:
                self.detail_back()
            else:
                self.refresh()

        actions = [("Cancel", lambda: None, "text")]
        if impact.owned_subtasks:
            actions += [("Keep subtasks", lambda: do(False), "text"),
                        (f"Delete with {len(impact.owned_subtasks)} subtask(s)",
                         lambda: do(True), "danger")]
        else:
            actions.append(("Delete", lambda: do(False), "danger"))
        C.dialog(self.page, "Delete task?", body, actions, width=420)

    def toast(self, message: str, *, error: bool = False, action=None) -> None:
        """Short message at the bottom; ``action`` = (label, callback) for one tap."""
        snack = ft.SnackBar(
            content=ft.Text(message),
            bgcolor=theme.DANGER if error else None,
            action=action[0] if action else None,
            on_action=(lambda e: action[1]()) if action else None,
            duration=6000 if action else 3500,
            show_close_icon=True,
        )
        self.page.show_dialog(snack)

    # ---- import ------------------------------------------------------------------
    async def _import_clicked(self, e=None) -> None:
        try:
            files = await self.file_picker.pick_files(
                dialog_title="Import tasks (JSON)",
                file_type=ft.FilePickerFileType.CUSTOM, allowed_extensions=["json"],
                with_data=True)
        except (OSError, RuntimeError, TimeoutError):
            self.toast("Couldn't open or read the selected file. Save it to Downloads and try again.",
                       error=True)
            return
        if not files:
            return
        f = files[0]
        if f.bytes is not None:
            result = importer.import_bytes(self.repo, bytes(f.bytes), f.name)
        elif f.path:
            result = importer.import_file(self.repo, f.path)
        else:
            self.toast("Couldn't read that file. Save it to Downloads and try again.", error=True)
            return
        self.show_import_result(result)

    def show_import_result(self, result: importer.ImportResult) -> None:
        if result.status == "imported":
            body: list[ft.Control] = [ft.Row([
                ft.Icon(ft.Icons.CHECK_CIRCLE_ROUNDED, color=theme.SUCCESS),
                ft.Text(result.message, expand=True)], spacing=8)]
            for w in result.warnings:
                body.append(ft.Container(ft.Text(w, size=12, color=theme.WARNING),
                                         padding=ft.Padding.all(8),
                                         border_radius=ft.BorderRadius.all(8),
                                         bgcolor=ft.Colors.with_opacity(0.12, theme.WARNING)))
            project = self.repo.get_list(result.project_id) if result.project_id else None
            actions = [("Close", lambda: None, "text")]
            if project is not None:
                actions.append(("Open project", lambda: self._select(project), "filled"))
            self.refresh()
            C.dialog(self.page, "Import complete", body, actions)
        elif result.status == "already_imported":
            C.dialog(self.page, "Already imported", [ft.Row([
                ft.Icon(ft.Icons.INFO_OUTLINE_ROUNDED, color=theme.PRIMARY),
                ft.Text(result.message, expand=True)], spacing=8)],
                [("OK", lambda: None, "filled")])
        else:
            issues = [ft.Text(f"•  {i}", size=13, selectable=True) for i in result.issues[:30]]
            if len(result.issues) > 30:
                issues.append(ft.Text(f"…and {len(result.issues) - 30} more", size=13))
            C.dialog(self.page, "Nothing was imported", [
                ft.Row([ft.Icon(ft.Icons.ERROR_OUTLINE_ROUNDED, color=theme.DANGER),
                        ft.Text(result.message, expand=True)], spacing=8),
                ft.Column(issues, spacing=4, tight=True),
                ft.Text("Fix the file and import it again — your tasks are unchanged.",
                        size=12, color=ft.Colors.ON_SURFACE_VARIANT),
            ], [("Close", lambda: None, "filled")], width=460)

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
            self._select(new)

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
