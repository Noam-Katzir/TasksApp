"""First-run seeding of the built-in smart lists.

Smart lists are computed views (Today, Next up, Important, Planned, All) rather than
plain containers, but we still store a row per list so the sidebar and the `task_lists`
join (Today supports explicit membership) have something stable to reference.
Runs on every launch: missing smart lists are added, and their order is kept fixed.
"""
from __future__ import annotations

from .repository import Repository

# (slug, name, icon, color)  — icon/color are Flet identifiers, resolved in the theme.
SMART_LISTS = [
    ("today", "Today", "WB_SUNNY_ROUNDED", "#F59E0B"),
    ("next", "Next up", "BOLT_ROUNDED", "#10B981"),
    ("important", "Important", "STAR_ROUNDED", "#EF4444"),
    ("planned", "Planned", "EVENT_ROUNDED", "#8B5CF6"),
    ("all", "All Tasks", "ALL_INBOX_ROUNDED", "#6366F1"),
]


def ensure_seeded(repo: Repository) -> None:
    for pos, (slug, name, icon, color) in enumerate(SMART_LISTS):
        existing = repo.get_list_by_slug(slug)
        if existing is None:
            existing = repo.create_list(name, kind="smart", color=color, icon=icon, slug=slug)
        # keep smart lists in a fixed order at the top
        repo.conn.execute("UPDATE lists SET position = ? WHERE id = ?", (pos, existing.id))
    repo.conn.commit()
