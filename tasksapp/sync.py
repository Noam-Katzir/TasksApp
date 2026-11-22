"""Three-way sync of task aggregates. IDs, link timestamps and completion history survive."""
from __future__ import annotations

import json
import sqlite3
import asyncio
import ssl
import certifi
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler, HTTPSHandler
from urllib.error import HTTPError

from . import commands, graph
from .repository import Repository

GROUPS = ("tasks", "lists", "imports", "requests")
TABLES = ("lists", "recurrences", "tasks", "task_lists", "task_links",
          "task_completions", "imports", "import_tasks", "command_requests")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class SyncConflict(ValueError):
    def __init__(self, conflicts):
        self.conflicts = conflicts
        super().__init__("Conflicting objects: " + ", ".join(conflicts))


def prepare(repo: Repository) -> None:
    repo.conn.execute("CREATE TABLE IF NOT EXISTS command_requests "
                      "(request_id TEXT PRIMARY KEY,digest TEXT NOT NULL,result TEXT NOT NULL)")
    repo.conn.commit()


def snapshot(repo: Repository) -> dict:
    def rows(table: str, where: str = "", values: tuple = ()):
        return [dict(row) for row in repo.conn.execute(f"SELECT * FROM {table} {where}", values)]

    result = {group: {} for group in GROUPS}
    for task in rows("tasks"):
        task_id = task["id"]
        result["tasks"][str(task_id)] = {
            "tasks": [task],
            "recurrences": rows("recurrences", "WHERE id=?", (task["recurrence_id"],)),
            "task_lists": rows("task_lists", "WHERE task_id=? ORDER BY list_id", (task_id,)),
            "task_links": rows("task_links", "WHERE from_task_id=? ORDER BY kind,to_task_id", (task_id,)),
            "task_completions": rows("task_completions", "WHERE task_id=? ORDER BY id", (task_id,)),
        }
    result["lists"] = {str(item["id"]): {"lists": [item]} for item in rows("lists")}
    for item in rows("imports"):
        result["imports"][str(item["id"])] = {
            "imports": [item],
            "import_tasks": rows("import_tasks", "WHERE import_id=? ORDER BY local_id", (item["id"],)),
        }
    result["requests"] = {item["request_id"]: {"command_requests": [item]}
                          for item in rows("command_requests")}
    return result


def merge(base: dict, local: dict, remote: dict) -> dict:
    result = {group: {} for group in GROUPS}
    conflicts = []
    for group in GROUPS:
        b, left, right = base.get(group, {}), local.get(group, {}), remote.get(group, {})
        for key in b.keys() | left.keys() | right.keys():
            old, ours, theirs = b.get(key), left.get(key), right.get(key)
            if ours != old and theirs != old and ours != theirs:
                conflicts.append(f"{group}/{key}")
                continue
            value = theirs if ours == old else ours
            if value is not None:
                result[group][key] = value
    if conflicts:
        raise SyncConflict(conflicts)
    return result


def restore(repo: Repository, state: dict) -> None:
    """Restore within caller's transaction; validate all constraints before committing."""
    if set(state) != set(GROUPS) or any(not isinstance(state[g], dict) for g in GROUPS):
        raise ValueError("Invalid sync state.")
    columns = {table: [row["name"] for row in repo.conn.execute(f"PRAGMA table_info({table})")]
               for table in TABLES}
    all_rows = {table: [] for table in TABLES}
    for group in GROUPS:
        for aggregate in state[group].values():
            if not isinstance(aggregate, dict) or set(aggregate) - set(TABLES):
                raise ValueError("Invalid sync aggregate.")
            for table, rows in aggregate.items():
                if not isinstance(rows, list):
                    raise ValueError("Invalid sync rows.")
                for row in rows:
                    if not isinstance(row, dict) or set(row) != set(columns[table]):
                        raise ValueError(f"Invalid {table} row.")
                    all_rows[table].append(row)
    repo.conn.execute("PRAGMA defer_foreign_keys=ON")
    for table in reversed(TABLES):
        repo.conn.execute(f"DELETE FROM {table}")
    for table in TABLES:
        fields = columns[table]
        sql = f"INSERT INTO {table} ({','.join(fields)}) VALUES ({','.join('?' for _ in fields)})"
        repo.conn.executemany(sql, [tuple(row[field] for field in fields) for row in all_rows[table]])
    if repo.conn.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("Sync would leave references to deleted tasks or lists.")
    errors = graph.validate(repo._edges())
    if errors:
        raise ValueError(str(errors[0]))
    for row in repo.conn.execute("SELECT id FROM tasks"):
        task = repo.get_task(row[0])
        if not task.title.strip():
            raise ValueError("Task title is empty.")
        if task.recurrence and (task.recurrence.freq not in ("daily", "weekly", "monthly", "yearly")
                                or not 1 <= task.recurrence.interval <= 10000):
            raise ValueError("Invalid recurrence.")


def exchange(repo: Repository, base: dict, incoming: dict) -> dict:
    with repo.transaction():
        current = snapshot(repo)
        first_upload = (not current["tasks"] and not current["imports"] and not current["requests"]
                        and not repo.get_user_lists() and not any(base.values()))
        merged = incoming if first_upload else merge(base, incoming, current)
        restore(repo, merged)
        return snapshot(repo)


class Client:
    def __init__(self, repo: Repository, directory: Path):
        self.repo = repo
        self.path = directory / "sync-settings.json"
        self.status = "Cloud sync is not configured."
        self.busy = False
        prepare(repo)
        repo.conn.execute("CREATE TABLE IF NOT EXISTS sync_local "
                          "(id INTEGER PRIMARY KEY CHECK(id=1),base TEXT NOT NULL,conflict TEXT)")
        repo.conn.commit()
        # Enable independent allocation before the first upload, including offline work.
        repo.random_ids = True

    def configure(self, url: str, token: str) -> None:
        parts = urlsplit(url)
        if parts.scheme != "https" or not parts.netloc or parts.username or parts.query or parts.fragment:
            raise ValueError("Enter an HTTPS server URL without credentials, query or fragment.")
        if len(token) < 24:
            raise ValueError("The phone key must contain at least 24 characters.")
        current = self.settings()
        if current and current["url"] != url.rstrip("/"):
            raise ValueError("This phone is already linked to another server.")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"url": url.rstrip("/"), "token": token}), encoding="utf-8")
        self.path.chmod(0o600)
        self.status = "Configured. Sync will run automatically."

    def settings(self) -> dict:
        if not self.path.exists():
            return {}
        return json.loads(self.path.read_text(encoding="utf-8"))

    async def once(self) -> None:
        settings = self.settings()
        if not settings or self.busy:
            return
        self.busy = True
        try:
            record = self.repo.conn.execute("SELECT base,conflict FROM sync_local WHERE id=1").fetchone()
            if record and record["conflict"]:
                self.status = "Sync conflict. Review local and cloud changes in Sync settings."
                return
            base = json.loads(record["base"]) if record else {group: {} for group in GROUPS}
            local = snapshot(self.repo)
            request = Request(settings["url"] + "/sync", method="POST",
                              headers={"Authorization": "Bearer " + settings["token"],
                                       "Content-Type": "application/json"},
                              data=json.dumps({"base": base, "state": local}).encode())
            try:
                cloud = await asyncio.to_thread(self._send, request)
            except HTTPError as error:
                if error.code == 409:
                    response = json.loads(error.read())
                    cloud = response["state"]
                    with self.repo.transaction():
                        self.repo.conn.execute("INSERT OR REPLACE INTO sync_local VALUES (1,?,?)",
                            (json.dumps(base), json.dumps({"local": snapshot(self.repo), "cloud": cloud,
                                                         "force_review": response.get("force_review", False)})))
                    self.status = "Sync conflict. Review local and cloud changes in Sync settings."
                else:
                    self.status = f"Sync server returned {error.code}. Local changes are saved."
                return
            except OSError as error:
                self.status = f"Offline or sync unavailable ({type(error).__name__}). Local changes are saved."
                return
            with self.repo.transaction():
                now = snapshot(self.repo)
                try:
                    state = merge(local, now, cloud)
                except SyncConflict:
                    self.repo.conn.execute(
                        "INSERT OR REPLACE INTO sync_local VALUES (1,?,?)",
                        (json.dumps(base), json.dumps({"local": now, "cloud": cloud})))
                    self.status = "Sync conflict. Review local and cloud changes in Sync settings."
                    return
                restore(self.repo, state)
                self.repo.conn.execute("INSERT OR REPLACE INTO sync_local VALUES (1,?,NULL)",
                                       (json.dumps(cloud),))
            self.status = "Synced."
        except (ValueError, sqlite3.Error):
            self.status = "Sync data could not be applied. Local changes are saved."
        finally:
            self.busy = False

    @staticmethod
    def _send(request: Request) -> dict:
        tls = HTTPSHandler(context=ssl.create_default_context(cafile=certifi.where()))
        with build_opener(NoRedirect(), tls).open(request, timeout=15) as response:
            return json.load(response)

    def conflict(self) -> dict | None:
        row = self.repo.conn.execute("SELECT conflict FROM sync_local WHERE id=1").fetchone()
        if not row or not row["conflict"]:
            return None
        conflict = json.loads(row["conflict"])
        conflict["local"] = snapshot(self.repo)
        return conflict

    def resolve(self, choices: dict[str, str]) -> None:
        conflict = self.conflict()
        if not conflict:
            raise ValueError("No conflict is waiting.")
        # Explicit choices per aggregate; refresh server state on the next exchange.
        row = self.repo.conn.execute("SELECT base FROM sync_local WHERE id=1").fetchone()
        base = json.loads(row["base"])
        local = snapshot(self.repo)
        cloud = conflict["cloud"]
        merged = {group: {} for group in GROUPS}
        for group in GROUPS:
            for key in base[group].keys() | local[group].keys() | cloud[group].keys():
                old, ours, theirs = base[group].get(key), local[group].get(key), cloud[group].get(key)
                if ours != theirs and (conflict.get("force_review") or (ours != old and theirs != old)):
                    choice = choices.get(f"{group}/{key}")
                    if choice not in ("local", "cloud"):
                        raise ValueError(f"Choose local or cloud for {group}/{key}.")
                    value = ours if choice == "local" else theirs
                else:
                    value = theirs if ours == old else ours
                if value is not None:
                    merged[group][key] = value
        with self.repo.transaction():
            restore(self.repo, merged)
            self.repo.conn.execute("UPDATE sync_local SET base=?,conflict=NULL WHERE id=1",
                                   (json.dumps(cloud),))
        self.status = "Conflict reviewed. Ready to sync."
