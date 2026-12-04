import subprocess
import time
from typing import List
from ulauncher.api.client.Extension import Extension
from ulauncher.api.client.EventListener import EventListener
from ulauncher.api.shared.event import KeywordQueryEvent, ItemEnterEvent
from ulauncher.api.shared.item.ExtensionResultItem import ExtensionResultItem
from ulauncher.api.shared.action.RenderResultListAction import RenderResultListAction
from ulauncher.api.shared.action.CopyToClipboardAction import CopyToClipboardAction
from ulauncher.api.shared.action.DoNothingAction import DoNothingAction
from ulauncher.api.shared.action.ExtensionCustomAction import ExtensionCustomAction
from fuzzyfinder import fuzzyfinder
from tailscale_cli import (
    TailscaleAccount,
    TailscaleNode,
    account_label,
    cli_error_message,
    parse_accounts,
    parse_status,
    selected_account,
    switch_targets,
)


class TailscaleExtension(Extension):
    def __init__(self):
        super().__init__()
        self.subscribe(KeywordQueryEvent, KeywordQueryEventListener(self))
        self.subscribe(ItemEnterEvent, ItemEnterEventListener(self))
        self._cache_nodes: List[TailscaleNode] = []
        self._cache_accounts: List[TailscaleAccount] = []
        self._cache_timestamp: float = 0
        self._cache_duration: int = 10
        self.online = False
        self.check_online()

    def _status_json(self) -> str:
        try:
            result = subprocess.run(
                ["tailscale", "status", "--json"],
                capture_output=True,
                text=True,
                check=True,
                timeout=15,
            )
        except (subprocess.SubprocessError, OSError):
            return ""
        return result.stdout

    def _list_nodes(self) -> List[TailscaleNode]:
        # Demo data: replace the body with fixed nodes when taking screenshots
        nodes, self.online = parse_status(self._status_json())
        return nodes

    def list_nodes(self) -> List[TailscaleNode]:
        current_time = time.time()

        # Check if cache is still valid (within 10 seconds)
        if current_time - self._cache_timestamp < self._cache_duration:
            return self._cache_nodes

        # Cache is expired, refresh it
        self._cache_nodes = self._list_nodes()
        self._cache_accounts = self._list_accounts()
        # Don't cache a half-started backend (e.g. right after switch/up): retry next time
        self._cache_timestamp = current_time if self.online else 0

        return self._cache_nodes

    def _list_accounts(self) -> List[TailscaleAccount]:
        try:
            result = subprocess.run(
                ["tailscale", "switch", "--list", "--json"],
                capture_output=True,
                text=True,
                check=True,
                timeout=15,
            )
        except (subprocess.SubprocessError, OSError):
            return []
        return parse_accounts(result.stdout)

    def list_accounts(self) -> List[TailscaleAccount]:
        self.list_nodes()  # refreshes both caches together
        return self._cache_accounts

    def invalidate_cache(self) -> None:
        self._cache_timestamp = 0

    def run_cli(self, args: List[str]) -> str | None:
        """Run a tailscale command; return None on success, else an error message."""
        command = " ".join(args)
        try:
            result = subprocess.run(args, capture_output=True, text=True, timeout=15)
        except subprocess.TimeoutExpired:
            return f"{command} failed: timed out"
        except OSError as e:
            return cli_error_message(command, str(e))
        if result.returncode != 0:
            return cli_error_message(command, result.stderr)
        return None

    def _wait_for_online(self, expected: bool, attempts: int = 12, interval: float = 0.25) -> None:
        """Poll status until online == expected, for at most ~attempts * interval seconds."""
        for _ in range(attempts):
            self.check_online()
            if self.online == expected:
                return
            time.sleep(interval)

    def _after_cli(self, query: str | None, error: str | None, expect_online: bool):
        if error is None:
            self._wait_for_online(expect_online)
        self.invalidate_cache()
        return self.render(query, error)

    def handle_toggle_action(self, query: str | None):
        going_up = not self.online
        error = self.run_cli(["tailscale", "up" if going_up else "down"])
        return self._after_cli(query, error, expect_online=going_up)

    def handle_switch_action(self, account_id: str, query: str | None):
        error = self.run_cli(["tailscale", "switch", account_id])
        return self._after_cli(query, error, expect_online=True)

    def render_account_picker(self, query: str | None):
        accounts = self.list_accounts()
        if not switch_targets(accounts):
            return self.render(query)

        items = []
        for acc in accounts:
            if acc["selected"]:
                name = f"✓ {account_label(acc)}"
                description = f"{acc['tailnet']} · current"
                data = {"action": "back", "query": query}
            else:
                name = account_label(acc)
                description = acc["tailnet"]
                data = {"action": "switch", "id": acc["id"], "query": query}
            items.append(
                ExtensionResultItem(
                    icon="images/tailscale.png",
                    name=name,
                    description=description,
                    on_enter=ExtensionCustomAction(data, True),
                )
            )
        return RenderResultListAction(items)

    def _account_item(self, query: str | None) -> ExtensionResultItem | None:
        accounts = self.list_accounts()
        current = selected_account(accounts)
        if current is None or not switch_targets(accounts):
            return None

        return ExtensionResultItem(
            icon="images/tailscale.png",
            name=f"Account: {account_label(current)}",
            description=f"{current['tailnet']} · Enter to choose account",
            on_enter=ExtensionCustomAction({"action": "pick_account", "query": query}, True),
            keyword="account",
        )

    def _devices_item(
        self, nodes: List[TailscaleNode], query: str | None
    ) -> ExtensionResultItem | None:
        if not nodes:
            return None
        online = sum(1 for node in nodes if node["online"])
        return ExtensionResultItem(
            icon="images/tailscale.png",
            name="Devices",
            description=f"{len(nodes)} devices · {online} online · Enter to browse",
            on_enter=ExtensionCustomAction({"action": "pick_device", "query": query}, True),
            keyword="devices",
        )

    def render_device_picker(self, query: str | None):
        nodes = self.list_nodes()
        if not nodes:
            return self.render(query)
        # Every node is listed (no limit): the picker can't be filtered by typing
        return RenderResultListAction(
            [
                ExtensionResultItem(
                    icon="images/tailscale.png",
                    name=f"{node['hostname']}{'' if node['online'] else ' (offline)'}",
                    description=node["ipv4"],
                    on_enter=CopyToClipboardAction(node["ipv4"]),
                )
                for node in nodes
            ]
        )

    def check_online(self) -> None:
        _, self.online = parse_status(self._status_json())

    def render(self, query: str | None, error: str | None = None):
        if error:
            return RenderResultListAction(
                [
                    ExtensionResultItem(
                        icon="images/offline.png",
                        name="Error",
                        description=error,
                        on_enter=DoNothingAction(),
                    )
                ]
            )

        limit = int(self.preferences.get("limit", "9"))

        nodes = self.list_nodes()
        account_item = self._account_item(query)
        devices_item = self._devices_item(nodes, query)

        all = [
            ExtensionResultItem(
                icon=f"images/{'online' if self.online else 'offline'}.png",
                name="Status",
                description=f"You're {'Online' if self.online else 'Offline'}",
                on_enter=ExtensionCustomAction(
                    {"action": "toggle", "query": query}, True
                ),
                keyword="status",
            )
        ] + [item for item in (account_item, devices_item) if item]

        if not query:
            return RenderResultListAction(all[:limit])

        items: list[ExtensionResultItem] = list(
            fuzzyfinder(
                query,
                all,
                accessor=lambda item: item.get_keyword(),
            )
        )[:limit]

        return RenderResultListAction(items)


class KeywordQueryEventListener(EventListener):
    extension: TailscaleExtension

    def __init__(self, extension):
        super().__init__()
        self.extension = extension

    def on_event(self, event: KeywordQueryEvent, _):  # type: ignore
        return self.extension.render(event.get_argument())


class ItemEnterEventListener(EventListener):
    extension: TailscaleExtension

    def __init__(self, extension):
        super().__init__()
        self.extension = extension

    def on_event(self, event: ItemEnterEvent, _):  # type: ignore
        data = event.get_data()
        action = data.get("action") if data else None
        if action == "toggle":
            return self.extension.handle_toggle_action(data.get("query"))
        if action == "switch":
            return self.extension.handle_switch_action(data["id"], data.get("query"))
        if action == "pick_account":
            return self.extension.render_account_picker(data.get("query"))
        if action == "pick_device":
            return self.extension.render_device_picker(data.get("query"))
        if action == "back":
            return self.extension.render(data.get("query"))

        return DoNothingAction()


if __name__ == "__main__":
    TailscaleExtension().run()
