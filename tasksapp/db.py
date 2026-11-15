"""SQLite connection, schema, and migrations.

The schema is deliberately normalized (a `task_lists` join table) so that a task can
belong to several lists at once, and so a cloud-sync layer can be layered on later
without reshaping the data.
"""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path

SCHEMA_VERSION = 2


def default_db_path() -> Path:
    """Resolve a per-user location for the database file.

    Desktop: ``~/.tasksapp/tasks.db``. On Android/Flet the home dir maps to the app's
    private storage, so the same call works there. Override with ``TASKSAPP_DB``
    (handy for tests, which point it at a temp file or ``:memory:``).
    """
    override = os.environ.get("TASKSAPP_DB")
    if override:
        return Path(override)
    # Packaged Flet apps (Android APK, desktop builds) provide a persistent, writable
    # app-data folder that survives app updates — prefer it over the home directory.
    app_data = os.environ.get("FLET_APP_STORAGE_DATA")
    if app_data:
        root = Path(app_data)
        root.mkdir(parents=True, exist_ok=True)
        return root / "tasks.db"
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


SCHEMA_V1 = """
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

# v2 — task graph (subtasks with several parents + dependencies) and JSON imports.
# Runs inside one transaction so a half-migrated database is impossible.
MIGRATION_V2 = """
BEGIN;

-- Task-to-task links. Each row reads "from_task <kind> to_task":
--   part_of    : child  -> parent       ("Inspect part_of Build phase one")
--   depends_on : task   -> prerequisite ("Inspect depends_on Design")
CREATE TABLE IF NOT EXISTS task_links (
    from_task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    to_task_id   INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    kind         TEXT NOT NULL CHECK (kind IN ('part_of', 'depends_on')),
    position     INTEGER NOT NULL DEFAULT 0,   -- order of subtasks under a parent
    created_at   TEXT NOT NULL,
    PRIMARY KEY (kind, from_task_id, to_task_id),
    CHECK (from_task_id <> to_task_id)
);
CREATE INDEX IF NOT EXISTS idx_task_links_to ON task_links(kind, to_task_id);

-- One row per imported file (by canonical content hash) to detect re-imports.
CREATE TABLE IF NOT EXISTS imports (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    content_hash TEXT NOT NULL UNIQUE,
    source_name  TEXT,
    task_count   INTEGER NOT NULL,
    imported_at  TEXT NOT NULL
);
-- Which task each file-local id became (enables a future "update from file").
CREATE TABLE IF NOT EXISTS import_tasks (
    import_id INTEGER NOT NULL REFERENCES imports(id) ON DELETE CASCADE,
    local_id  TEXT NOT NULL,
    task_id   INTEGER REFERENCES tasks(id) ON DELETE SET NULL,
    PRIMARY KEY (import_id, local_id)
);

-- Exact completion time (recurring prerequisites count completions made after a
-- link was created). Older rows only had a date: assume the start of that day.
ALTER TABLE task_completions ADD COLUMN completed_at TEXT;
UPDATE task_completions SET completed_at = completed_on || 'T00:00:00'
 WHERE completed_at IS NULL;

PRAGMA user_version = 2;
COMMIT;
"""

# Kept for backwards compatibility with anything importing the old name.
SCHEMA = SCHEMA_V1


def _migrate(conn: sqlite3.Connection) -> None:
    """Bring the schema up to ``SCHEMA_VERSION``, one ``if version < N`` block per step."""
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version < 1:
        conn.executescript(SCHEMA_V1)
        conn.execute("PRAGMA user_version = 1")
        conn.commit()
    if version < 2:
        try:
            conn.executescript(MIGRATION_V2)
        except sqlite3.Error:
            if conn.in_transaction:
                conn.rollback()       # leave the database exactly as it was
            raise
