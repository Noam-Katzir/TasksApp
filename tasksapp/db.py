"""SQLite connection, schema, and migrations.

The schema is deliberately normalized (a `task_lists` join table) so that a task can
belong to several lists at once, and so a cloud-sync layer can be layered on later
without reshaping the data.
"""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path

SCHEMA_VERSION = 1


def default_db_path() -> Path:
    """Resolve a per-user location for the database file.

    Desktop: ``~/.tasksapp/tasks.db``. On Android/Flet the home dir maps to the app's
    private storage, so the same call works there. Override with ``TASKSAPP_DB``
    (handy for tests, which point it at a temp file or ``:memory:``).
    """
    override = os.environ.get("TASKSAPP_DB")
    if override:
        return Path(override)
    root = Path.home() / ".tasksapp"
    root.mkdir(parents=True, exist_ok=True)
    return root / "tasks.db"


def connect(db_path: str | Path | None = None) -> sqlite3.Connection:
    """Open a connection with sane defaults and ensure the schema is present."""
    path = str(db_path) if db_path is not None else str(default_db_path())
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    _migrate(conn)
    return conn


SCHEMA = """
CREATE TABLE IF NOT EXISTS lists (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    slug        TEXT UNIQUE,                       -- set for built-in smart lists only
    name        TEXT NOT NULL,
    kind        TEXT NOT NULL DEFAULT 'list',      -- 'smart' | 'list' | 'project'
    color       TEXT,
    icon        TEXT,
    due_date    TEXT,                              -- ISO date; used by projects
    position    INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS recurrences (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    freq        TEXT NOT NULL,                     -- 'daily' | 'weekly' | 'monthly' | 'yearly'
    interval    INTEGER NOT NULL DEFAULT 1,
    anchor_date TEXT
);

CREATE TABLE IF NOT EXISTS tasks (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    title         TEXT NOT NULL,
    notes         TEXT,
    due_date      TEXT,
    is_important  INTEGER NOT NULL DEFAULT 0,
    is_completed  INTEGER NOT NULL DEFAULT 0,
    completed_at  TEXT,
    position      INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL,
    recurrence_id INTEGER REFERENCES recurrences(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS task_lists (
    task_id  INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    list_id  INTEGER NOT NULL REFERENCES lists(id) ON DELETE CASCADE,
    added_at TEXT NOT NULL,
    PRIMARY KEY (task_id, list_id)
);

CREATE TABLE IF NOT EXISTS task_completions (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id      INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    completed_on TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_task_lists_list ON task_lists(list_id);
CREATE INDEX IF NOT EXISTS idx_task_lists_task ON task_lists(task_id);
CREATE INDEX IF NOT EXISTS idx_tasks_due ON tasks(due_date);
"""


def _migrate(conn: sqlite3.Connection) -> None:
    """Create tables and bump ``user_version``. Extend with `if version < N` blocks."""
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version < 1:
        conn.executescript(SCHEMA)
    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    conn.commit()
