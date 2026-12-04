import json
import unittest
from datetime import datetime, timezone

from tailscale_cli import (
    format_key_expiry,
    format_state,
    format_version,
    parse_dns_resolvers,
    parse_status_details,
)

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)


def raw(**over):
    d = {
        "Version": "1.106.3-tcd4e5f-g1234",
        "BackendState": "Running",
        "AuthURL": "",
        "Health": [],
        "ClientVersion": {"RunningLatest": True},
        "Self": {"HostName": "me", "TailscaleIPs": ["fd7a::1", "100.0.0.1"], "Online": True},
        "Peer": {
            "a": {"HostName": "nas", "TailscaleIPs": ["100.1.1.1"], "Online": True, "ExitNode": False},
        },
    }
    d.update(over)
    return json.dumps(d)


class ParseStatusDetailsTest(unittest.TestCase):
    def test_basic_fields(self):
        s = parse_status_details(raw())
        self.assertEqual(s["state"], "Running")
        self.assertEqual(s["hostname"], "me")
        self.assertEqual(s["ipv4"], "100.0.0.1")
        self.assertEqual(s["version"], "1.106.3")
        self.assertIs(s["running_latest"], True)
        self.assertEqual(s["health"], [])
        self.assertIsNone(s["key_expiry"])
        self.assertEqual(s["exit_node"], "")

    def test_exit_node_health_expiry_update(self):
        peer = {"HostName": "nas", "TailscaleIPs": ["100.1.1.1"], "Online": True, "ExitNode": True}
        s = parse_status_details(raw(
            Health=["DNS not working"],
            ClientVersion={"RunningLatest": False, "LatestVersion": "1.108.0", "UrgentSecurityUpdate": True},
            Peer={"a": peer},
            Self={"HostName": "me", "TailscaleIPs": ["100.0.0.1"], "Online": True,
                  "KeyExpiry": "2026-12-09T12:00:00Z"},
        ))
        self.assertEqual(s["health"], ["DNS not working"])
        self.assertEqual(s["exit_node"], "nas")
        self.assertEqual(s["latest_version"], "1.108.0")
        self.assertIs(s["running_latest"], False)
        self.assertIs(s["urgent_update"], True)
        self.assertEqual(s["key_expiry"], datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc))

    def test_stopped_with_nulls(self):
        s = parse_status_details(raw(BackendState="Stopped", Health=None, ClientVersion=None, Peer=None,
                                     Self={"HostName": "me", "TailscaleIPs": None, "Online": False}))
        self.assertEqual(s["state"], "Stopped")
        self.assertEqual(s["ipv4"], "")
        self.assertEqual(s["health"], [])
        self.assertIsNone(s["running_latest"])

    def test_garbage_returns_none(self):
        for bad in ("", "not json", "null", "[]"):
            with self.subTest(bad=bad):
                self.assertIsNone(parse_status_details(bad))


class FormatTest(unittest.TestCase):
    def test_format_state(self):
        self.assertEqual(format_state("Running"), "Running")
        self.assertEqual(format_state("NeedsLogin"), "Needs login")
        self.assertEqual(format_state("NeedsMachineAuth"), "Needs machine approval")
        self.assertEqual(format_state("NoState"), "Not started")
        self.assertEqual(format_state("Weird"), "Weird")

    def test_format_version(self):
        base = {"version": "1.106.3", "running_latest": True, "latest_version": "", "urgent_update": False}
        self.assertEqual(format_version(base), "1.106.3 (up to date)")
        self.assertEqual(format_version({**base, "running_latest": None}), "1.106.3")
        self.assertEqual(
            format_version({**base, "running_latest": False, "latest_version": "1.108.0"}),
            "1.106.3 → 1.108.0 available",
        )
        self.assertEqual(
            format_version({**base, "running_latest": False, "latest_version": "1.108.0", "urgent_update": True}),
            "1.106.3 → 1.108.0 available (security update)",
        )
        self.assertEqual(format_version({**base, "running_latest": False}), "1.106.3 (update available)")

    def test_format_key_expiry(self):
        d = lambda **kw: NOW.replace(**kw)
        self.assertEqual(format_key_expiry(d(day=9), NOW), "Expires in 5 days (2026-12-09)")
        self.assertEqual(format_key_expiry(d(day=5), NOW), "Expires in 1 day (2026-12-05)")
        self.assertEqual(format_key_expiry(d(hour=18), NOW), "Expires today (2026-12-04)")
        self.assertEqual(format_key_expiry(d(day=1), NOW), "Expired (2026-12-01)")


class ParseDnsResolversTest(unittest.TestCase):
    def test_resolver_addresses_in_order(self):
        raw = json.dumps({"Resolvers": [{"Addr": "100.100.100.100"}, {"Addr": "https://dns.example/q"}]})
        self.assertEqual(parse_dns_resolvers(raw), ["100.100.100.100", "https://dns.example/q"])

    def test_skips_bad_entries_and_garbage(self):
        raw = json.dumps({"Resolvers": [{"Addr": ""}, "x", {"Addr": "1.1.1.1"}]})
        self.assertEqual(parse_dns_resolvers(raw), ["1.1.1.1"])
        for bad in ("", "nope", "null", json.dumps({"Resolvers": None})):
            with self.subTest(bad=bad):
                self.assertEqual(parse_dns_resolvers(bad), [])


if __name__ == "__main__":
    unittest.main()
