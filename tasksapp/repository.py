"""All data access lives here — the single seam between the UI and SQLite.

Views call these methods and get back model objects; they never see SQL. Swapping in a
sync backend later means reimplementing this class, nothing else.
"""
from __future__ import annotations

import json
import sqlite3
import secrets
from contextlib import contextmanager
from datetime import date, datetime
from typing import Callable, Iterator, Optional

from . import graph
from . import recurrence as rec
from .graph import DEPENDS_ON, PART_OF, Edge, GraphError
from .models import DeleteImpact, Recurrence, Task, TaskList, TaskRef

SMART_SLUGS = ("today", "next", "important", "planned", "all")


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _today_iso() -> str:
    return date.today().isoformat()


class Repository:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self._tx_depth = 0
        self.on_commit: Optional[Callable[[], None]] = None
        self.random_ids = False

    def new_id(self) -> Optional[int]:
        """Keep existing IDs intact; synced writers allocate independent safe JSON integers."""
        return secrets.randbelow(2**52 - 1) + 1 if self.random_ids else None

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
            self._commit()

    def _commit(self) -> None:
        if self._tx_depth == 0:
            self.conn.commit()
            if self.on_commit is not None:
                self.on_commit()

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
            """INSERT INTO lists (id, slug, name, kind, color, icon, due_date, position, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (self.new_id(), slug, name, kind, color, icon, due_date.isoformat() if due_date else None, pos, _now()),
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
        """Delete a user list and the tasks that only lived there.

        A task of this list is deleted when it's left with no list *and* no parent,
        together with subtasks that belong only to it. Tasks in other lists, subtasks
        of surviving tasks, shared subtasks, and tasks that were never in this list
        are all kept. (Earlier versions deleted every list-less task in the database.)
        """
        row = self.conn.execute("SELECT kind FROM lists WHERE id = ?", (list_id,)).fetchone()
        if not row or row["kind"] == "smart":
            return  # smart lists are permanent
        with self.transaction():
            members = [r[0] for r in self.conn.execute(
                "SELECT task_id FROM task_lists WHERE list_id = ?", (list_id,))]
            self.conn.execute("DELETE FROM lists WHERE id = ?", (list_id,))
            homeless = {t for t in members
                        if not self._has_membership(t) and not self._parent_ids(t)}
            self._delete_tasks(self._owned_closure(homeless))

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
        task.subtask_done, task.subtask_total = self.subtask_progress(task.id)
        task.blocked_by = [] if task.is_completed else self.get_blockers(task.id)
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
            """INSERT INTO tasks (id, title, notes, due_date, is_important, position, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (self.new_id(), title, notes, due_date.isoformat() if due_date else None,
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

    # ---- deletion ----------------------------------------------------------------
    def _child_ids(self, task_id: int) -> list[int]:
        return [r[0] for r in self.conn.execute(
            "SELECT from_task_id FROM task_links WHERE kind = 'part_of' AND to_task_id = ?",
            (task_id,))]

    def _parent_ids(self, task_id: int) -> list[int]:
        return [r[0] for r in self.conn.execute(
            "SELECT to_task_id FROM task_links WHERE kind = 'part_of' AND from_task_id = ?",
            (task_id,))]

    def _has_membership(self, task_id: int) -> bool:
        return self.conn.execute(
            "SELECT 1 FROM task_lists WHERE task_id = ?", (task_id,)).fetchone() is not None

    def _owned_closure(self, seed: set[int]) -> set[int]:
        """``seed`` plus every descendant that belongs only to tasks in the set and
        isn't in any list itself — i.e. what would be left homeless."""
        return graph.closure(seed, self._child_ids, self._parent_ids,
                             eligible=lambda c: not self._has_membership(c))

    def _delete_tasks(self, ids: set[int]) -> None:
        if not ids:
            return
        marks = ",".join("?" * len(ids))
        rec_ids = [r[0] for r in self.conn.execute(
            f"SELECT recurrence_id FROM tasks WHERE id IN ({marks}) "
            "AND recurrence_id IS NOT NULL", tuple(ids))]
        # Cascades remove list memberships, completions and every task link.
        self.conn.execute(f"DELETE FROM tasks WHERE id IN ({marks})", tuple(ids))
        if rec_ids:
            self.conn.execute(
                f"DELETE FROM recurrences WHERE id IN ({','.join('?' * len(rec_ids))})",
                tuple(rec_ids))

    def preview_delete(self, task_id: int) -> Optional[DeleteImpact]:
        task = self.get_task(task_id)
        if task is None:
            return None
        owned = self._owned_closure({task_id}) - {task_id}
        return DeleteImpact(
            task=task,
            owned_subtasks=[t for t in (self.get_task(i) for i in sorted(owned)) if t],
            kept_subtasks=[t for t in self.get_subtasks(task_id) if t.id not in owned],
            dependents=self.get_dependents(task_id),
        )

    def delete_task(self, task_id: int, *, with_subtasks: bool = False) -> None:
        """Delete a task. Its links disappear (dependents stop waiting on it; parents
        just lose a subtask). With ``with_subtasks``, subtasks that belong *only* to
        it are deleted too; shared subtasks and ones in a list are always kept."""
        with self.transaction():
            ids = self._owned_closure({task_id}) if with_subtasks else {task_id}
            self._delete_tasks(ids)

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

    # ---- satisfaction rules ------------------------------------------------------
    # A one-off task is "satisfied" when it's completed (reopening it un-satisfies it).
    # A recurring task never stays completed, so it counts as satisfied once it has a
    # completion logged at/after a reference time: for a dependency, when the link was
    # created; for a subtask, when it was linked or the recurring parent last rolled over.
    @staticmethod
    def _satisfied_sql(t: str, since: str, alias: str = "cmp") -> str:
        return (
            f"(({t}.recurrence_id IS NULL AND {t}.is_completed = 1) OR "
            f"({t}.recurrence_id IS NOT NULL AND EXISTS (SELECT 1 FROM task_completions "
            f"{alias} WHERE {alias}.task_id = {t}.id AND {alias}.completed_at >= {since})))"
        )

    @staticmethod
    def _child_done_sql(child: str, link: str, parent: str) -> str:
        """Is subtask ``child`` done for ``parent`` (through link ``link``)?

        A recurring subtask counts when it was completed after being linked and after
        the parent's latest completion if the parent recurs (each cycle starts fresh).
        Completion row ids are monotonic, so they order events within the same second.
        """
        return (
            f"(({child}.recurrence_id IS NULL AND {child}.is_completed = 1) OR "
            f"({child}.recurrence_id IS NOT NULL AND EXISTS (SELECT 1 FROM task_completions cc "
            f"WHERE cc.task_id = {child}.id AND cc.completed_at >= {link}.created_at "
            f"AND cc.id > COALESCE(CASE WHEN {parent}.recurrence_id IS NOT NULL THEN "
            f"(SELECT MAX(pc.id) FROM task_completions pc WHERE pc.task_id = {parent}.id) "
            f"END, 0))))"
        )

    def get_blockers(self, task_id: int) -> list[TaskRef]:
        """Unsatisfied prerequisites of this task *or any of its ancestors* (waiting is
        inherited: a subtask of a waiting task waits too)."""
        rows = self.conn.execute(
            f"""WITH RECURSIVE anc(id) AS (
                    SELECT ?
                    UNION
                    SELECT l.to_task_id FROM task_links l JOIN anc ON l.from_task_id = anc.id
                    WHERE l.kind = 'part_of')
                SELECT DISTINCT p.id, p.title FROM anc
                JOIN task_links d ON d.kind = 'depends_on' AND d.from_task_id = anc.id
                JOIN tasks p ON p.id = d.to_task_id
                WHERE NOT {self._satisfied_sql('p', 'd.created_at')}
                ORDER BY p.title""",
            (task_id,)).fetchall()
        return [TaskRef(r["id"], r["title"]) for r in rows]

    def subtask_progress(self, task_id: int) -> tuple[int, int]:
        """(done, total) for the direct subtasks of ``task_id``."""
        row = self.conn.execute(
            f"""SELECT COUNT(*) AS total,
                       COALESCE(SUM(CASE WHEN {self._child_done_sql('c', 'l', 'par')}
                                    THEN 1 ELSE 0 END), 0) AS done
                FROM task_links l
                JOIN tasks c ON c.id = l.from_task_id
                JOIN tasks par ON par.id = l.to_task_id
                WHERE l.kind = 'part_of' AND l.to_task_id = ?""",
            (task_id,)).fetchone()
        return row["done"], row["total"]

    def get_open_subtasks(self, task_id: int) -> list[Task]:
        """Every unfinished task below ``task_id`` (all levels), for the
        "complete with subtasks?" prompt. Each comes with its parents hydrated, so the
        UI can flag ones shared with tasks outside this one."""
        out: dict[int, Task] = {}
        todo, seen = [task_id], {task_id}
        while todo:
            parent = todo.pop()
            rows = self.conn.execute(
                f"""SELECT c.*, {self._child_done_sql('c', 'l', 'par')} AS done
                    FROM task_links l
                    JOIN tasks c ON c.id = l.from_task_id
                    JOIN tasks par ON par.id = l.to_task_id
                    WHERE l.kind = 'part_of' AND l.to_task_id = ?
                    ORDER BY l.position""",
                (parent,)).fetchall()
            for r in rows:
                if not r["done"] and r["id"] not in out:
                    out[r["id"]] = self._hydrate(Task.from_row(r))
                if r["id"] not in seen:
                    seen.add(r["id"])
                    todo.append(r["id"])
        return list(out.values())

    def parents_ready(self, task_id: int) -> list[TaskRef]:
        """Open parents of ``task_id`` whose subtasks are now all done — the UI offers
        a one-tap "Complete parent" after a subtask is ticked."""
        ready = []
        for p in self.get_parents(task_id):
            if p.is_completed:
                continue
            done, total = self.subtask_progress(p.id)
            if total and done == total:
                ready.append(TaskRef(p.id, p.title))
        return ready

    # ---- completion (with recurrence) -----------------------------------------
    def complete_task(self, task_id: int, *, include_subtasks: bool = False) -> Task:
        """Mark a task done (hybrid rule: parents are never completed automatically).

        * One-off task: closed.
        * Recurring task: logs the completion and rolls to its next date. If it has
          subtasks, the ones that belong only to it are reopened for the next cycle
          (a reusable checklist); shared subtasks are left alone.
        * ``include_subtasks``: also completes every open subtask below it first.
        """
        with self.transaction():
            if include_subtasks:
                for sub in self.get_open_subtasks(task_id):
                    self._complete_one(sub.id)
            self._complete_one(task_id)
        return self.get_task(task_id)  # type: ignore[return-value]

    def _reset_checklist(self, task_id: int) -> None:
        """Reopen subtasks owned only by ``task_id`` (all levels; shared ones skipped)."""
        owned = graph.closure({task_id}, self._child_ids, self._parent_ids) - {task_id}
        if owned:
            marks = ",".join("?" * len(owned))
            self.conn.execute(
                f"UPDATE tasks SET is_completed = 0, completed_at = NULL "
                f"WHERE id IN ({marks}) AND recurrence_id IS NULL", tuple(owned))

    def _complete_one(self, task_id: int) -> None:
        task = self.get_task(task_id)
        if task is None:
            raise ValueError(f"No task {task_id}")
        if task.recurrence is None and task.is_completed:
            return                                    # already done; don't log twice
        self.conn.execute(
            "INSERT INTO task_completions (id, task_id, completed_on, completed_at) VALUES (?, ?, ?, ?)",
            (self.new_id(), task_id, _today_iso(), _now()),
        )
        if task.recurrence is not None:
            base = task.due_date or date.today()
            nxt = rec.next_occurrence(base, task.recurrence)
            self.conn.execute(
                "UPDATE tasks SET due_date = ?, is_completed = 0, completed_at = NULL WHERE id = ?",
                (nxt.isoformat(), task_id),
            )
            self._reset_checklist(task_id)
        else:
            self.conn.execute(
                "UPDATE tasks SET is_completed = 1, completed_at = ? WHERE id = ?",
                (_now(), task_id),
            )

    def uncomplete_task(self, task_id: int) -> None:
        self.conn.execute(
            "UPDATE tasks SET is_completed = 0, completed_at = NULL WHERE id = ?", (task_id,)
        )
        self._commit()

    # ---- actionable ("Next up") --------------------------------------------------
    def _actionable_sql(self, select: str, include_containers: bool) -> str:
        containers = "" if include_containers else f"""
              AND NOT EXISTS (
                  SELECT 1 FROM task_links l JOIN tasks c ON c.id = l.from_task_id
                  WHERE l.kind = 'part_of' AND l.to_task_id = t.id
                    AND NOT {self._child_done_sql('c', 'l', 't')})"""
        return f"""
            WITH RECURSIVE
            anc(task_id, anc_id) AS (          -- each open task paired with itself + ancestors
                SELECT id, id FROM tasks WHERE is_completed = 0
                UNION
                SELECT anc.task_id, l.to_task_id FROM anc
                JOIN task_links l ON l.kind = 'part_of' AND l.from_task_id = anc.anc_id),
            blocked(task_id) AS (              -- it, or an ancestor, waits on something open
                SELECT DISTINCT anc.task_id FROM anc
                JOIN task_links d ON d.kind = 'depends_on' AND d.from_task_id = anc.anc_id
                JOIN tasks p ON p.id = d.to_task_id
                WHERE NOT {self._satisfied_sql('p', 'd.created_at')})
            SELECT {select} FROM tasks t
            WHERE t.is_completed = 0
              -- a recurring task already done for this cycle isn't due again yet
              AND (t.recurrence_id IS NULL OR t.due_date IS NULL OR t.due_date <= ?)
              AND t.id NOT IN (SELECT task_id FROM blocked){containers}
            ORDER BY t.is_important DESC, t.due_date IS NULL, t.due_date, t.position"""

    def get_actionable_tasks(self, *, include_containers: bool = False) -> list[Task]:
        """Tasks you can work on right now.

        Actionable = unfinished, and neither the task nor any of its ancestors has an
        unsatisfied prerequisite. A recurring task counts as unfinished only once its
        current occurrence is due. By default, parents that still have open subtasks
        are left out (the subtasks are the doable work); they appear once their
        subtasks are done, ready to be ticked.
        """
        rows = self.conn.execute(
            self._actionable_sql("t.*", include_containers), (_today_iso(),)).fetchall()
        return [self._hydrate(Task.from_row(r)) for r in rows]

    def _actionable_ids(self) -> list[int]:
        return [r[0] for r in self.conn.execute(
            self._actionable_sql("t.id", False), (_today_iso(),))]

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
        if slug == "next":
            return ("id IN (SELECT value FROM json_each(?))", (json.dumps(self._actionable_ids()),))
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
                "INSERT INTO recurrences (id, freq, interval, anchor_date) VALUES (?, ?, ?, ?)",
                (self.new_id(), freq, max(1, interval), anchor),
            )
            self.conn.execute(
                "UPDATE tasks SET recurrence_id = ? WHERE id = ?", (cur.lastrowid, task_id)
            )
        self._commit()
