"""Shared fixtures: every test gets its own throwaway SQLite database."""
from __future__ import annotations

import pytest

from tasksapp import db
from tasksapp.repository import Repository
from tasksapp.seed import ensure_seeded


@pytest.fixture
def repo(tmp_path):
    conn = db.connect(tmp_path / "test.db")
    r = Repository(conn)
    ensure_seeded(r)
    yield r
    conn.close()


@pytest.fixture
def make(repo):
    """make("Title", due_date=..., list_id=...) -> Task"""
    def _make(title, list_id=None, **kw):
        return repo.create_task(title, list_id, **kw)
    return _make


def count(repo, table: str) -> int:
    return repo.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
