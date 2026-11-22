"""Import tasks and their relationships from a JSON file.

Format (see docs/import-format.md and examples/room-renovation.json):

    {
      "version": 1,                      # optional, must be 1
      "project": "Room renovation",      # optional; defaults to the file name
      "tasks": [
        {"id": "design", "title": "Design the room", "description": "...",
         "status": "todo" | "done", "due_date": "2026-12-05",
         "parents": ["phase1"], "depends_on": ["measure"]}
      ]
    }

Guarantees:
* The whole file is validated before anything is written; every problem is reported
  with the task id and field where possible.
* The import runs in one SQLite transaction — a failure leaves the database unchanged.
* Re-importing identical content (even reformatted) is skipped. An edited file is a
  new import: ids are local to a file, so earlier tasks aren't updated (a warning says so).

Usable from code (``import_file`` / ``import_bytes`` / ``import_text``), from the UI's
Import button, and from the command line: ``python -m tasksapp.importer FILE [--db PATH]``.
"""
from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import re
import sys
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Optional, Union

from . import graph
from .graph import DEPENDS_ON, PART_OF, Edge
from .repository import Repository

FORMAT_VERSION = 1
STATUSES = {"todo": False, "done": True}          # file status -> is_completed
TOP_FIELDS = ("version", "project", "tasks")
TASK_FIELDS = ("id", "title", "description", "status", "due_date", "parents", "depends_on")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_PROJECT_COLOR = "#06B6D4"


# ---- result types ----------------------------------------------------------------
@dataclass
class ImportIssue:
    message: str
    task_id: Optional[str] = None
    field: Optional[str] = None
    index: Optional[int] = None          # position in "tasks" (0-based)

    def __str__(self) -> str:
        where = []
        if self.task_id is not None:
            where.append(f"task '{self.task_id}'")
        elif self.index is not None:
            where.append(f"tasks[{self.index}]")
        if self.field:
            where.append(self.field)
        return (" · ".join(where) + ": " if where else "") + self.message


@dataclass
class ImportResult:
    status: str                          # 'imported' | 'already_imported' | 'invalid'
    message: str = ""
    created: int = 0
    project_id: Optional[int] = None
    project_name: Optional[str] = None
    issues: list[ImportIssue] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.status != "invalid"


@dataclass
class _Task:
    local_id: str
    index: int
    title: str
    notes: str
    done: bool
    due: Optional[date]
    parents: list[str]
    depends_on: list[str]


@dataclass
class ValidatedFile:
    project: Optional[str]
    tasks: list[_Task]
    content_hash: str


# ---- validation (pure, no database) ------------------------------------------------
def _suggest(word: str, options) -> str:
    match = difflib.get_close_matches(word, list(options), n=1)
    return f" Did you mean '{match[0]}'?" if match else ""


def _norm_id(value: Any) -> Optional[str]:
    """Ids may be strings or integers; both are compared as strings."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def validate_text(text: str) -> tuple[Optional[ValidatedFile], list[ImportIssue]]:
    """Parse and check a whole file. Returns (validated, []) or (None, issues)."""
    try:
        doc = json.loads(text)
    except json.JSONDecodeError as e:
        return None, [ImportIssue(
            f"Malformed JSON at line {e.lineno}, column {e.colno}: {e.msg}.")]

    issues: list[ImportIssue] = []
    if not isinstance(doc, dict):
        return None, [ImportIssue('The file must be a JSON object like {"tasks": [...]}.')]
    for key in doc:
        if key not in TOP_FIELDS:
            issues.append(ImportIssue(f"Unknown top-level field '{key}'.{_suggest(key, TOP_FIELDS)}",
                                      field=key))
    if "version" in doc and doc["version"] != FORMAT_VERSION:
        issues.append(ImportIssue(f"Unsupported version {doc['version']!r}; expected 1.",
                                  field="version"))
    project = doc.get("project")
    if project is not None and (not isinstance(project, str) or not project.strip()):
        issues.append(ImportIssue("Must be a non-empty string.", field="project"))
        project = None
    tasks_raw = doc.get("tasks")
    if not isinstance(tasks_raw, list):
        issues.append(ImportIssue("Required: a list of task objects.", field="tasks"))
        return None, issues
    if not tasks_raw:
        issues.append(ImportIssue("The file contains no tasks.", field="tasks"))
        return None, issues

    tasks: list[_Task] = []
    first_index: dict[str, int] = {}
    for i, raw in enumerate(tasks_raw):
        if not isinstance(raw, dict):
            issues.append(ImportIssue("Each task must be an object.", index=i))
            continue
        tid = _norm_id(raw.get("id"))
        label = tid if tid is not None else None

        def bad(fld: str, msg: str) -> None:
            issues.append(ImportIssue(msg, task_id=label, field=fld, index=i))

        for key in raw:
            if key not in TASK_FIELDS:
                bad(key, f"Unknown field.{_suggest(key, TASK_FIELDS)}")
        if tid is None:
            bad("id", "Required: a non-empty string or integer.")
        elif tid in first_index:
            bad("id", f"Duplicate id (already used by tasks[{first_index[tid]}]).")
        else:
            first_index[tid] = i

        title = raw.get("title")
        if not isinstance(title, str) or not title.strip():
            bad("title", "Required: a non-empty string.")
            title = ""
        notes = raw.get("description", "")
        if notes is None:
            notes = ""
        if not isinstance(notes, str):
            bad("description", "Must be a string.")
            notes = ""
        status = raw.get("status", "todo")
        if not isinstance(status, str) or status not in STATUSES:
            bad("status", f"Must be one of: {', '.join(STATUSES)} (got {status!r}).")
            status = "todo"
        due = None
        due_raw = raw.get("due_date")
        if due_raw is not None:
            if not isinstance(due_raw, str) or not _DATE_RE.match(due_raw):
                bad("due_date", f"Must be a date like 2026-12-31 (got {due_raw!r}).")
            else:
                try:
                    due = date.fromisoformat(due_raw)
                except ValueError:
                    bad("due_date", f"Not a real date: {due_raw!r}.")
        rel: dict[str, list[str]] = {}
        for fld in ("parents", "depends_on"):
            value = raw.get(fld, [])
            if value is None:
                value = []
            if not isinstance(value, list):
                bad(fld, "Must be a list of task ids.")
                value = []
            ids: list[str] = []
            for j, ref in enumerate(value):
                rid = _norm_id(ref)
                if rid is None:
                    bad(f"{fld}[{j}]", f"Must be a task id (got {ref!r}).")
                elif rid in ids:
                    bad(f"{fld}[{j}]", f"'{rid}' is listed twice.")
                else:
                    ids.append(rid)
            rel[fld] = ids
        tasks.append(_Task(tid or f"#{i}", i, title.strip(), notes, STATUSES.get(status, False),
                           due, rel["parents"], rel["depends_on"]))

    # References and self-links (only meaningful once ids are known).
    declared = set(first_index)
    for t in tasks:
        for fld in ("parents", "depends_on"):
            for j, ref in enumerate(getattr(t, fld)):
                if ref == t.local_id:
                    issues.append(ImportIssue("A task can't list itself.", t.local_id,
                                              f"{fld}[{j}]", t.index))
                elif ref not in declared:
                    issues.append(ImportIssue(
                        f"Unknown id '{ref}'.{_suggest(ref, declared)}",
                        t.local_id, f"{fld}[{j}]", t.index))
    if issues:
        return None, issues

    # Cycles: per relationship, and mixed "waits on itself" (same rules as the app).
    edges = [Edge(PART_OF, t.local_id, p) for t in tasks for p in t.parents]
    edges += [Edge(DEPENDS_ON, t.local_id, d) for t in tasks for d in t.depends_on]
    for err in graph.validate(edges):
        fld = {"cycle": "parents" if "subtask" in err.message else "depends_on"}.get(err.code)
        issues.append(ImportIssue(err.message, err.path[0] if err.path else None, fld))
    if issues:
        return None, issues

    canonical = json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return ValidatedFile(
        project=project.strip() if isinstance(project, str) else None,
        tasks=tasks,
        content_hash=hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
    ), []


# ---- writing -----------------------------------------------------------------------
def _project_name(validated: ValidatedFile, source_name: Optional[str]) -> str:
    if validated.project:
        return validated.project
    if source_name:
        stem = Path(source_name).stem.replace("_", " ").replace("-", " ").strip()
        if stem:
            return stem[:1].upper() + stem[1:]
    return "Imported tasks"


def _fmt_when(iso: str) -> str:
    try:
        d = datetime.fromisoformat(iso)
        return f"{d:%b} {d.day}, {d.year}"
    except ValueError:
        return iso


def import_text(repo: Repository, text: str, source_name: Optional[str] = None) -> ImportResult:
    from . import commands

    try:
        document = json.loads(text)
    except json.JSONDecodeError:
        document = None
    if isinstance(document, dict) and document.get("version") == 2:
        try:
            result = commands.apply(repo, document)
            return ImportResult("imported", f"Applied {len(result['results'])} JSON operations.")
        except (ValueError, TypeError) as error:
            return ImportResult("invalid", "The JSON operations were rolled back.",
                                issues=[ImportIssue(f"version 2: {error}")])
    validated, issues = validate_text(text)
    if validated is None:
        return ImportResult("invalid", f"Nothing was imported — {len(issues)} problem(s) found.",
                            issues=issues)

    prev = repo.conn.execute(
        "SELECT imported_at, task_count, source_name FROM imports WHERE content_hash = ?",
        (validated.content_hash,)).fetchone()
    if prev:
        src = f" from '{prev['source_name']}'" if prev["source_name"] else ""
        return ImportResult(
            "already_imported",
            f"Already imported on {_fmt_when(prev['imported_at'])}{src} "
            f"({prev['task_count']} tasks). Nothing changed.")

    warnings = []
    if source_name:
        for row in repo.conn.execute(
            "SELECT imported_at, task_count FROM imports WHERE source_name = ? ORDER BY id",
            (source_name,)):
            warnings.append(
                f"'{source_name}' was imported before on {_fmt_when(row['imported_at'])} "
                f"({row['task_count']} tasks). Ids are local to each file, so this created new "
                f"tasks instead of updating those.")

    name = _project_name(validated, source_name)
    try:
        with repo.transaction():
            import_id = repo.conn.execute(
                "INSERT INTO imports (id, content_hash, source_name, task_count, imported_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (repo.new_id(), validated.content_hash, source_name, len(validated.tasks),
                 datetime.now().isoformat(timespec="seconds"))).lastrowid
            project = next((l for l in repo.get_user_lists()
                            if l.name.casefold() == name.casefold()), None)
            if project is None:
                project = repo.create_list(name, kind="project", color=_PROJECT_COLOR,
                                           icon="FOLDER_ROUNDED")
            ids: dict[str, int] = {}
            for t in validated.tasks:
                # Top-level tasks go in the project; subtasks live under their parents.
                task = repo.create_task(t.title, None if t.parents else project.id,
                                        due_date=t.due, notes=t.notes or None)
                ids[t.local_id] = task.id
                repo.conn.execute(
                    "INSERT INTO import_tasks (import_id, local_id, task_id) VALUES (?, ?, ?)",
                    (import_id, t.local_id, task.id))
            for t in validated.tasks:                     # file order = subtask order
                for p in t.parents:
                    repo.add_subtask(ids[p], ids[t.local_id])
                for d in t.depends_on:
                    repo.add_dependency(ids[t.local_id], ids[d])
            for t in validated.tasks:
                if t.done:
                    repo.complete_task(ids[t.local_id])
    except Exception as e:                                # rolled back by transaction()
        return ImportResult(
            "invalid", "The import failed and was rolled back; nothing changed.",
            issues=[ImportIssue(f"{type(e).__name__}: {e}")])

    n = len(validated.tasks)
    return ImportResult("imported", f"Imported {n} task{'s' if n != 1 else ''} into '{name}'.",
                        created=n, project_id=project.id, project_name=name, warnings=warnings)


def import_bytes(repo: Repository, data: bytes, source_name: Optional[str] = None) -> ImportResult:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        return ImportResult("invalid", "Nothing was imported.",
                            issues=[ImportIssue(f"The file isn't UTF-8 text ({e.reason}).")])
    return import_text(repo, text, source_name)


def import_file(repo: Repository, path: Union[str, Path]) -> ImportResult:
    p = Path(path)
    try:
        data = p.read_bytes()
    except OSError as e:
        return ImportResult("invalid", "Nothing was imported.",
                            issues=[ImportIssue(f"Can't read {p}: {e.strerror or e}")])
    return import_bytes(repo, data, p.name)


# ---- command line --------------------------------------------------------------------
def main(argv: Optional[list[str]] = None) -> int:
    from . import db
    from .seed import ensure_seeded

    ap = argparse.ArgumentParser(prog="python -m tasksapp.importer",
                                 description="Import tasks from a TasksApp JSON file.")
    ap.add_argument("file", help="path to the .json file")
    ap.add_argument("--db", help="database path (default: ~/.tasksapp/tasks.db)")
    args = ap.parse_args(argv)

    conn = db.connect(args.db) if args.db else db.connect()
    repo = Repository(conn)
    ensure_seeded(repo)
    result = import_file(repo, args.file)
    conn.close()

    print(result.message)
    for w in result.warnings:
        print(f"  note: {w}")
    for issue in result.issues:
        print(f"  - {issue}")
    return 0 if result.ok else 1


if __name__ == "__main__":
    sys.exit(main())
