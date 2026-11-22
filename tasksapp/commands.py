"""Versioned JSON task and list operations shared by imports and the API."""
from __future__ import annotations

import hashlib
import json
from datetime import date
from typing import Any

from .repository import Repository


class CommandError(ValueError):
    pass


class ConflictError(CommandError):
    pass


def version(value: Any) -> str:
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


def task_document(repo: Repository, task_id: int) -> dict:
    task = repo.get_task(task_id)
    if task is None:
        raise CommandError(f"Task {task_id} does not exist.")
    data = {
        "id": task.id, "title": task.title, "description": task.notes or "",
        "status": "done" if task.is_completed else "todo",
        "due_date": task.due_date.isoformat() if task.due_date else None,
        "important": task.is_important, "list_ids": sorted(task.list_ids or []),
        "parents": sorted(p.id for p in task.parents),
        "depends_on": sorted(p.id for p in repo.get_prerequisites(task.id)),
        "repeat": {"frequency": task.recurrence.freq, "interval": task.recurrence.interval}
        if task.recurrence else None,
        "blocked_by": [p.id for p in task.blocked_by],
        "open_subtasks": [s.id for s in repo.get_open_subtasks(task.id)],
    }
    # Completion and link timestamps matter for recurring dependency satisfaction.
    history = [dict(row) for row in repo.conn.execute(
        "SELECT * FROM task_completions WHERE task_id=? ORDER BY id", (task_id,))]
    links = [dict(row) for row in repo.conn.execute(
        "SELECT * FROM task_links WHERE from_task_id=? OR to_task_id=? "
        "ORDER BY kind,from_task_id,to_task_id", (task_id, task_id))]
    family = {task_id}
    pending = [task_id]
    while pending:
        for child in repo._child_ids(pending.pop()):
            if child not in family:
                family.add(child)
                pending.append(child)
    descendants = [dict(row) for item_id in sorted(family) for row in repo.conn.execute(
        "SELECT * FROM tasks WHERE id=?", (item_id,))]
    data["version"] = version([data, history, links, descendants])
    return data


def list_document(repo: Repository, list_id: int) -> dict:
    row = repo.conn.execute("SELECT * FROM lists WHERE id=?", (list_id,)).fetchone()
    if row is None:
        raise CommandError(f"List {list_id} does not exist.")
    data = dict(row)
    members = [task_document(repo, row[0]) for row in repo.conn.execute(
        "SELECT task_id FROM task_lists WHERE list_id=? ORDER BY task_id", (list_id,))]
    data["version"] = version([data, members])
    return data


def _keys(value: dict, allowed: set[str], label: str) -> None:
    unknown = set(value) - allowed
    if unknown:
        raise CommandError(f"{label}: unknown fields {', '.join(sorted(unknown))}.")


def _date(value: Any) -> date | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise CommandError("due_date must be YYYY-MM-DD or null.")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as error:
        raise CommandError("due_date must be a real YYYY-MM-DD date.") from error
    if parsed.isoformat() != value:
        raise CommandError("due_date must be YYYY-MM-DD.")
    return parsed


def _text(value: Any, field: str, *, empty: bool = False) -> str:
    if not isinstance(value, str) or (not empty and not value.strip()):
        raise CommandError(f"{field} must be {'text' if empty else 'non-empty text'}.")
    return value if empty else value.strip()


def _id(value: Any, references: dict[str, int]) -> int:
    if isinstance(value, str) and value in references:
        return references[value]
    if type(value) is not int or value <= 0 or value > 2**63 - 1:
        raise CommandError(f"Invalid ID {value!r}; use a positive integer or a preceding ref.")
    return value


def _check_version(document: dict, operation: dict) -> None:
    if operation.get("expected_version") != document["version"]:
        raise ConflictError(f"Version conflict for ID {document['id']}. Refresh before editing.")


def _task_fields(repo: Repository, task_id: int, fields: dict, refs: dict[str, int]) -> None:
    _keys(fields, {"title", "description", "due_date", "important", "list_ids",
                   "parents", "depends_on", "repeat"}, "task fields")
    arguments = {}
    if "title" in fields:
        arguments["title"] = _text(fields["title"], "title")
    if "description" in fields:
        arguments["notes"] = _text(fields["description"], "description", empty=True)
    if "important" in fields:
        if type(fields["important"]) is not bool:
            raise CommandError("important must be true or false.")
        arguments["is_important"] = fields["important"]
    if "due_date" in fields:
        arguments["due_date"] = _date(fields["due_date"])
        arguments["clear_due"] = fields["due_date"] is None
    repo.update_task(task_id, **arguments)
    for field, kind in (("parents", "part_of"), ("depends_on", "depends_on"),
                        ("list_ids", "membership")):
        if field not in fields:
            continue
        values = fields[field]
        if not isinstance(values, list):
            raise CommandError(f"{field} must be an array.")
        ids = [_id(value, refs) for value in values]
        if len(set(ids)) != len(ids):
            raise CommandError(f"{field} contains duplicate IDs.")
        if kind == "membership":
            if any(repo.get_list(item) is None for item in ids):
                raise CommandError("list_ids contains an unknown list.")
            repo.set_task_lists(task_id, ids)
        else:
            repo.conn.execute("DELETE FROM task_links WHERE kind=? AND from_task_id=?",
                              (kind, task_id))
            for linked_id in ids:
                if repo.get_task(linked_id) is None:
                    raise CommandError(f"{field}: task {linked_id} does not exist.")
                if kind == "part_of":
                    repo.add_subtask(linked_id, task_id)
                else:
                    repo.add_dependency(task_id, linked_id)
    if "repeat" in fields:
        repeat = fields["repeat"]
        if repeat is None:
            repo.set_recurrence(task_id, None)
        else:
            if not isinstance(repeat, dict):
                raise CommandError("repeat must be an object or null.")
            _keys(repeat, {"frequency", "interval"}, "repeat")
            frequency, interval = repeat.get("frequency"), repeat.get("interval", 1)
            if frequency not in ("daily", "weekly", "monthly", "yearly"):
                raise CommandError("repeat.frequency must be daily, weekly, monthly or yearly.")
            if type(interval) is not int or not 1 <= interval <= 10000:
                raise CommandError("repeat.interval must be an integer from 1 to 10000.")
            repo.set_recurrence(task_id, frequency, interval)


def apply(repo: Repository, document: Any) -> dict:
    if not isinstance(document, dict):
        raise CommandError("The command file must be an object.")
    _keys(document, {"version", "request_id", "operations"}, "document")
    if document.get("version") != 2:
        raise CommandError("Command files require version 2.")
    request_id = _text(document.get("request_id"), "request_id")
    if len(request_id) > 200:
        raise CommandError("request_id must be at most 200 characters.")
    operations = document.get("operations")
    if not isinstance(operations, list) or not 1 <= len(operations) <= 1000:
        raise CommandError("operations must contain 1 to 1000 operations.")
    digest = version(document)
    with repo.transaction():
        repo.conn.execute("CREATE TABLE IF NOT EXISTS command_requests "
                          "(request_id TEXT PRIMARY KEY, digest TEXT NOT NULL, result TEXT NOT NULL)")
        previous = repo.conn.execute("SELECT digest,result FROM command_requests WHERE request_id=?",
                                     (request_id,)).fetchone()
        if previous:
            if previous["digest"] != digest:
                raise ConflictError("request_id was already used for different commands.")
            return json.loads(previous["result"])
        refs: dict[str, int] = {}
        results = []
        for index, operation in enumerate(operations):
            try:
                results.append(_operation(repo, operation, refs))
            except (ValueError, TypeError) as error:
                error_type = ConflictError if isinstance(error, ConflictError) else CommandError
                raise error_type(f"operations[{index}]: {error}") from error
        result = {"request_id": request_id, "results": results}
        repo.conn.execute("INSERT INTO command_requests VALUES (?,?,?)",
                          (request_id, digest, json.dumps(result)))
    return result


def _operation(repo: Repository, op: Any, refs: dict[str, int]) -> dict:
    if not isinstance(op, dict):
        raise CommandError("Each operation must be an object.")
    _keys(op, {"action", "id", "ref", "expected_version", "fields", "include_subtasks",
               "confirm_blocked", "with_subtasks"}, "operation")
    action = op.get("action")
    fields = op.get("fields", {})
    if not isinstance(fields, dict):
        raise CommandError("fields must be an object.")
    if action in ("create_task", "create_list"):
        ref = op.get("ref")
        if ref is not None and (not isinstance(ref, str) or not ref.startswith("@") or ref in refs):
            raise CommandError("ref must be a unique string starting with @.")
        if action == "create_task":
            title = _text(fields.get("title"), "title")
            task_id = repo.create_task(title).id
            if ref:
                refs[ref] = task_id
            _task_fields(repo, task_id, fields, refs)
            return task_document(repo, task_id)
        _keys(fields, {"name", "kind", "color", "icon", "due_date"}, "list fields")
        kind = fields.get("kind", "list")
        if kind not in ("list", "project"):
            raise CommandError("kind must be list or project.")
        for key in ("color", "icon"):
            if key in fields:
                _text(fields[key], key)
        item = repo.create_list(_text(fields.get("name"), "name"), kind=kind,
                                color=fields.get("color"), icon=fields.get("icon"),
                                due_date=_date(fields.get("due_date")))
        if ref:
            refs[ref] = item.id
        return list_document(repo, item.id)

    item_id = _id(op.get("id"), refs)
    if action in ("update_task", "delete_task", "complete_task", "reopen_task"):
        current = task_document(repo, item_id)
        _check_version(current, op)
        if action == "update_task":
            _task_fields(repo, item_id, fields, refs)
        elif action == "delete_task":
            if type(op.get("with_subtasks", False)) is not bool:
                raise CommandError("with_subtasks must be boolean.")
            repo.delete_task(item_id, with_subtasks=op.get("with_subtasks", False))
            return {"id": item_id, "deleted": True}
        elif action == "reopen_task":
            repo.uncomplete_task(item_id)
        else:
            for flag in ("include_subtasks", "confirm_blocked"):
                if type(op.get(flag, False)) is not bool:
                    raise CommandError(f"{flag} must be boolean.")
            if current["blocked_by"] and not op.get("confirm_blocked"):
                raise CommandError("Task is blocked; confirm_blocked=true is required.")
            if current["open_subtasks"] and "include_subtasks" not in op:
                raise CommandError("Choose include_subtasks=true or false for this parent.")
            repo.complete_task(item_id, include_subtasks=op.get("include_subtasks", False))
        return task_document(repo, item_id)
    if action in ("update_list", "delete_list"):
        current = list_document(repo, item_id)
        _check_version(current, op)
        if current["kind"] == "smart":
            raise CommandError("Built-in smart lists cannot be changed through commands.")
        if action == "delete_list":
            repo.delete_list(item_id)
            return {"id": item_id, "deleted": True}
        _keys(fields, {"name", "color", "icon", "due_date"}, "list fields")
        args = {key: _text(fields[key], key) for key in ("name", "color", "icon")
                if key in fields}
        if "due_date" in fields:
            args["due_date"] = _date(fields["due_date"])
            args["clear_due"] = fields["due_date"] is None
        repo.update_list(item_id, **args)
        return list_document(repo, item_id)
    raise CommandError(f"Unknown action {action!r}.")
