"""Pure helpers for the Tailscale CLI output. Must not import ulauncher."""

import json
from typing import Any, List, Optional, Tuple, TypedDict

PERMISSION_HINT = " — try: sudo tailscale set --operator=$USER"


class TailscaleNode(TypedDict):
    hostname: str
    ipv4: str
    online: bool


class TailscaleAccount(TypedDict):
    id: str
    nickname: str
    tailnet: str
    account: str
    selected: bool


def _to_node(node: Any) -> Optional[TailscaleNode]:
    if not isinstance(node, dict):
        return None
    ips = node.get("TailscaleIPs") or []
    return {
        "hostname": node.get("HostName") or "",
        "ipv4": next((ip for ip in ips if "." in ip), ""),
        "online": bool(node.get("Online")),
    }


def parse_status(raw: str) -> Tuple[List[TailscaleNode], bool]:
    """Parse `tailscale status --json` into (self + peer nodes, self online).

    Peer and TailscaleIPs are null when the backend is stopped or logged out.
    """
    try:
        status = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return [], False
    if not isinstance(status, dict):
        return [], False

    me = _to_node(status.get("Self"))
    if me is None:
        return [], False

    nodes = [me]
    for peer in (status.get("Peer") or {}).values():
        node = _to_node(peer)
        if node is not None:
            nodes.append(node)
    return nodes, me["online"]


def parse_accounts(raw: str) -> List[TailscaleAccount]:
    """Parse `tailscale switch --list --json`; return [] on anything unexpected."""
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return []
    if not isinstance(data, list):
        return []

    accounts: List[TailscaleAccount] = []
    for item in data:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        accounts.append(
            {
                "id": str(item["id"]),
                "nickname": item.get("nickname") or "",
                "tailnet": item.get("tailnet") or "",
                "account": item.get("account") or "",
                "selected": bool(item.get("selected")),
            }
        )
    return accounts


def account_label(acc: TailscaleAccount) -> str:
    return acc["nickname"] or acc["account"] or acc["id"]


def selected_account(accounts: List[TailscaleAccount]) -> Optional[TailscaleAccount]:
    return next((a for a in accounts if a["selected"]), None)


def switch_targets(accounts: List[TailscaleAccount]) -> List[TailscaleAccount]:
    return [a for a in accounts if not a["selected"]]


def cli_error_message(command: str, stderr: str) -> str:
    detail = (stderr or "").strip()
    message = f"{command} failed: {detail}" if detail else f"{command} failed"
    lowered = detail.lower()
    if "access denied" in lowered or "permission denied" in lowered:
        message += PERMISSION_HINT
    return message
