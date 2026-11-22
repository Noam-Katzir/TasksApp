# TasksApp JSON import format

The original version-1 plan format below remains supported. Version 2 adds atomic
create, update, complete, reopen and delete operations for tasks and lists. In the
app, use **JSON guide** to copy a complete reference and runnable example, or
**Copy current data** for current IDs and versions. The same operation files work
through Import JSON and the [assistant API](cloud-api.md).

A UTF-8 JSON file describes tasks and how they relate. Share this page and any of
these ready-to-import examples with an assistant that will prepare tasks for you.

- [Simple list](../examples/simple-list.json)
- [Project with subtasks](../examples/project-with-subtasks.json)
- [Project with a shared subtask and prerequisites](../examples/room-renovation.json)

```json
{
  "version": 1,
  "project": "Room renovation",
  "tasks": [
    {"id": "phase1", "title": "Build phase one"},
    {"id": "design", "title": "Design the room", "parents": ["phase1"]},
    {
      "id": "inspect",
      "title": "Inspect the room",
      "description": "Check walls and wiring.",
      "status": "todo",
      "due_date": "2026-12-05",
      "parents": ["phase1"],
      "depends_on": ["design"]
    }
  ]
}
```

## Fields

| Field | Required | Meaning |
|---|---|---|
| `version` | no | Format version. Must be `1` if present. |
| `project` | no | Non-empty name of the list or project for top-level tasks. Matches an existing user list or project case-insensitively, or creates a project. Missing or `null` uses a name derived from the file name. |
| `tasks` | **yes** | Non-empty list of task objects. |
| `tasks[].id` | **yes** | Non-empty string or integer, unique within the file. IDs are compared as strings after trimming whitespace, so `1` and `"1"` are the same ID. |
| `tasks[].title` | **yes** | Non-empty text. |
| `tasks[].description` | no | Text stored as the task's notes. Missing or `null` means no notes. |
| `tasks[].status` | no | `"todo"` (default) or `"done"`. |
| `tasks[].due_date` | no | `"YYYY-MM-DD"` or `null`. |
| `tasks[].parents` | no | Ids of tasks this one is **part of** (a subtask may have several parents). |
| `tasks[].depends_on` | no | Ids of tasks that must finish **before** this one can start. |

Omit a relationship field or use `[]` or `null` when it has no links. List each
referenced ID once per field.

Unknown fields are rejected (this catches typos like `dependsOn`).

## Relationships

- **Part of** (`parents`): the task contributes to a bigger task. One task can be listed under
  several parents — it is still one task, so ticking it once ticks it everywhere.
- **Depends on** (`depends_on`): the task waits for others to finish. Waiting is inherited:
  the subtasks of a waiting task wait too.

Rules (checked for the whole file before anything is saved):

- Every id in `parents` / `depends_on` must be declared in the same file.
- A task can't list itself.
- No circles: not within `parents`, not within `depends_on`, and not through a mix of the two
  that would make a task wait on itself (e.g. a subtask that depends on its own parent, or a
  task inside a phase that also has to finish before that phase can start).

## How importing behaves

- **All or nothing.** The file is validated first, then saved in a single database transaction.
  If anything is wrong, nothing is saved and every problem is listed with its task id and field.
- **Top-level tasks** (no `parents`) go into the project; subtasks appear under their parents.
- **Same file again:** if the content is identical (formatting and key order don't matter), the
  import is skipped with "Already imported on …".
- **Edited file:** treated as a new import. Ids are local to a file, so TasksApp can't safely tell
  which existing task an edited entry means — it creates new tasks and warns that the earlier
  import of that file name wasn't updated. (A mapping from file ids to created tasks is stored, so
  an "update from file" mode can be added later.)

## Command line

```bash
python -m tasksapp.importer examples/room-renovation.json
```

Use `--db PATH` to import into a different database.

On a phone, tap **Import JSON** in the Lists header or the task-list toolbar.
Select the downloaded `.json` file in Android's system file picker. The app shows
the number of tasks added, whether the file was already imported, or what to fix.
On desktop, use the **Import JSON** icon in the sidebar header.
