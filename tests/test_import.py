"""JSON import: validation errors, all-or-nothing writes, and re-import behaviour."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tasksapp import importer

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "room-renovation.json"
TABLES = ("tasks", "lists", "task_lists", "task_links", "task_completions",
          "imports", "import_tasks", "recurrences")


def snapshot(repo) -> dict[str, int]:
    return {t: repo.conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABLES}


def doc(*tasks, **top) -> str:
    return json.dumps({"version": 1, **top, "tasks": list(tasks)})


def task(id, title=None, **kw):
    return {"id": id, "title": title or id.title(), **kw}


def run(repo, text, name="plan.json"):
    return importer.import_text(repo, text, name)


def assert_rejected(repo, text, *fragments):
    """Import must fail, mention every fragment, and leave the DB untouched."""
    before = snapshot(repo)
    result = run(repo, text)
    assert result.status == "invalid", result
    joined = "\n".join(str(i) for i in result.issues)
    for frag in fragments:
        assert frag in joined, f"{frag!r} not in:\n{joined}"
    assert snapshot(repo) == before
    return result


# ---- happy path -----------------------------------------------------------------------
@pytest.mark.parametrize(("filename", "count"), [
    ("simple-list.json", 2),
    ("project-with-subtasks.json", 3),
    ("room-renovation.json", 6),
])
def test_downloadable_examples_import_and_skip_reimport(repo, filename, count):
    path = EXAMPLE.with_name(filename)
    result = importer.import_file(repo, path)
    assert result.status == "imported" and result.created == count
    assert importer.import_file(repo, path).status == "already_imported"


@pytest.mark.parametrize("status", [[], {}, None])
def test_rejects_non_string_status(repo, status):
    assert_rejected(repo, doc(task("draft", status=status)), "draft", "status")


def test_example_file_imports_with_shared_subtask_and_dependency(repo):
    result = importer.import_file(repo, EXAMPLE)
    assert result.status == "imported" and result.created == 6
    project = repo.get_list(result.project_id)
    assert project.name == "Room renovation" and project.is_project

    roots, _ = repo.get_tasks_for_list(project)
    assert [t.title for t in roots] == ["Build phase one"]          # only top-level tasks
    by_title = {t.title: t for t in (repo.get_task(r[0]) for r in
                repo.conn.execute("SELECT id FROM tasks"))}
    supplies = by_title["Buy supplies"]
    assert {p.title for p in supplies.parents} == {"Paint the walls", "Lay the floor"}
    assert by_title["Design the room"].is_completed                  # status "done"
    assert [t.title for t in repo.get_prerequisites(by_title["Inspect the room"].id)] == \
        ["Design the room"]
    assert str(by_title["Inspect the room"].due_date) == "2026-12-05"
    assert by_title["Design the room"].notes == "Sketch the layout and pick colours."
    nxt = {t.title for t in repo.get_actionable_tasks()}
    assert nxt == {"Inspect the room", "Buy supplies"}


def test_bytes_with_bom_and_integer_ids(repo):
    text = doc(task(1, "Parent"), task(2, "Child", parents=[1]))
    result = importer.import_bytes(repo, b"\xef\xbb\xbf" + text.encode(), "ints.json")
    assert result.status == "imported"
    assert result.project_name == "Ints"                             # from file name


def test_command_line(tmp_path, capsys):
    rc = importer.main([str(EXAMPLE), "--db", str(tmp_path / "cli.db")])
    assert rc == 0 and "Imported 6 tasks" in capsys.readouterr().out


# ---- validation errors (each leaves the database unchanged) -------------------------
def test_malformed_json(repo):
    r = assert_rejected(repo, '{"tasks": [ {"id": "a", "title": "A"} ', "Malformed JSON", "line 1")
    assert len(r.issues) == 1


def test_wrong_top_level_shape(repo):
    assert_rejected(repo, json.dumps([{"id": "a"}]), "must be a JSON object")
    assert_rejected(repo, json.dumps({"tasks": []}), "no tasks")
    assert_rejected(repo, json.dumps({"version": 2, "tasks": [task("a")]}), "version")


def test_invalid_field_values_name_task_and_field(repo):
    text = doc(task("a", status="finished"),
               task("b", due_date="2026-13-01"),
               task("c", due_date="tomorrow"),
               {"id": "d", "title": "  "},
               task("e", parents="a"),
               task("f", description=42))
    assert_rejected(repo, text,
                    "task 'a' · status", "task 'b' · due_date: Not a real date",
                    "task 'c' · due_date", "task 'd' · title", "task 'e' · parents",
                    "task 'f' · description")


def test_missing_id_and_unknown_field_with_suggestion(repo):
    assert_rejected(repo, doc({"title": "No id"}, task("x", dependsOn=["y"])),
                    "tasks[0] · id", "task 'x' · dependsOn", "Did you mean 'depends_on'")


def test_duplicate_ids(repo):
    assert_rejected(repo, doc(task("a"), task("a", "Again")),
                    "task 'a' · id: Duplicate id (already used by tasks[0])")


def test_missing_reference_suggests_close_id(repo):
    assert_rejected(repo, doc(task("design"), task("inspect", depends_on=["desing"])),
                    "task 'inspect' · depends_on[0]: Unknown id 'desing'", "Did you mean 'design'")


def test_self_link_and_repeated_reference(repo):
    assert_rejected(repo, doc(task("a", parents=["a"]), task("b", depends_on=["a", "a"])),
                    "task 'a' · parents[0]: A task can't list itself",
                    "task 'b' · depends_on[1]: 'a' is listed twice")


@pytest.mark.parametrize("tasks, fragment", [
    ([task("a", parents=["b"]), task("b", parents=["a"])], "Circular subtask chain"),
    ([task("a", depends_on=["b"]), task("b", depends_on=["a"])], "Circular dependency chain"),
    # A task inside phase two that is also a subtask of phase one, while phase two waits on
    # phase one: phase one can't finish without it, and it waits for phase one.
    ([task("p1"), task("p2", depends_on=["p1"]), task("m", parents=["p1", "p2"])],
     "wait on itself"),
])
def test_cycles_rejected(repo, tasks, fragment):
    assert_rejected(repo, doc(*tasks), fragment)


# ---- atomicity and re-import ------------------------------------------------------------
def test_failure_midway_rolls_back_everything(repo, monkeypatch):
    before = snapshot(repo)

    def boom(*a, **k):
        raise RuntimeError("disk full")
    monkeypatch.setattr(repo, "add_dependency", boom)      # fails after tasks were created
    result = importer.import_file(repo, EXAMPLE)
    assert result.status == "invalid" and "rolled back" in result.message
    assert "disk full" in str(result.issues[0])
    assert snapshot(repo) == before


def test_identical_reimport_is_skipped_even_if_reformatted(repo):
    first = importer.import_file(repo, EXAMPLE)
    assert first.status == "imported"
    after_first = snapshot(repo)
    reformatted = json.dumps(json.loads(EXAMPLE.read_text("utf-8")), indent=1, sort_keys=True)
    again = run(repo, reformatted, "copy.json")
    assert again.status == "already_imported"
    assert "Already imported on" in again.message and "6 tasks" in again.message
    assert snapshot(repo) == after_first


def test_edited_file_is_a_new_import_with_warning(repo):
    importer.import_file(repo, EXAMPLE)
    data = json.loads(EXAMPLE.read_text("utf-8"))
    data["tasks"][3]["title"] = "Paint the walls (two coats)"
    result = run(repo, json.dumps(data), EXAMPLE.name)
    assert result.status == "imported"
    assert result.warnings and "imported before" in result.warnings[0]
    n_projects = sum(1 for l in repo.get_user_lists() if l.name == "Room renovation")
    assert n_projects == 1                                     # project reused
    assert repo.conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == 12
