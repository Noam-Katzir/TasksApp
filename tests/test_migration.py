"""Schema migration: an existing v1 database upgrades in place without losing data."""
from __future__ import annotations

import sqlite3

from tasksapp import db


def _tables(conn) -> set[str]:
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def test_v1_database_upgrades_and_keeps_data(tmp_path):
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.executescript(db.SCHEMA_V1)
    old.execute("PRAGMA user_version = 1")
    old.execute("INSERT INTO lists (name, kind, created_at) VALUES ('Work', 'list', '2026-01-01')")
    old.execute("INSERT INTO tasks (title, created_at) VALUES ('Old task', '2026-01-01')")
    old.execute("INSERT INTO task_lists VALUES (1, 1, '2026-01-01')")
    old.execute("INSERT INTO task_completions (task_id, completed_on) VALUES (1, '2026-03-04')")
    old.commit()
    old.close()

    conn = db.connect(path)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION == 2
    assert {"task_links", "imports", "import_tasks"} <= _tables(conn)
    assert conn.execute("SELECT title FROM tasks").fetchone()["title"] == "Old task"
    assert conn.execute("SELECT COUNT(*) FROM task_lists").fetchone()[0] == 1
    row = conn.execute("SELECT completed_at FROM task_completions").fetchone()
    assert row["completed_at"] == "2026-03-04T00:00:00"      # backfilled
    conn.close()

    again = db.connect(path)                                    # idempotent on reopen
    assert again.execute("PRAGMA user_version").fetchone()[0] == 2
    again.close()


def test_fresh_database_is_created_at_latest_version(tmp_path):
    conn = db.connect(tmp_path / "new.db")
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 2
    assert "task_links" in _tables(conn)
    conn.close()


def test_packaged_app_stores_db_in_flet_app_data(tmp_path, monkeypatch):
    monkeypatch.delenv("TASKSAPP_DB", raising=False)
    monkeypatch.setenv("FLET_APP_STORAGE_DATA", str(tmp_path / "appdata"))
    assert db.default_db_path() == tmp_path / "appdata" / "tasks.db"
    assert (tmp_path / "appdata").is_dir()
