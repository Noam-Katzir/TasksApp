# Cloud sync and assistant API

## Deploy to Render

The repository includes a Render Blueprint in `render.yaml`. Create a Blueprint
from the branch containing these changes. It provisions one paid web service
with a 1 GB persistent disk for this single-user SQLite database.

Set two independent secret environment variables in Render:

- `TASKSAPP_API_KEYS` for Instinct. Use a cryptographically random token of at
  least 32 bytes. Multiple comma-separated tokens allow rotation.
- `TASKSAPP_PHONE_KEYS` for the phone. Generate a different token.

Keep keys in Render secrets and the phone's private configuration. Share the
assistant key through your secure channel. The API exposes only task data,
list data and task operations. The assistant key cannot call the phone sync endpoint.
The API accepts HTTPS requests. Render supplies HTTPS at its reverse proxy;
Uvicorn is launched with proxy-header support.

The Blueprint sets `TZ=Asia/Jerusalem` to match the existing phone's local
completion timestamp convention. Keep the phone and server timezone aligned
for recurring prerequisite comparisons.

First configure the phone and sync its existing data before using the assistant
to create cloud tasks. In **Cloud sync**, enter the Render HTTPS URL and the phone
key. The first upload keeps existing task IDs, memberships, graph edges, completion
history, repeat settings and import history. Keep your existing phone data backup
until this upload has been verified.

On the phone, edits remain in SQLite offline. The app retries sync every 30 seconds
while running. Android may suspend the process in the background; open the app to
resume queued work. Each task and its outgoing relationships form a sync aggregate.
Concurrent edits to the same aggregate produce a visible conflict in Cloud sync
settings. Review both versions and choose per object. Graph and reference checks
also apply to the merged state.

New synced records use independent random IDs that fit in JSON's safe integer range.
Existing IDs remain intact. Repeated sync requests merge the same state, and repeated
command requests use a stored request ID to prevent repeated completion or creation.

## Key rotation

Add a new assistant token to `TASKSAPP_API_KEYS`, switch Instinct to it, then remove
the old token. The phone key remains independent. To rotate a phone token, temporarily
allow both in `TASKSAPP_PHONE_KEYS`, update Cloud sync settings, then revoke the old one.
Review and back up the Render disk and database as part of normal hosting upkeep.

## Read operations

Set `TASKSAPP_URL` to the Render HTTPS URL and `TASKSAPP_KEY` through your secret
manager or local environment. Never put the real token in a tracked script.

```sh
curl -H "Authorization: Bearer $TASKSAPP_KEY" "$TASKSAPP_URL/tasks"
curl -H "Authorization: Bearer $TASKSAPP_KEY" "$TASKSAPP_URL/tasks/123"
curl -H "Authorization: Bearer $TASKSAPP_KEY" "$TASKSAPP_URL/tasks/actionable"
curl -H "Authorization: Bearer $TASKSAPP_KEY" "$TASKSAPP_URL/lists"
```

Each task response includes `version`, relationships, repeat, status and blockers.
Use the latest version in `expected_version`. List responses also include a version.
No registration, user accounts or passwords are part of this API.

## Write operations

All writes use `POST /commands`. Send a version-2 command file:

```sh
curl -X POST -H "Authorization: Bearer $TASKSAPP_KEY" \
  -H "Content-Type: application/json" --data-binary @commands.json \
  "$TASKSAPP_URL/commands"
```

Create a project and a task with a prerequisite and shared parent relationships
using existing IDs where appropriate. File-local refs point to preceding creations:

```json
{
  "version": 2,
  "request_id": "replace-with-a-new-unique-request-id",
  "operations": [
    {"action": "create_list", "ref": "@work", "fields": {"name": "Work", "kind": "project"}},
    {"action": "create_task", "ref": "@plan", "fields": {"title": "Plan", "list_ids": ["@work"]}},
    {"action": "create_task", "fields": {
      "title": "Review the plan", "description": "Check dimensions",
      "parents": ["@plan"], "depends_on": [], "due_date": "2026-12-20",
      "important": true, "repeat": {"frequency": "weekly", "interval": 2}
    }}
  ]
}
```

For each other action, put the following operation into the same envelope with
a new `request_id`, then use the same curl command above:

```json
{"action":"update_task","id":123,"expected_version":"COPY_CURRENT_VERSION","fields":{"title":"Revised","description":"Updated notes","due_date":null,"important":false,"parents":[456,789],"depends_on":[321],"list_ids":[12],"repeat":{"frequency":"monthly","interval":1}}}
```

```json
{"action":"complete_task","id":123,"expected_version":"COPY_CURRENT_VERSION","include_subtasks":false,"confirm_blocked":false}
```

```json
{"action":"reopen_task","id":123,"expected_version":"COPY_CURRENT_VERSION"}
```

```json
{"action":"delete_task","id":123,"expected_version":"COPY_CURRENT_VERSION","with_subtasks":false}
```

```json
{"action":"update_list","id":12,"expected_version":"COPY_CURRENT_VERSION","fields":{"name":"Renamed","color":"#6574D9","icon":"FOLDER_ROUNDED","due_date":null}}
```

```json
{"action":"delete_list","id":12,"expected_version":"COPY_CURRENT_VERSION"}
```

One-off completion closes the task. Recurring completion logs the occurrence and
advances its due date. Blocked completion requires explicit `confirm_blocked=true`.
For a parent with open subtasks, explicitly choose `include_subtasks=true` or `false`.
Deletes follow the existing repository's graph-aware rules.

HTTP 409 means an edit was based on a stale version. The attempted command is stored
on the server and the response contains a conflict ID. Read the current task, compare
your intended edit, and submit a reviewed operation with a new request ID and current
version. The whole command file rolls back on any validation or conflict failure.
Use the same request ID only when retrying identical work.

## Local verification

`python -m pytest -q` uses temporary databases. API tests additionally require
`pip install -r requirements-server.txt httpx`. To run the server for local development,
use `uvicorn tasksapp.api:app --host 127.0.0.1` behind a local HTTPS reverse proxy.
The automated API tests simulate HTTPS without opening a window.
