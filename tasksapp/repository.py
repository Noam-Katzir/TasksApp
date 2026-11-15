"""All data access lives here — the single seam between the UI and SQLite.

Views call these methods and get back model objects; they never see SQL. Swapping in a
sync backend later means reimplementing this class, nothing else.
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import date, datetime
from typing import Iterator, Optional

from . import graph
from . import recurrence as rec
from .graph import DEPENDS_ON, PART_OF, Edge, GraphError
from .models import Recurrence, Task, TaskList, TaskRef

SMART_SLUGS = ("today", "next", "important", "planned", "all")


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _today_iso() -> str:
    return date.today().isoformat()


class Repository:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self._tx_depth = 0

    # ---- transactions ------------------------------------------------------------
    @contextmanager
    def transaction(self) -> Iterator[None]:
        """All-or-nothing block. Nested use joins the outer transaction; any exception
        rolls everything back. Repository methods called inside don't commit early."""
        outer = self._tx_depth == 0
        if outer:
            if self.conn.in_transaction:
                self.conn.commit()               # flush an implicit transaction first
            self.conn.execute("BEGIN IMMEDIATE")
        self._tx_depth += 1
        try:
            yield
        except BaseException:
            self._tx_depth -= 1
            if outer:
                self.conn.rollback()
            raise
        self._tx_depth -= 1
        if outer:
            self.conn.commit()

    def _commit(self) -> None:
        if self._tx_depth == 0:
            self.conn.commit()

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
        self._commit()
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
        self._commit()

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
        self._commit()

    # ---- task membership (many-to-many) ---------------------------------------
    def add_task_to_list(self, task_id: int, list_id: int) -> None:
        self.conn.execute(
            "INSERT OR IGNORE INTO task_lists (task_id, list_id, added_at) VALUES (?, ?, ?)",
            (task_id, list_id, _now()),
        )
        self._commit()

    def remove_task_from_list(self, task_id: int, list_id: int) -> None:
        self.conn.execute(
            "DELETE FROM task_lists WHERE task_id = ? AND list_id = ?", (task_id, list_id)
        )
        self._commit()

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
        task.parents = [
            TaskRef(r["id"], r["title"]) for r in self.conn.execute(
                """SELECT t.id, t.title FROM task_links l JOIN tasks t ON t.id = l.to_task_id
                   WHERE l.kind = 'part_of' AND l.from_task_id = ? ORDER BY t.title""",
                (task.id,))
        ]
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
        self._commit()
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
        self._commit()

    def toggle_important(self, task_id: int) -> None:
        self.conn.execute(
            "UPDATE tasks SET is_important = 1 - is_important WHERE id = ?", (task_id,)
        )
        self._commit()

    def delete_task(self, task_id: int) -> None:
        self.conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
        self._commit()

    # ---- task graph: subtasks (part_of) and dependencies (depends_on) ------------
    # A link row reads "from_task <kind> to_task". Both ends are the same task objects
    # everywhere, so completing a shared subtask once updates every parent.
    def _edges(self) -> list[Edge]:
        rows = self.conn.execute(
            "SELECT kind, from_task_id, to_task_id FROM task_links").fetchall()
        return [Edge(r["kind"], r["from_task_id"], r["to_task_id"]) for r in rows]

    def _title(self, task_id: int) -> str:
        row = self.conn.execute("SELECT title FROM tasks WHERE id = ?", (task_id,)).fetchone()
        return row["title"] if row else f"#{task_id}"

    def _task_exists(self, task_id: int) -> bool:
        return self.conn.execute(
            "SELECT 1 FROM tasks WHERE id = ?", (task_id,)).fetchone() is not None

    def check_link(self, kind: str, from_id: int, to_id: int) -> None:
        """Raise GraphError if ``from_id <kind> to_id`` isn't allowed (missing task,
        self-link, or a cycle — see tasksapp/graph.py for the rules)."""
        for tid in (from_id, to_id):
            if not self._task_exists(tid):
                raise GraphError("missing", f"Task #{tid} doesn't exist.")
        graph.check_new_edge(self._edges(), Edge(kind, from_id, to_id), self._title)

    def _add_link(self, kind: str, from_id: int, to_id: int) -> bool:
        """Insert a link after validating it. Returns False if it already existed."""
        if self.conn.execute(
            "SELECT 1 FROM task_links WHERE kind = ? AND from_task_id = ? AND to_task_id = ?",
            (kind, from_id, to_id),
        ).fetchone():
            return False
        self.check_link(kind, from_id, to_id)
        pos = self.conn.execute(
            "SELECT COALESCE(MAX(position), 0) + 1 FROM task_links "
            "WHERE kind = ? AND to_task_id = ?", (kind, to_id)).fetchone()[0]
        self.conn.execute(
            """INSERT INTO task_links (from_task_id, to_task_id, kind, position, created_at)
               VALUES (?, ?, ?, ?, ?)""",
            (from_id, to_id, kind, pos, _now()),
        )
        self._commit()
        return True

    def _remove_link(self, kind: str, from_id: int, to_id: int) -> None:
        self.conn.execute(
            "DELETE FROM task_links WHERE kind = ? AND from_task_id = ? AND to_task_id = ?",
            (kind, from_id, to_id),
        )
        self._commit()

    def add_subtask(self, parent_id: int, child_id: int) -> bool:
        """Make ``child_id`` part of ``parent_id`` (a task may have several parents)."""
        return self._add_link(PART_OF, child_id, parent_id)

    def remove_subtask(self, parent_id: int, child_id: int) -> None:
        self._remove_link(PART_OF, child_id, parent_id)

    def create_subtask(
        self, parent_id: int, title: str, *, due_date: Optional[date] = None,
        notes: Optional[str] = None,
    ) -> Task:
        """Create a new task directly under ``parent_id`` (no list membership needed)."""
        if not self._task_exists(parent_id):
            raise GraphError("missing", f"Task #{parent_id} doesn't exist.")
        with self.transaction():
            task = self.create_task(title, None, due_date=due_date, notes=notes)
            self.add_subtask(parent_id, task.id)
        return self.get_task(task.id)  # type: ignore[return-value]

    def add_dependency(self, task_id: int, prerequisite_id: int) -> bool:
        """``task_id`` waits for ``prerequisite_id`` to finish."""
        return self._add_link(DEPENDS_ON, task_id, prerequisite_id)

    def remove_dependency(self, task_id: int, prerequisite_id: int) -> None:
        self._remove_link(DEPENDS_ON, task_id, prerequisite_id)

    def _linked_tasks(self, sql: str, task_id: int) -> list[Task]:
        rows = self.conn.execute(sql, (task_id,)).fetchall()
        return [self._hydrate(Task.from_row(r)) for r in rows]

    def get_subtasks(self, parent_id: int) -> list[Task]:
        return self._linked_tasks(
            """SELECT t.* FROM task_links l JOIN tasks t ON t.id = l.from_task_id
               WHERE l.kind = 'part_of' AND l.to_task_id = ? ORDER BY l.position, t.id""",
            parent_id)

    def get_parents(self, task_id: int) -> list[Task]:
        return self._linked_tasks(
            """SELECT t.* FROM task_links l JOIN tasks t ON t.id = l.to_task_id
               WHERE l.kind = 'part_of' AND l.from_task_id = ? ORDER BY t.title""",
            task_id)

    def get_prerequisites(self, task_id: int) -> list[Task]:
        return self._linked_tasks(
            """SELECT t.* FROM task_links l JOIN tasks t ON t.id = l.to_task_id
               WHERE l.kind = 'depends_on' AND l.from_task_id = ? ORDER BY l.position, t.id""",
            task_id)

    def get_dependents(self, task_id: int) -> list[Task]:
        return self._linked_tasks(
            """SELECT t.* FROM task_links l JOIN tasks t ON t.id = l.from_task_id
               WHERE l.kind = 'depends_on' AND l.to_task_id = ? ORDER BY t.title""",
            task_id)

    def link_candidates(self, task_id: int, role: str) -> list[Task]:
        """Open tasks that can be linked to ``task_id`` without breaking a rule.

        ``role`` is what the *candidate* becomes: 'subtask', 'parent' or 'prerequisite'.
        Used by the UI picker so invalid choices are never offered.
        """
        make = {
            "subtask": lambda c: Edge(PART_OF, c, task_id),
            "parent": lambda c: Edge(PART_OF, task_id, c),
            "prerequisite": lambda c: Edge(DEPENDS_ON, task_id, c),
        }[role]
        edges = self._edges()
        existing = set(edges)
        rows = self.conn.execute(
            "SELECT * FROM tasks WHERE is_completed = 0 AND id != ? "
            "ORDER BY is_important DESC, title COLLATE NOCASE", (task_id,)).fetchall()
        out = []
        for r in rows:
            edge = make(r["id"])
            if edge in existing:
                continue
            if graph.validate(edges + [edge]):
                continue
            out.append(Task.from_row(r))
        return out

    # ---- completion (with recurrence) -----------------------------------------
    def complete_task(self, task_id: int) -> Task:
        """Mark a task done. If it recurs, advance it to the next occurrence instead of
        closing it, and log the completion for history."""
        task = self.get_task(task_id)
        if task is None:
            raise ValueError(f"No task {task_id}")
        self.conn.execute(
            "INSERT INTO task_completions (task_id, completed_on, completed_at) VALUES (?, ?, ?)",
            (task_id, _today_iso(), _now()),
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
        self._commit()
        return self.get_task(task_id)  # type: ignore[return-value]

    def uncomplete_task(self, task_id: int) -> None:
        self.conn.execute(
            "UPDATE tasks SET is_completed = 0, completed_at = NULL WHERE id = ?", (task_id,)
        )
        self._commit()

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
        self._commit()
