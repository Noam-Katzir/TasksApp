"""Headless UI checks: build the real Flet control tree against a fake page and drive
the user flows (no window is ever opened)."""
from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock

import flet as ft
import pytest

from tasksapp import importer
from tasksapp.views.app_shell import AppShell
from tasksapp.views.task_picker import open_task_picker

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "room-renovation.json"


class FakePage:
    def __init__(self, width: int):
        self.width, self.height = width, 800
        self.theme_mode = ft.ThemeMode.LIGHT
        self.appbar = None
        self.on_resize = None
        self.dialogs: list = []

    def update(self):
        pass

    def show_dialog(self, d):
        self.dialogs.append(d)

    def pop_dialog(self):
        return self.dialogs.pop() if self.dialogs else None


def walk(control):
    """Yield every control in a tree."""
    if control is None:
        return
    yield control
    for attr in ("content", "controls", "actions", "leading", "title"):
        child = getattr(control, attr, None)
        if isinstance(child, list):
            for c in child:
                yield from walk(c)
        elif isinstance(child, ft.Control):
            yield from walk(child)


def texts(control) -> list[str]:
    out = []
    for c in walk(control):
        if isinstance(c, ft.Text) and isinstance(c.value, str):
            out.append(c.value)
    return out


def press(dialog, label: str):
    for c in walk(dialog):
        if isinstance(c, (ft.TextButton, ft.FilledButton)) and c.content == label:
            c.on_click(None)
            return
    raise AssertionError(f"No button {label!r} in dialog")


@pytest.fixture
def plan(repo):
    phase = repo.create_task("Build phase one", None)
    design = repo.create_subtask(phase.id, "Design the room")
    inspect = repo.create_subtask(phase.id, "Inspect the room")
    repo.add_dependency(inspect.id, design.id)
    reno = repo.create_list("Renovation", kind="project")
    repo.add_task_to_list(phase.id, reno.id)
    return {"phase": phase, "design": design, "inspect": inspect, "reno": reno}


@pytest.mark.parametrize("width", [1300, 900, 400])
def test_every_view_builds_at_every_width(repo, plan, width):
    page = FakePage(width)
    shell = AppShell(page, repo)
    shell.build()
    for lst in repo.get_smart_lists() + repo.get_user_lists():
        shell._select(lst)
        assert shell.root.content is not None
    shell.open_detail_id(plan["inspect"].id)
    panel_text = texts(shell.detail_box)
    assert "Waiting on" in panel_text and "Subtasks" in panel_text
    if width < AppShell.NARROW_BP:
        assert shell.mobile_pane == "detail" and page.appbar is not None
    shell.open_detail_id(plan["design"].id, push=True)       # jump to a linked task
    shell.detail_back()
    assert shell.detail_task_id == plan["inspect"].id
    shell.detail_back()
    assert shell.detail_task_id is None


def test_rows_show_graph_chips_and_expand(repo, plan):
    shell = AppShell(FakePage(1300), repo)
    shell.build()
    shell._select(plan["reno"])
    row_text = texts(shell.content)
    assert "0/2" in row_text                                   # subtask progress chip
    shell.toggle_expanded(plan["phase"].id)
    row_text = texts(shell.content)
    assert "Design the room" in row_text and "Inspect the room" in row_text
    assert "Waiting on Design the room" in row_text


def test_completing_a_waiting_task_asks_first(repo, plan):
    page = FakePage(1300)
    shell = AppShell(page, repo)
    shell.build()
    shell.toggle_complete(plan["inspect"])
    assert "Still waiting" in texts(page.dialogs[-1])
    press(page.dialogs[-1], "Complete anyway")
    assert repo.get_task(plan["inspect"].id).is_completed


def test_parent_with_open_subtasks_offers_complete_all(repo, plan):
    page = FakePage(1300)
    shell = AppShell(page, repo)
    shell.build()
    shell.toggle_complete(plan["phase"])
    assert "Complete with subtasks?" in texts(page.dialogs[-1])
    press(page.dialogs[-1], "Complete all")
    for key in ("phase", "design", "inspect"):
        assert repo.get_task(plan[key].id).is_completed


def test_last_subtask_offers_one_tap_parent_completion(repo, plan):
    page = FakePage(1300)
    shell = AppShell(page, repo)
    shell.build()
    shell.toggle_complete(plan["design"])
    shell.toggle_complete(plan["inspect"])                     # now unblocked, no dialog
    snack = page.dialogs[-1]
    assert isinstance(snack, ft.SnackBar) and "are done" in snack.content.value
    snack.on_action(None)
    assert repo.get_task(plan["phase"].id).is_completed


def test_delete_dialog_offers_keeping_subtasks(repo, plan):
    page = FakePage(1300)
    shell = AppShell(page, repo)
    shell.build()
    shell.open_detail_id(plan["phase"].id)
    shell.confirm_delete(plan["phase"].id)
    press(page.dialogs[-1], "Keep subtasks")
    assert repo.get_task(plan["phase"].id) is None
    assert repo.get_task(plan["design"].id) is not None
    assert shell.detail_task_id is None


@pytest.mark.parametrize("role", ["subtask", "parent", "prerequisite"])
def test_picker_lists_only_valid_tasks(repo, plan, role):
    page = FakePage(1300)
    shell = AppShell(page, repo)
    shell.build()
    open_task_picker(shell, plan["inspect"].id, role)
    shown = texts(page.dialogs[-1])
    if role == "prerequisite":
        assert "Build phase one" not in shown                  # would wait on itself
    if role == "parent":
        assert "Build phase one" not in shown                  # already its parent


def test_picker_creates_a_new_subtask_from_search(repo, plan):
    page = FakePage(1300)
    shell = AppShell(page, repo)
    shell.build()
    open_task_picker(shell, plan["phase"].id, "subtask")
    search = next(c for c in walk(page.dialogs[-1]) if isinstance(c, ft.TextField))
    search.value = "Order tiles"
    search.on_change(None)
    search.on_submit(None)
    assert "Order tiles" in [t.title for t in repo.get_subtasks(plan["phase"].id)]


def test_title_autosaves_on_blur(repo, plan):
    shell = AppShell(FakePage(1300), repo)
    shell.build()
    shell.open_detail_id(plan["design"].id)
    field = next(c for c in walk(shell.detail_box)
                 if isinstance(c, ft.TextField) and c.value == "Design the room")
    field.value = "Design the room (v2)"
    field.on_blur(None)
    assert repo.get_task(plan["design"].id).title == "Design the room (v2)"


def test_import_result_dialogs(repo):
    page = FakePage(1300)
    shell = AppShell(page, repo)
    shell.build()
    shell.show_import_result(importer.import_file(repo, EXAMPLE))
    assert "Import complete" in texts(page.dialogs[-1])
    press(page.dialogs[-1], "Open project")
    assert shell.selected.name == "Room renovation"
    shell.show_import_result(importer.import_file(repo, EXAMPLE))
    assert "Already imported" in texts(page.dialogs[-1])
    shell.show_import_result(importer.import_text(repo, "{oops", "bad.json"))
    assert "Nothing was imported" in texts(page.dialogs[-1])


def test_phone_import_from_tasks_and_lists(repo, monkeypatch):
    page = FakePage(360)
    shell = AppShell(page, repo)
    shell.build()
    selected = ft.FilePickerFile(id=1, name=EXAMPLE.name, size=EXAMPLE.stat().st_size,
                                 bytes=EXAMPLE.read_bytes())
    picker = AsyncMock(return_value=[selected])
    monkeypatch.setattr(ft.FilePicker, "pick_files", picker)

    def import_from(control):
        button = next(c for c in walk(control)
                      if isinstance(c, ft.TextButton) and c.content == "Import JSON")
        asyncio.run(button.on_click(None))
        assert picker.call_args.kwargs["with_data"] is True
        assert picker.call_args.kwargs["allowed_extensions"] == ["json"]

    import_from(page.appbar)
    assert "Import complete" in texts(page.dialogs[-1])
    shell._show_lists_pane()
    import_from(shell.root)
    assert "Already imported" in texts(page.dialogs[-1])


@pytest.mark.parametrize("response", ["cancel", "empty", "path", "error"])
def test_phone_import_picker_outcomes(repo, monkeypatch, response):
    page = FakePage(360)
    shell = AppShell(page, repo)
    shell.build()
    files = {
        "cancel": [],
        "empty": [ft.FilePickerFile(id=1, name="empty.json", size=0, bytes=b"")],
        "path": [ft.FilePickerFile(id=1, name=EXAMPLE.name, size=EXAMPLE.stat().st_size,
                                   path=str(EXAMPLE))],
    }
    picker = AsyncMock(return_value=files.get(response),
                       side_effect=RuntimeError("Picker failed") if response == "error" else None)
    monkeypatch.setattr(ft.FilePicker, "pick_files", picker)

    asyncio.run(shell._import_clicked())

    if response == "cancel":
        assert not page.dialogs
    elif response == "empty":
        assert "Nothing was imported" in texts(page.dialogs[-1])
    elif response == "path":
        assert "Import complete" in texts(page.dialogs[-1])
    else:
        assert "Downloads" in page.dialogs[-1].content.value
