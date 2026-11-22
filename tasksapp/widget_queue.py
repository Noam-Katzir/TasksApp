"""Process durable widget completion requests with the shared command rules."""
import asyncio
import json
from urllib.request import Request
from urllib.error import HTTPError

from . import commands


async def drain(client) -> None:
    directory = client.path.parent / "widget-requests"
    if not directory.exists():
        return
    for path in sorted(directory.glob("*.json")):
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
            settings = client.settings()
            if settings:
                request = Request(settings["url"] + "/commands", method="POST",
                    headers={"Authorization": "Bearer " + settings["token"],
                             "Content-Type": "application/json"},
                    data=json.dumps(document).encode())
                await asyncio.to_thread(client._send, request)
            else:
                commands.apply(client.repo, document)
            path.unlink(missing_ok=True)
        except HTTPError as error:
            if error.code not in (409, 422):
                return
            # Preserve a readable outcome for the settings screen.
            client.status = "A widget completion needs review. Open the task and refresh."
            path.rename(path.with_suffix(".review"))
        except (ValueError, TypeError):
            client.status = "A widget completion could not be applied. Review the task."
            path.rename(path.with_suffix(".review"))
        except OSError:
            return
