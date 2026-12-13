"""Pure helpers for the Tailscale CLI output. Must not import ulauncher."""

import json
from datetime import datetime
from typing import Any, List, Optional, Tuple, TypedDict

PERMISSION_HINT = " — try: sudo tailscale set --operator=$USER"


class TailscaleNode(TypedDict):
    hostname: str
    ipv4: str
    online: bool
    shared: bool


class TailscaleAccount(TypedDict):
    id: str
    nickname: str
    tailnet: str
    account: str
    selected: bool


def _is_shared(node: dict, dns_suffix: str) -> bool:
    """A device shared in from another tailnet has a MagicDNS name outside ours."""
    dns_name = (node.get("DNSName") or "").rstrip(".")
    if not dns_suffix or not dns_name:
        return False
    return not dns_name.endswith("." + dns_suffix.rstrip("."))


def _to_node(node: Any, dns_suffix: str = "") -> Optional[TailscaleNode]:
    if not isinstance(node, dict):
        return None
    ips = node.get("TailscaleIPs") or []
    return {
        "hostname": node.get("HostName") or "",
        "ipv4": next((ip for ip in ips if "." in ip), ""),
        "online": bool(node.get("Online")),
        "shared": _is_shared(node, dns_suffix),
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

    tailnet = status.get("CurrentTailnet")
    dns_suffix = (tailnet.get("MagicDNSSuffix") or "") if isinstance(tailnet, dict) else ""

    nodes = [me]
    for peer in (status.get("Peer") or {}).values():
        node = _to_node(peer, dns_suffix)
        if node is not None:
            nodes.append(node)
    return nodes, me["online"]


class TailscaleStatus(TypedDict):
    state: str
    auth_url: str
    hostname: str
    ipv4: str
    health: List[str]
    version: str
    latest_version: str
    running_latest: Optional[bool]
    urgent_update: bool
    key_expiry: Optional[datetime]
    exit_node: str


STATE_LABELS = {
    "NoState": "Not started",
    "NeedsLogin": "Needs login",
    "NeedsMachineAuth": "Needs machine approval",
    "Stopped": "Stopped",
    "Starting": "Starting",
    "Running": "Running",
}


def _parse_time(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def parse_status_details(raw: str) -> Optional[TailscaleStatus]:
    """Details for the Status sub-list from `tailscale status --json`; None if unreadable."""
    try:
        status = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(status, dict):
        return None

    me = status.get("Self") if isinstance(status.get("Self"), dict) else {}
    node = _to_node(me) or {"hostname": "", "ipv4": ""}
    client = status.get("ClientVersion") if isinstance(status.get("ClientVersion"), dict) else None
    peers = status.get("Peer") or {}
    exit_peer = next(
        (p for p in peers.values() if isinstance(p, dict) and p.get("ExitNode")), None
    )

    return {
        "state": status.get("BackendState") or "",
        "auth_url": status.get("AuthURL") or "",
        "hostname": node["hostname"],
        "ipv4": node["ipv4"],
        "health": [h for h in (status.get("Health") or []) if isinstance(h, str)],
        "version": (status.get("Version") or "").split("-")[0],
        "latest_version": (client or {}).get("LatestVersion") or "",
        "running_latest": bool(client.get("RunningLatest")) if client is not None else None,
        "urgent_update": bool((client or {}).get("UrgentSecurityUpdate")),
        "key_expiry": _parse_time(me.get("KeyExpiry")),
        "exit_node": (exit_peer or {}).get("HostName") or "",
    }


def parse_dns_resolvers(raw: str) -> List[str]:
    """Resolver addresses from `tailscale dns status --json`; [] if unreadable."""
    try:
        status = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return []
    if not isinstance(status, dict):
        return []
    return [
        r["Addr"]
        for r in (status.get("Resolvers") or [])
        if isinstance(r, dict) and isinstance(r.get("Addr"), str) and r["Addr"]
    ]


def format_state(state: str) -> str:
    return STATE_LABELS.get(state, state)


def format_version(details: Any) -> str:
    version = details["version"]
    if details["running_latest"] is None:
        return version
    if details["running_latest"]:
        return f"{version} (up to date)"
    latest = details["latest_version"]
    text = f"{version} → {latest} available" if latest else f"{version} (update available)"
    if details["urgent_update"]:
        text += " (security update)"
    return text


def format_key_expiry(expiry: datetime, now: datetime) -> str:
    date = expiry.strftime("%Y-%m-%d")
    if expiry <= now:
        return f"Expired ({date})"
    days = (expiry.date() - now.date()).days
    if days == 0:
        return f"Expires today ({date})"
    return f"Expires in {days} day{'s' if days != 1 else ''} ({date})"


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
