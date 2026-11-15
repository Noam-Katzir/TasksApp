"""Plain dataclasses mapped from SQLite rows.

Keeping these separate from the DB access keeps the views ignorant of SQL and makes a
future sync layer (which will produce the same objects from a remote source) a drop-in.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Optional


def _parse_date(value: Optional[str]) -> Optional[date]:
    return date.fromisoformat(value) if value else None


def _parse_dt(value: Optional[str]) -> Optional[datetime]:
    return datetime.fromisoformat(value) if value else None


@dataclass
class Recurrence:
    id: int
    freq: str          # 'daily' | 'weekly' | 'monthly' | 'yearly'
    interval: int
    anchor_date: Optional[date]

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "Recurrence":
        return cls(
            id=row["id"],
            freq=row["freq"],
            interval=row["interval"],
            anchor_date=_parse_date(row["anchor_date"]),
        )

    def label(self) -> str:
        unit = {"daily": "day", "weekly": "week", "monthly": "month", "yearly": "year"}[self.freq]
        if self.interval == 1:
            return {"day": "Daily", "week": "Weekly", "month": "Monthly", "year": "Yearly"}[unit]
        return f"Every {self.interval} {unit}s"


@dataclass
class TaskList:
    id: int
    slug: Optional[str]
    name: str
    kind: str          # 'smart' | 'list' | 'project'
    color: Optional[str]
    icon: Optional[str]
    due_date: Optional[date]
    position: int

    @property
    def is_smart(self) -> bool:
        return self.kind == "smart"

    @property
    def is_project(self) -> bool:
        return self.kind == "project"

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "TaskList":
        return cls(
            id=row["id"],
            slug=row["slug"],
            name=row["name"],
            kind=row["kind"],
            color=row["color"],
            icon=row["icon"],
            due_date=_parse_date(row["due_date"]),
            position=row["position"],
        )


@dataclass(frozen=True)
class TaskRef:
    """A lightweight pointer to another task (for chips like 'Waiting on: …')."""
    id: int
    title: str


@dataclass
class Task:
    id: int
    title: str
    notes: Optional[str]
    due_date: Optional[date]
    is_important: bool
    is_completed: bool
    completed_at: Optional[datetime]
    position: int
    recurrence_id: Optional[int]
    # Hydrated separately when needed:
    recurrence: Optional[Recurrence] = None
    list_ids: Optional[list[int]] = None
    # Task-graph context (hydrated by the repository):
    parents: list[TaskRef] = field(default_factory=list)     # tasks this is part of
    subtask_total: int = 0
    subtask_done: int = 0
    blocked_by: list[TaskRef] = field(default_factory=list)  # unsatisfied prerequisites,
                                                             # own or inherited from parents

    @property
    def has_subtasks(self) -> bool:
        return self.subtask_total > 0

    @property
    def is_blocked(self) -> bool:
        return bool(self.blocked_by) and not self.is_completed

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "Task":
        return cls(
            id=row["id"],
            title=row["title"],
            notes=row["notes"],
            due_date=_parse_date(row["due_date"]),
            is_important=bool(row["is_important"]),
            is_completed=bool(row["is_completed"]),
            completed_at=_parse_dt(row["completed_at"]),
            position=row["position"],
            recurrence_id=row["recurrence_id"],
        )


@dataclass
class DeleteImpact:
    """What deleting a task would touch — shown to the user before confirming."""
    task: Task
    owned_subtasks: list[Task]   # belong only to this task (no other parent, no list)
    kept_subtasks: list[Task]    # direct subtasks that survive (shared or in a list)
    dependents: list[Task]       # tasks that will stop waiting on it
