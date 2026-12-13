import subprocess
from html import escape
import time
from datetime import datetime, timezone
from typing import List
from ulauncher.api.client.Extension import Extension
from ulauncher.api.client.EventListener import EventListener
from ulauncher.api.shared.event import KeywordQueryEvent, ItemEnterEvent
from ulauncher.api.shared.item.ExtensionResultItem import ExtensionResultItem
from ulauncher.api.shared.action.RenderResultListAction import RenderResultListAction
from ulauncher.api.shared.action.CopyToClipboardAction import CopyToClipboardAction
from ulauncher.api.shared.action.DoNothingAction import DoNothingAction
from ulauncher.api.shared.action.ExtensionCustomAction import ExtensionCustomAction
from ulauncher.api.shared.action.OpenUrlAction import OpenUrlAction
from fuzzyfinder import fuzzyfinder
from tailscale_cli import (
    TailscaleAccount,
    TailscaleNode,
    account_label,
    cli_error_message,
    parse_accounts,
    parse_status,
    parse_status_details,
    parse_dns_resolvers,
    format_key_expiry,
    format_state,
    format_version,
    TailscaleStatus,
    selected_account,
    switch_targets,
)


ADMIN_CONSOLE_URL = "https://login.tailscale.com/admin"
SHARED_BADGE = '<span foreground="#f59e0b" weight="bold">  SHARED</span>'


def device_name(node: TailscaleNode) -> str:
    offline = "" if node["online"] else " (offline)"
    if not node["shared"]:
        return f"{node['hostname']}{offline}"
    # Ulauncher renders a name containing "<span" as Pango markup
    return f"{escape(node['hostname'])}{offline}{SHARED_BADGE}"


class TailscaleExtension(Extension):
    def __init__(self):
        super().__init__()
        self.subscribe(KeywordQueryEvent, KeywordQueryEventListener(self))
        self.subscribe(ItemEnterEvent, ItemEnterEventListener(self))
        self._cache_nodes: List[TailscaleNode] = []
        self._cache_accounts: List[TailscaleAccount] = []
        self._cache_details: TailscaleStatus | None = None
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

    def _dns_status_json(self) -> str:
        try:
            result = subprocess.run(
                ["tailscale", "dns", "status", "--json"],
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
        raw = self._status_json()
        nodes, self.online = parse_status(raw)
        self._cache_details = parse_status_details(raw)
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

    def _back_item(self, query: str | None, to_status: bool = False) -> ExtensionResultItem:
        data = {"action": "show_status" if to_status else "back", "query": query}
        return ExtensionResultItem(
            icon="images/back.png",
            name="← Back",
            description="Back to Status" if to_status else "Back to main list",
            on_enter=ExtensionCustomAction(data, True),
        )

    def render_account_picker(self, query: str | None):
        accounts = self.list_accounts()
        if not switch_targets(accounts):
            return self.render(query)

        items = [self._back_item(query)]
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
        if current is None:
            return None

        if switch_targets(accounts):
            description = f"{current['tailnet']} · Enter to choose account"
            on_enter = ExtensionCustomAction({"action": "pick_account", "query": query}, True)
        else:
            description = current["tailnet"]
            on_enter = DoNothingAction()

        return ExtensionResultItem(
            icon="images/tailscale.png",
            name=f"Account: {account_label(current)}",
            description=description,
            on_enter=on_enter,
            keyword="account",
        )

    def _console_item(self) -> ExtensionResultItem:
        return ExtensionResultItem(
            icon="images/tailscale.png",
            name="Admin console",
            description="Open the Tailscale admin console in your browser",
            on_enter=OpenUrlAction(ADMIN_CONSOLE_URL),
            keyword="console admin web",
        )

    def _status_item(self, query: str | None) -> ExtensionResultItem:
        details = self._cache_details
        parts = []
        if details and details["state"]:
            parts.append(format_state(details["state"]))
        else:
            parts.append("Online" if self.online else "Offline")
        issues = len(details["health"]) if details else 0
        if issues:
            parts.append(f"⚠ {issues} issue{'s' if issues != 1 else ''}")
        parts.append("Enter for details")
        return ExtensionResultItem(
            icon="images/tailscale.png",
            name="Status",
            description=" · ".join(parts),
            on_enter=ExtensionCustomAction({"action": "show_status", "query": query}, True),
            keyword="status",
        )

    def _toggle_item(self, query: str | None) -> ExtensionResultItem:
        name = "Disconnect" if self.online else "Connect"
        return ExtensionResultItem(
            icon=f"images/{'offline' if self.online else 'online'}.png",
            name=name,
            description=f"Turn Tailscale {'off' if self.online else 'on'}",
            on_enter=ExtensionCustomAction({"action": "toggle", "query": query}, True),
            keyword=name.lower(),
        )

    def render_status_details(self, query: str | None):
        self.list_nodes()
        details = self._cache_details
        if details is None:
            return self.render(query)

        back = ExtensionCustomAction({"action": "back", "query": query}, True)

        def row(name: str, description: str, on_enter=back, icon="images/tailscale.png"):
            return ExtensionResultItem(icon=icon, name=name, description=description, on_enter=on_enter)

        state = format_state(details["state"]) or ("Online" if self.online else "Offline")
        items = [self._back_item(query)]
        if details["auth_url"]:
            items += [row("State", f"{state} · Enter to copy login URL", CopyToClipboardAction(details["auth_url"]))]
        else:
            items.append(row("State", state))

        device = " · ".join(p for p in (details["hostname"], details["ipv4"]) if p)
        items.append(
            row("This device", device, CopyToClipboardAction(details["ipv4"]) if details["ipv4"] else back)
        )

        resolvers = parse_dns_resolvers(self._dns_status_json())
        if resolvers:
            count = f"{len(resolvers)} resolver{'s' if len(resolvers) != 1 else ''}"
            items.append(
                row(
                    "DNS servers",
                    f"{count} · Enter to view",
                    ExtensionCustomAction({"action": "show_dns", "query": query}, True),
                )
            )
        else:
            items.append(row("DNS servers", "No resolvers"))

        if details["health"]:
            items += [row("⚠ Health", issue, icon="images/offline.png") for issue in details["health"]]
        else:
            items.append(row("Health", "No issues"))

        if details["version"]:
            items.append(row("Version", format_version(details)))
        if details["key_expiry"]:
            items.append(row("Key expiry", format_key_expiry(details["key_expiry"], datetime.now(timezone.utc))))
        if details["exit_node"]:
            items.append(row("Exit node", f"Using {details['exit_node']}"))

        return RenderResultListAction(items)

    def render_dns_picker(self, query: str | None):
        resolvers = parse_dns_resolvers(self._dns_status_json())
        if not resolvers:
            return self.render_status_details(query)
        return RenderResultListAction(
            [self._back_item(query, to_status=True)]
            + [
                ExtensionResultItem(
                    icon="images/tailscale.png",
                    name=addr,
                    description="Resolver",
                    on_enter=CopyToClipboardAction(addr),
                )
                for addr in resolvers
            ]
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
            [self._back_item(query)]
            + [
                ExtensionResultItem(
                    icon="images/tailscale.png",
                    name=device_name(node),
                    description=node["ipv4"],
                    on_enter=CopyToClipboardAction(node["ipv4"]),
                    # Highlighting the query would break the Shared badge's markup
                    highlightable=not node["shared"],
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
            item
            for item in (
                self._toggle_item(query),
                self._status_item(query),
                account_item,
                devices_item,
                self._console_item(),
            )
            if item
        ]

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
        if action == "show_status":
            return self.extension.render_status_details(data.get("query"))
        if action == "show_dns":
            return self.extension.render_dns_picker(data.get("query"))
        if action == "back":
            return self.extension.render(data.get("query"))

        return DoNothingAction()


if __name__ == "__main__":
    TailscaleExtension().run()
