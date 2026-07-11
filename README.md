# TasksApp

A clean, cross-platform task manager (Windows + Android) in the spirit of Microsoft To Do —
built in **Python** with [Flet](https://flet.dev). Local-first (SQLite), designed so cloud
sync can be added later.

## Features

- **Lists and projects** with due dates, plus built-in smart lists: **Today**, **Important**,
  **Planned**, and **All tasks**.
- **One task, many lists.** A task can belong to several lists at once — e.g. a task in a
  project can also be pulled into **Today** without duplicating it. Smart-list rows show which
  project/list each task comes from.
- **Recurring tasks.** Repeat daily, weekly, monthly, or yearly — or every *N* of those. A
  recurring task advances to its next date when completed instead of just closing.
- **Task details:** notes, due date, importance star, list membership, and recurrence.
- **Responsive:** a two-pane desktop layout that collapses to a single-pane phone layout
  (lists ⇄ tasks with an app-bar back button) below 760px wide.
- **Light and dark themes**, toggle in the header.

## Run it

Requires Python 3.11+.

```bash
pip install -r requirements.txt
python main.py
```

The first native run downloads Flet's desktop client (one-time). Your data lives in
`~/.tasksapp/tasks.db`.

### Useful environment variables

| Variable | Purpose |
|----------|---------|
| `TASKSAPP_DB` | Path to the SQLite file (e.g. a scratch DB for testing). |
| `TASKSAPP_THEME` | `light`, `dark`, or `system` (default). |
| `TASKSAPP_WEB=1` | Run in a browser instead of a native window (dev). `TASKSAPP_PORT` sets the port. |

### Android

Package with Flet's build tooling (requires the Flutter SDK):

```bash
flet build apk
```

## Project layout

```
main.py                 entry point (native + web run modes)
tasksapp/
  db.py                 SQLite connection, schema, migrations
  models.py             Task / TaskList / Recurrence dataclasses
  repository.py         all data access (CRUD, smart-list queries, recurrence)
  recurrence.py         next-occurrence date math
  seed.py               first-run smart lists
  theme.py              colors, spacing, icon helpers
  views/                Flet UI: app shell, sidebar, task rows, task detail
```

The UI never touches SQL — everything goes through `repository.py`, which is the seam a future
sync backend would slot into.
