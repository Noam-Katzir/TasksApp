"""Task detail panel — a side panel on desktop, a full screen on phones.

Everything autosaves (no Save button): text fields save when you leave them or press
Enter; dates, repeat, lists and links save immediately. Sections:

  header       complete · title · important
  waiting      "Waiting on …" banner (own or inherited prerequisites)
  subtasks     progress, rows (tap to open), add new, link an existing task
  waits on     prerequisites with their status, tasks waiting on this one
  part of      parent tasks
  details      due date · repeat · lists · notes
  delete
"""
from __future__ import annotations

from datetime import date, datetime

import flet as ft

from .. import theme
from ..models import Task
from . import components as C
from .task_picker import open_task_picker


def _small_check(shell, t: Task) -> ft.IconButton:
    return ft.IconButton(
        icon=ft.Icons.CHECK_CIRCLE_ROUNDED if t.is_completed else ft.Icons.RADIO_BUTTON_UNCHECKED_ROUNDED,
        icon_color=(theme.SUCCESS if t.is_completed else theme.WARNING if t.is_blocked
                    else ft.Colors.OUTLINE),
        icon_size=20, tooltip="Mark as not done" if t.is_completed else "Mark complete",
        on_click=lambda e: shell.toggle_complete(t),
        style=ft.ButtonStyle(padding=ft.Padding.all(2)),
    )


def _unlink_button(tooltip: str, on_click) -> ft.IconButton:
    return ft.IconButton(
        icon=ft.Icons.LINK_OFF_ROUNDED, icon_size=18, icon_color=ft.Colors.ON_SURFACE_VARIANT,
        tooltip=tooltip, on_click=lambda e: on_click(),
        style=ft.ButtonStyle(padding=ft.Padding.all(2)),
    )


def _linked_row(shell, t: Task, leading: ft.Control, chips: list[ft.Control],
                unlink_tip: str, unlink) -> ft.Control:
    title = ft.Text(
        t.title, size=14,
        color=ft.Colors.ON_SURFACE_VARIANT if t.is_completed else ft.Colors.ON_SURFACE,
        style=ft.TextStyle(decoration=ft.TextDecoration.LINE_THROUGH if t.is_completed else None),
        max_lines=2, overflow=ft.TextOverflow.ELLIPSIS)
    body = ft.Container(
        content=ft.Column([title] + ([ft.Row(chips, wrap=True, spacing=6, run_spacing=4)]
                                     if chips else []), spacing=3, tight=True),
        expand=True, padding=ft.Padding.symmetric(vertical=4),
        on_click=lambda e: shell.open_detail_id(t.id, push=True), ink=True,
        border_radius=ft.BorderRadius.all(theme.RADIUS_SM), tooltip="Open",
    )
    return ft.Row([leading, body, _unlink_button(unlink_tip, unlink)], spacing=4,
                  vertical_alignment=ft.CrossAxisAlignment.CENTER)


def build_detail_panel(shell, task_id: int) -> ft.Control:
    repo, page = shell.repo, shell.page
    task = repo.get_task(task_id)
    if task is None:
        return C.empty_state("TASK_ALT_ROUNDED", "Task not found", "It may have been deleted.")

    def changed(rebuild_detail: bool = True):
        shell.refresh(rebuild_detail=rebuild_detail)

    # ---- header -----------------------------------------------------------------
    def save_title(e=None):
        value = (title_field.value or "").strip()
        if not value:
            title_field.value = task.title          # never allow an empty title
            page.update()
        elif value != task.title:
            repo.update_task(task.id, title=value)
            task.title = value
            changed(rebuild_detail=False)

    title_field = ft.TextField(
        value=task.title, text_size=20, border=ft.InputBorder.NONE, expand=True,
        multiline=True, min_lines=1, max_lines=4, shift_enter=True,
        text_style=ft.TextStyle(weight=ft.FontWeight.W_600,
                                decoration=ft.TextDecoration.LINE_THROUGH
                                if task.is_completed else None),
        on_blur=save_title, on_submit=save_title,
    )
    header = ft.Row(
        [
            ft.IconButton(
                icon=ft.Icons.CHECK_CIRCLE_ROUNDED if task.is_completed
                else ft.Icons.RADIO_BUTTON_UNCHECKED_ROUNDED,
                icon_size=30,
                icon_color=(theme.SUCCESS if task.is_completed else theme.WARNING
                            if task.is_blocked else ft.Colors.OUTLINE),
                tooltip="Mark as not done" if task.is_completed else "Mark complete",
                on_click=lambda e: shell.toggle_complete(task)),
            title_field,
            ft.IconButton(
                icon=ft.Icons.STAR_ROUNDED if task.is_important else ft.Icons.STAR_OUTLINE_ROUNDED,
                icon_color=theme.WARNING if task.is_important else ft.Colors.OUTLINE,
                tooltip="Important", on_click=lambda e: shell.toggle_important(task)),
        ],
        vertical_alignment=ft.CrossAxisAlignment.START, spacing=4,
    )
    sections: list[ft.Control] = [header]

    # ---- waiting banner ---------------------------------------------------------
    if task.is_blocked:
        sections.append(ft.Container(
            content=ft.Column([
                ft.Row([ft.Icon(ft.Icons.HOURGLASS_TOP_ROUNDED, color=theme.WARNING, size=18),
                        ft.Text("Waiting on", size=13, weight=ft.FontWeight.W_600,
                                color=theme.WARNING)], spacing=6),
                ft.Row([C.pill("TASK_ALT_ROUNDED", b.title, theme.WARNING,
                               on_click=lambda bid=b.id: shell.open_detail_id(bid, push=True))
                        for b in task.blocked_by], wrap=True, spacing=6, run_spacing=4),
                ft.Text("It stays out of Next up until these are done. You can still tick it.",
                        size=12, color=ft.Colors.ON_SURFACE_VARIANT),
            ], spacing=6, tight=True),
            padding=ft.Padding.all(12),
            bgcolor=ft.Colors.with_opacity(0.12, theme.WARNING),
            border_radius=ft.BorderRadius.all(theme.RADIUS),
        ))

    # ---- subtasks ---------------------------------------------------------------
    subs = repo.get_subtasks(task.id)
    sub_rows: list[ft.Control] = []
    for s in subs:
        chips = [C.pill("SUBDIRECTORY_ARROW_RIGHT_ROUNDED", f"Also in {p.title}", theme.PRIMARY,
                        tooltip="Shared subtask — ticking it counts everywhere")
                 for p in s.parents if p.id != task.id]
        if s.is_blocked:
            chips.insert(0, C.pill("HOURGLASS_TOP_ROUNDED", "Waiting", theme.WARNING))
        if s.has_subtasks:
            chips.append(C.pill("CHECKLIST_ROUNDED", f"{s.subtask_done}/{s.subtask_total}",
                                ft.Colors.ON_SURFACE_VARIANT))
        sub_rows.append(_linked_row(
            shell, s, _small_check(shell, s), chips, "Remove from this task (keeps the task)",
            lambda sid=s.id: (repo.remove_subtask(task.id, sid), changed())))

    def add_subtask(e=None):
        title = (add_field.value or "").strip()
        if title:
            repo.create_subtask(task.id, title)
            shell.focus_add_subtask = True
            changed()

    add_field = ft.TextField(
        hint_text="Add a subtask", dense=True, border_radius=theme.RADIUS_SM,
        prefix_icon=ft.Icons.ADD_ROUNDED, on_submit=add_subtask,
        autofocus=getattr(shell, "focus_add_subtask", False),
    )
    shell.focus_add_subtask = False
    progress: list[ft.Control] = []
    if subs:
        done, total = task.subtask_done, task.subtask_total
        progress = [ft.ProgressBar(value=done / total, bar_height=6,
                                   border_radius=ft.BorderRadius.all(3),
                                   color=theme.SUCCESS,
                                   bgcolor=ft.Colors.with_opacity(0.12, ft.Colors.ON_SURFACE))]
    sections.append(C.section_card(
        "Subtasks", "CHECKLIST_ROUNDED",
        progress + sub_rows + [
            add_field,
            ft.TextButton("Link an existing task", icon=ft.Icons.LINK_ROUNDED,
                          on_click=lambda e: open_task_picker(shell, task.id, "subtask")),
        ],
        trailing=ft.Text(f"{task.subtask_done} of {task.subtask_total} done", size=12,
                         color=ft.Colors.ON_SURFACE_VARIANT) if subs else None,
    ))

    # ---- waits on (dependencies) ------------------------------------------------
    prereqs = repo.get_prerequisites(task.id)
    waiting_ids = {b.id for b in task.blocked_by}
    dep_rows: list[ft.Control] = []
    for p in prereqs:
        open_ = p.id in waiting_ids
        icon = ft.Icon(ft.Icons.HOURGLASS_TOP_ROUNDED if open_ else ft.Icons.CHECK_CIRCLE_ROUNDED,
                       color=theme.WARNING if open_ else theme.SUCCESS, size=20)
        dep_rows.append(_linked_row(
            shell, p, ft.Container(icon, padding=ft.Padding.all(6)),
            [C.pill("INFO_OUTLINE_ROUNDED", "Not done yet" if open_ else "Done",
                    theme.WARNING if open_ else theme.SUCCESS)],
            "Stop waiting on this task",
            lambda pid=p.id: (repo.remove_dependency(task.id, pid), changed())))
    inherited = [b for b in task.blocked_by if b.id not in {p.id for p in prereqs}]
    if inherited:
        dep_rows.append(ft.Text("Also waiting because a parent task waits on:", size=12,
                                color=ft.Colors.ON_SURFACE_VARIANT))
        dep_rows.append(ft.Row([C.pill("HOURGLASS_TOP_ROUNDED", b.title, theme.WARNING,
                                       on_click=lambda bid=b.id: shell.open_detail_id(bid, push=True))
                                for b in inherited], wrap=True, spacing=6, run_spacing=4))
    dependents = repo.get_dependents(task.id)
    if dependents:
        dep_rows.append(ft.Text("Waiting for this task:", size=12,
                                color=ft.Colors.ON_SURFACE_VARIANT))
        dep_rows.append(ft.Row([C.pill("ARROW_FORWARD_ROUNDED", d.title, theme.PRIMARY,
                                       on_click=lambda did=d.id: shell.open_detail_id(did, push=True))
                                for d in dependents], wrap=True, spacing=6, run_spacing=4))
    sections.append(C.section_card(
        "Waits on", "HOURGLASS_TOP_ROUNDED",
        dep_rows + [ft.TextButton("Add a task this waits on", icon=ft.Icons.ADD_LINK_ROUNDED,
                                  on_click=lambda e: open_task_picker(shell, task.id, "prerequisite"))],
    ))

    # ---- part of (parents) ------------------------------------------------------
    parent_rows = [
        _linked_row(shell, p, ft.Container(ft.Icon(ft.Icons.SUBDIRECTORY_ARROW_RIGHT_ROUNDED,
                                                   color=theme.PRIMARY, size=20),
                                           padding=ft.Padding.all(6)),
                    [C.pill("CHECKLIST_ROUNDED", f"{p.subtask_done}/{p.subtask_total}",
                            ft.Colors.ON_SURFACE_VARIANT)],
                    "Remove from this parent",
                    lambda pid=p.id: (repo.remove_subtask(pid, task.id), changed()))
        for p in repo.get_parents(task.id)
    ]
    sections.append(C.section_card(
        "Part of", "ACCOUNT_TREE_ROUNDED",
        parent_rows + [ft.TextButton("Add to a bigger task", icon=ft.Icons.ADD_ROUNDED,
                                     on_click=lambda e: open_task_picker(shell, task.id, "parent"))],
    ))

    # ---- details: due date, repeat, lists, notes ---------------------------------
    def on_date_change(e):
        val = e.control.value
        if isinstance(val, datetime):
            val = val.date()
        if val:
            repo.update_task(task.id, due_date=val)
            changed()

    def pick_date(e):
        page.show_dialog(ft.DatePicker(
            value=task.due_date or date.today(), first_date=date(2020, 1, 1),
            last_date=date(2100, 12, 31), on_change=on_date_change))

    due_row = ft.Row([
        ft.OutlinedButton(
            content=C.format_due_date(task.due_date) if task.due_date else "Add due date",
            icon=ft.Icons.EVENT_ROUNDED, on_click=pick_date),
        ft.IconButton(ft.Icons.CLOSE_ROUNDED, icon_size=18, tooltip="Clear due date",
                      visible=task.due_date is not None,
                      on_click=lambda e: (repo.update_task(task.id, clear_due=True), changed())),
    ], spacing=4)

    cur_freq = task.recurrence.freq if task.recurrence else "none"
    interval_field = ft.TextField(
        value=str(task.recurrence.interval if task.recurrence else 1), label="Every",
        width=80, dense=True, border_radius=theme.RADIUS_SM, visible=cur_freq != "none",
        keyboard_type=ft.KeyboardType.NUMBER,
    )

    def save_repeat(e=None):
        freq = freq_dd.value if freq_dd.value != "none" else None
        try:
            n = max(1, int(interval_field.value or 1))
        except ValueError:
            n = 1
        cur = task.recurrence
        if (cur.freq if cur else None, cur.interval if cur else 1) != (freq, n if freq else 1):
            repo.set_recurrence(task.id, freq, n)
            changed()

    interval_field.on_blur = save_repeat
    interval_field.on_submit = save_repeat
    freq_dd = ft.Dropdown(
        label="Repeat", value=cur_freq, border_radius=theme.RADIUS_SM, expand=True, dense=True,
        options=[ft.DropdownOption(key=k, text=t) for k, t in (
            ("none", "Does not repeat"), ("daily", "Daily"), ("weekly", "Weekly"),
            ("monthly", "Monthly"), ("yearly", "Yearly"))],
        on_select=save_repeat,
    )
    repeat_hint = []
    if task.recurrence is not None and task.has_subtasks:
        repeat_hint = [ft.Text("When it repeats, its own subtasks reopen for the next round.",
                               size=12, color=ft.Colors.ON_SURFACE_VARIANT)]

    today = repo.get_list_by_slug("today")
    member_ids = set(task.list_ids or [])

    def toggle_list(lst_id: int, on: bool):
        (repo.add_task_to_list if on else repo.remove_task_from_list)(task.id, lst_id)
        changed(rebuild_detail=False)

    list_chips = [
        ft.Chip(
            label=ft.Text(l.name, size=13),
            leading=ft.Icon(theme.icon(l.icon, "FOLDER_ROUNDED" if l.is_project
                                       else "LIST_ALT_ROUNDED"), color=l.color, size=16),
            selected=l.id in member_ids, show_checkmark=True,
            selected_color=ft.Colors.with_opacity(0.18, theme.PRIMARY),
            on_select=lambda e, lid=l.id: toggle_list(lid, e.control.selected),
        )
        for l in [today] + repo.get_user_lists()
    ]

    def save_notes(e=None):
        value = notes_field.value or ""
        if value != (task.notes or ""):
            repo.update_task(task.id, notes=value)
            task.notes = value

    notes_field = ft.TextField(
        value=task.notes or "", hint_text="Add notes", multiline=True, min_lines=3,
        max_lines=10, border_radius=theme.RADIUS_SM, on_blur=save_notes,
    )
    sections.append(C.section_card("Details", "TUNE_ROUNDED", [
        due_row,
        ft.Row([freq_dd, interval_field], spacing=8,
               vertical_alignment=ft.CrossAxisAlignment.CENTER),
        *repeat_hint,
        ft.Text("In lists", size=12, color=ft.Colors.ON_SURFACE_VARIANT),
        ft.Row(list_chips, wrap=True, spacing=6, run_spacing=6),
        notes_field,
    ]))

    sections.append(ft.Row([
        ft.TextButton("Delete task", icon=ft.Icons.DELETE_OUTLINE_ROUNDED,
                      style=ft.ButtonStyle(color=theme.DANGER),
                      on_click=lambda e: shell.confirm_delete(task.id)),
    ], alignment=ft.MainAxisAlignment.END))

    return ft.Column(sections, spacing=12, scroll=ft.ScrollMode.AUTO, expand=True)
