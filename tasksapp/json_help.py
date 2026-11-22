"""Copyable protocol reference served inside the app."""
import json
import uuid


def reference() -> str:
    example = {
        "version": 2, "request_id": str(uuid.uuid4()), "operations": [
            {"action": "create_list", "ref": "@project",
             "fields": {"name": "Home office", "kind": "project",
                        "color": "#6366F1", "icon": "FOLDER_ROUNDED", "due_date": None}},
            {"action": "create_task", "ref": "@plan",
             "fields": {"title": "Set up the room", "description": "A shared project",
                        "due_date": None, "important": True, "list_ids": ["@project"],
                        "parents": [], "depends_on": [], "repeat": None}},
            {"action": "create_task", "ref": "@measure",
             "fields": {"title": "Measure the desk", "parents": ["@plan"],
                        "repeat": {"frequency": "monthly", "interval": 2}}},
        ]}
    return """TasksApp JSON

Version 1 remains supported for importing new plans. Fields:
version=1, project (optional name), tasks[] with id, title, description,
status (todo/done), due_date (YYYY-MM-DD or null), parents[], depends_on[].
Version 1 reuses file-local IDs. Edited files create new tasks.

Version 2 applies operations atomically. request_id must be new for new work.
Retry identical work with the same request_id to avoid duplicated effects.
Create temporary IDs with ref="@name"; refer to them only in later operations.
Existing IDs are positive integers.

Actions:
create_task — fields: title (required), description, due_date, important,
list_ids[], parents[], depends_on[], repeat.
update_task — id, expected_version, fields (same optional fields as create_task).
complete_task — id, expected_version, include_subtasks (true/false),
confirm_blocked (true explicitly allows completion while blocked).
reopen_task — id, expected_version.
delete_task — id, expected_version, with_subtasks (true/false).
create_list — ref (optional), fields: name, kind (list/project), color, icon, due_date.
update_list — id, expected_version, fields: name, color, icon, due_date.
delete_list — id, expected_version. Uses the app's graph-aware deletion rules.

Read current IDs and version values from the API or Copy current data.
Every existing object update requires its current expected_version. A stale
version rejects the whole file. Unknown fields and graph cycles are rejected.
parents means part of; depends_on means prerequisites. A child may have several
parents with one shared completion state.
repeat is null or {"frequency":"daily|weekly|monthly|yearly","interval":1}.
Dates and repeat can be cleared with null. Empty arrays remove relationships.
Completion uses complete_task, reopening uses reopen_task.

Runnable example:
""" + json.dumps(example, indent=2, ensure_ascii=False)
