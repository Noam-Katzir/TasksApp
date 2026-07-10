"""All data access lives here — the single seam between the UI and SQLite.

Views call these methods and get back model objects; they never see SQL. Swapping in a
sync backend later means reimplementing this class, nothing else.
"""
from __future__ import annotations

import sqlite3
from datetime import date, datetime
from typing import Optional

from . import recurrence as rec
from .models import Recurrence, Task, TaskList

SMART_SLUGS = ("today", "important", "planned", "all")


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _today_iso() -> str:
    return date.today().isoformat()


class Repository:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    # ---- lists -----------------------------------------------------------------
    def get_lists(self) -> list[TaskList]:
        rows = self.conn.execute(
            "SELECT * FROM lists ORDER BY kind='smart' DESC, position, id"
        ).fetchall()
        return [TaskList.from_row(r) for r in rows]

    def get_user_lists(self) -> list[TaskList]:
        rows = self.conn.execute(
            "SELECT * FROM lists WHERE kind != 'smart' ORDER BY position, id"
        ).fetchall()
        return [TaskList.from_row(r) for r in rows]

    def get_smart_lists(self) -> list[TaskList]:
        rows = self.conn.execute(
            "SELECT * FROM lists WHERE kind = 'smart' ORDER BY position, id"
        ).fetchall()
        return [TaskList.from_row(r) for r in rows]

    def get_list(self, list_id: int) -> Optional[TaskList]:
        row = self.conn.execute("SELECT * FROM lists WHERE id = ?", (list_id,)).fetchone()
        return TaskList.from_row(row) if row else None

    def get_list_by_slug(self, slug: str) -> Optional[TaskList]:
        row = self.conn.execute("SELECT * FROM lists WHERE slug = ?", (slug,)).fetchone()
        return TaskList.from_row(row) if row else None

    def create_list(
        self,
        name: str,
        kind: str = "list",
        color: Optional[str] = None,
        icon: Optional[str] = None,
        due_date: Optional[date] = None,
        slug: Optional[str] = None,
    ) -> TaskList:
        pos = self.conn.execute(
            "SELECT COALESCE(MAX(position), 0) + 1 FROM lists WHERE kind != 'smart'"
        ).fetchone()[0]
        cur = self.conn.execute(
            """INSERT INTO lists (slug, name, kind, color, icon, due_date, position, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (slug, name, kind, color, icon, due_date.isoformat() if due_date else None, pos, _now()),
        )
        self.conn.commit()
        return self.get_list(cur.lastrowid)  # type: ignore[arg-type]

    def update_list(
        self,
        list_id: int,
        *,
        name: Optional[str] = None,
        color: Optional[str] = None,
        icon: Optional[str] = None,
        due_date: Optional[date] = None,
        clear_due: bool = False,
    ) -> None:
        sets, params = [], []
        if name is not None:
            sets.append("name = ?"); params.append(name)
        if color is not None:
            sets.append("color = ?"); params.append(color)
        if icon is not None:
            sets.append("icon = ?"); params.append(icon)
        if clear_due:
            sets.append("due_date = NULL")
        elif due_date is not None:
            sets.append("due_date = ?"); params.append(due_date.isoformat())
        if not sets:
            return
        params.append(list_id)
        self.conn.execute(f"UPDATE lists SET {', '.join(sets)} WHERE id = ?", params)
        self.conn.commit()

    def delete_list(self, list_id: int) -> None:
        """Delete a user list. Tasks that end up in no list at all are removed too."""
        row = self.conn.execute("SELECT kind FROM lists WHERE id = ?", (list_id,)).fetchone()
        if not row or row["kind"] == "smart":
            return  # smart lists are permanent
        self.conn.execute("DELETE FROM lists WHERE id = ?", (list_id,))
        # Cascade removed the memberships; drop now-orphaned tasks.
        self.conn.execute(
            "DELETE FROM tasks WHERE id NOT IN (SELECT task_id FROM task_lists)"
        )
        self.conn.commit()

    # ---- task membership (many-to-many) ---------------------------------------
    def add_task_to_list(self, task_id: int, list_id: int) -> None:
        self.conn.execute(
            "INSERT OR IGNORE INTO task_lists (task_id, list_id, added_at) VALUES (?, ?, ?)",
            (task_id, list_id, _now()),
        )
        self.conn.commit()

    def remove_task_from_list(self, task_id: int, list_id: int) -> None:
        self.conn.execute(
            "DELETE FROM task_lists WHERE task_id = ? AND list_id = ?", (task_id, list_id)
        )
        self.conn.commit()

    def get_list_ids_for_task(self, task_id: int) -> list[int]:
        rows = self.conn.execute(
            "SELECT list_id FROM task_lists WHERE task_id = ?", (task_id,)
        ).fetchall()
        return [r["list_id"] for r in rows]

    def set_task_lists(self, task_id: int, list_ids: list[int]) -> None:
        """Replace the set of *user* lists a task belongs to (smart lists excepted)."""
        keep = set(list_ids)
        current = set(self.get_list_ids_for_task(task_id))
        for lid in keep - current:
            self.add_task_to_list(task_id, lid)
        for lid in current - keep:
            self.remove_task_from_list(task_id, lid)

    # ---- tasks -----------------------------------------------------------------
    def _hydrate(self, task: Task) -> Task:
        task.list_ids = self.get_list_ids_for_task(task.id)
        if task.recurrence_id:
            task.recurrence = self.get_recurrence(task.recurrence_id)
        return task

    def get_task(self, task_id: int) -> Optional[Task]:
        row = self.conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        return self._hydrate(Task.from_row(row)) if row else None

    def create_task(
        self,
        title: str,
        list_id: Optional[int] = None,
        *,
        due_date: Optional[date] = None,
        notes: Optional[str] = None,
        is_important: bool = False,
    ) -> Task:
        pos = self.conn.execute(
            "SELECT COALESCE(MAX(position), 0) + 1 FROM tasks"
        ).fetchone()[0]
        cur = self.conn.execute(
            """INSERT INTO tasks (title, notes, due_date, is_important, position, created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (title, notes, due_date.isoformat() if due_date else None,
             int(is_important), pos, _now()),
        )
        task_id = cur.lastrowid
        if list_id is not None and not self._is_smart(list_id):
            self.add_task_to_list(task_id, list_id)  # type: ignore[arg-type]
        self.conn.commit()
        return self.get_task(task_id)  # type: ignore[arg-type]

    def update_task(
        self,
        task_id: int,
        *,
        title: Optional[str] = None,
        notes: Optional[str] = None,
        due_date: Optional[date] = None,
        clear_due: bool = False,
        is_important: Optional[bool] = None,
    ) -> None:
        sets, params = [], []
        if title is not None:
            sets.append("title = ?"); params.append(title)
        if notes is not None:
            sets.append("notes = ?"); params.append(notes)
        if clear_due:
            sets.append("due_date = NULL")
        elif due_date is not None:
            sets.append("due_date = ?"); params.append(due_date.isoformat())
        if is_important is not None:
            sets.append("is_important = ?"); params.append(int(is_important))
        if not sets:
            return
        params.append(task_id)
        self.conn.execute(f"UPDATE tasks SET {', '.join(sets)} WHERE id = ?", params)
        self.conn.commit()

    def toggle_important(self, task_id: int) -> None:
        self.conn.execute(
            "UPDATE tasks SET is_important = 1 - is_important WHERE id = ?", (task_id,)
        )
        self.conn.commit()

    def delete_task(self, task_id: int) -> None:
        self.conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
        self.conn.commit()

    # ---- completion (with recurrence) -----------------------------------------
    def complete_task(self, task_id: int) -> Task:
        """Mark a task done. If it recurs, advance it to the next occurrence instead of
        closing it, and log the completion for history."""
        task = self.get_task(task_id)
        if task is None:
            raise ValueError(f"No task {task_id}")
        self.conn.execute(
            "INSERT INTO task_completions (task_id, completed_on) VALUES (?, ?)",
            (task_id, _today_iso()),
        )
        if task.recurrence is not None:
            base = task.due_date or date.today()
            nxt = rec.next_occurrence(base, task.recurrence)
            self.conn.execute(
                "UPDATE tasks SET due_date = ?, is_completed = 0, completed_at = NULL WHERE id = ?",
                (nxt.isoformat(), task_id),
            )
        else:
            self.conn.execute(
                "UPDATE tasks SET is_completed = 1, completed_at = ? WHERE id = ?",
                (_now(), task_id),
            )
        self.conn.commit()
        return self.get_task(task_id)  # type: ignore[return-value]

    def uncomplete_task(self, task_id: int) -> None:
        self.conn.execute(
            "UPDATE tasks SET is_completed = 0, completed_at = NULL WHERE id = ?", (task_id,)
        )
        self.conn.commit()

    # ---- queries per list ------------------------------------------------------
    def _is_smart(self, list_id: int) -> bool:
        row = self.conn.execute("SELECT kind FROM lists WHERE id = ?", (list_id,)).fetchone()
        return bool(row and row["kind"] == "smart")

    def get_tasks_for_list(self, list_obj: TaskList, include_completed: bool = True):
        """Return (active_tasks, completed_tasks) for any list, smart or not."""
        where, params = self._scope_clause(list_obj)
        rows = self.conn.execute(
            f"SELECT * FROM tasks WHERE {where} ORDER BY is_important DESC, "
            f"due_date IS NULL, due_date, position",
            params,
        ).fetchall()
        active, done = [], []
        for r in rows:
            t = self._hydrate(Task.from_row(r))
            (done if t.is_completed else active).append(t)
        return active, (done if include_completed else [])

    def _scope_clause(self, list_obj: TaskList) -> tuple[str, tuple]:
        """Build the WHERE clause selecting a list's tasks (smart lists are computed)."""
        if list_obj.kind != "smart":
            return ("id IN (SELECT task_id FROM task_lists WHERE list_id = ?)", (list_obj.id,))
        slug = list_obj.slug
        if slug == "important":
            return ("is_important = 1", ())
        if slug == "planned":
            return ("due_date IS NOT NULL", ())
        if slug == "today":
            today = _today_iso()
            return (
                "(due_date <= ? OR id IN (SELECT task_id FROM task_lists WHERE list_id = ?))",
                (today, list_obj.id),
            )
        # 'all' — every task
        return ("1 = 1", ())

    def count_active(self, list_obj: TaskList) -> int:
        where, params = self._scope_clause(list_obj)
        return self.conn.execute(
            f"SELECT COUNT(*) FROM tasks WHERE ({where}) AND is_completed = 0", params
        ).fetchone()[0]

    # ---- recurrence ------------------------------------------------------------
    def get_recurrence(self, rec_id: int) -> Optional[Recurrence]:
        row = self.conn.execute("SELECT * FROM recurrences WHERE id = ?", (rec_id,)).fetchone()
        return Recurrence.from_row(row) if row else None

    def set_recurrence(self, task_id: int, freq: Optional[str], interval: int = 1) -> None:
        """Attach/replace/remove a recurrence on a task. ``freq=None`` clears it."""
        task = self.get_task(task_id)
        if task is None:
            return
        # drop any existing recurrence row
        if task.recurrence_id:
            self.conn.execute("UPDATE tasks SET recurrence_id = NULL WHERE id = ?", (task_id,))
            self.conn.execute("DELETE FROM recurrences WHERE id = ?", (task.recurrence_id,))
        if freq:
            anchor = (task.due_date or date.today()).isoformat()
            cur = self.conn.execute(
                "INSERT INTO recurrences (freq, interval, anchor_date) VALUES (?, ?, ?)",
                (freq, max(1, interval), anchor),
            )
            self.conn.execute(
                "UPDATE tasks SET recurrence_id = ? WHERE id = ?", (cur.lastrowid, task_id)
            )
        self.conn.commit()
