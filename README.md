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
- **Subtasks with several parents.** Break a task into subtasks; one subtask can belong to
  several bigger tasks and ticking it once counts everywhere. Rows show progress (`2/5`) and
  expand to show subtasks inline.
- **Dependencies.** Mark that a task *waits on* another ("Inspect the room" waits on "Design the
  room"). Waiting tasks show an amber "Waiting on …" chip, and subtasks of a waiting task wait
  too. Loops are impossible — the app only offers links that keep the plan valid.
- **Next up.** A smart list of everything you can start right now: unfinished, not waiting on
  anything, and not a parent that still has open subtasks.
- **Friendly completion.** Ticking a waiting task asks first; ticking a parent offers to finish
  its open subtasks too; finishing the last subtask offers a one-tap "Complete parent". A
  repeating parent reopens its own subtasks each round, like a reusable checklist.
- **JSON import.** Import a whole plan (tasks, subtasks, dependencies) from a file — validated
  first, saved all-or-nothing, and never imported twice. See
  [docs/import-format.md](docs/import-format.md) and
  [examples/room-renovation.json](examples/room-renovation.json).
- **Task details panel:** autosaving side panel (full screen on phones) with notes, due date,
  importance, list membership, recurrence, subtasks, dependencies and parents.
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

### Import a plan from JSON

```bash
python -m tasksapp.importer examples/room-renovation.json
```

Or use the upload button in the sidebar header. The format is documented in
[docs/import-format.md](docs/import-format.md).

### Tests

```bash
pip install -e ".[dev]"   # or: pip install pytest
python -m pytest -q
```

Every test uses its own temporary SQLite database — your real tasks are never touched.

### Android

Package with Flet's build tooling (requires the Flutter SDK):

```bash
flet build apk
```

See [Android home-screen widget](docs/android-widget.md) for setup, reconfiguration,
and a device test checklist.

## Project layout

```
main.py                 entry point (native + web run modes)
tasksapp/
  db.py                 SQLite connection, schema, migrations
  models.py             Task / TaskList / Recurrence dataclasses
  repository.py         all data access (CRUD, smart lists, task graph, completion)
  graph.py              pure task-graph rules (no self-links, no cycles)
  importer.py           JSON import (validate → single transaction) + CLI
  recurrence.py         next-occurrence date math
  seed.py               built-in smart lists
  theme.py              colors, spacing, icon helpers
  views/                Flet UI: app shell, task rows, detail panel, task picker
tests/                  pytest suite (temp database per test)
docs/                   import format
examples/               sample import file
```

The UI never touches SQL — everything goes through `repository.py`, which is the seam a future
sync backend would slot into.
