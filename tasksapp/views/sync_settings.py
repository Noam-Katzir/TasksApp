"""Small settings and conflict review panel."""
import json

import flet as ft

from ..sync import GROUPS


def show(shell) -> None:
    client = getattr(shell, "sync_client", None)
    if client is None:
        shell.toast("Sync settings are available in the packaged app.")
        return
    saved = client.settings()
    url = ft.TextField(label="HTTPS server URL", value=saved.get("url", ""))
    key = ft.TextField(label="Phone sync key", password=True, can_reveal_password=True)
    status = ft.Text(client.status, selectable=True)
    content = [status, url, key, ft.Text(
        "The assistant API key is managed separately in Render secrets. "
        "Rotating it does not change the phone key.", size=12)]
    reviews = list((client.path.parent / "widget-requests").glob("*.review"))
    if reviews:
        content.append(ft.Text(
            f"{len(reviews)} widget completion request(s) need review. "
            "Open the affected task and check its current state.", color=ft.Colors.ERROR))

    async def save(e=None):
        try:
            client.configure(url.value.strip(), key.value or saved.get("token", ""))
            await client.once()
            status.value = client.status
            shell.refresh()
        except ValueError as error:
            status.value = str(error)
        shell.page.update()

    actions = [ft.TextButton("Save and sync", on_click=save)]
    conflict = client.conflict()
    if conflict:
        content.append(ft.Text("Review the saved phone and cloud versions before choosing."))
        choices = {}
        base_row = shell.repo.conn.execute("SELECT base FROM sync_local WHERE id=1").fetchone()
        base = json.loads(base_row["base"])
        for group in GROUPS:
            local, cloud = conflict["local"][group], conflict["cloud"][group]
            for item_id in local.keys() | cloud.keys():
                ours, theirs = local.get(item_id), cloud.get(item_id)
                old = base[group].get(item_id)
                if ours == theirs or (not conflict.get("force_review") and (ours == old or theirs == old)):
                    continue
                label = f"{group}/{item_id}"
                chooser = ft.Dropdown(label=label, options=[
                    ft.DropdownOption(key="local", text="Use phone version"),
                    ft.DropdownOption(key="cloud", text="Use cloud version")])
                choices[label] = chooser
                content += [ft.Text("Phone\n" + json.dumps(ours, indent=2, ensure_ascii=False),
                                    size=11, selectable=True),
                            ft.Text("Cloud\n" + json.dumps(theirs, indent=2, ensure_ascii=False),
                                    size=11, selectable=True), chooser]

        def resolve(e=None):
            try:
                client.resolve({name: field.value for name, field in choices.items()})
                shell.page.pop_dialog()
                shell.refresh()
                show(shell)
            except ValueError as error:
                status.value = str(error)
                shell.page.update()

        actions.append(ft.TextButton("Apply reviewed choices", on_click=resolve))
    actions.append(ft.TextButton("Close", on_click=lambda e: shell.page.pop_dialog()))
    shell.page.show_dialog(ft.AlertDialog(
        title=ft.Text("Cloud sync"),
        content=ft.Container(width=500, height=440, content=ft.Column(
            content, scroll=ft.ScrollMode.AUTO)), actions=actions))
