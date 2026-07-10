"""Date math for recurring tasks.

Kept tiny and pure (no DB, no UI) so it is trivial to unit-test. Supports "every day"
and "every N days/weeks/months/years", which covers the requested use cases and leaves
room to grow toward full RRULE later.
"""
from __future__ import annotations

from datetime import date, timedelta

from dateutil.relativedelta import relativedelta

from .models import Recurrence

FREqS = ("daily", "weekly", "monthly", "yearly")


def next_occurrence(from_date: date, recurrence: Recurrence) -> date:
    """Return the next due date strictly after ``from_date`` for the given recurrence.

    ``interval`` is the step size (e.g. freq='weekly', interval=2 -> every 2 weeks).
    """
    n = max(1, recurrence.interval)
    if recurrence.freq == "daily":
        return from_date + timedelta(days=n)
    if recurrence.freq == "weekly":
        return from_date + timedelta(weeks=n)
    if recurrence.freq == "monthly":
        return from_date + relativedelta(months=n)
    if recurrence.freq == "yearly":
        return from_date + relativedelta(years=n)
    raise ValueError(f"Unknown recurrence freq: {recurrence.freq!r}")
