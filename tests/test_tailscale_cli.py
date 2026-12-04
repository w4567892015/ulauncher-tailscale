import json
import unittest

from tailscale_cli import (
    account_label,
    cli_error_message,
    parse_status,
    parse_accounts,
    selected_account,
    switch_targets,
)


def acc(id, selected=False, nickname="", account="a@x", tailnet="t"):
    return {
        "id": id,
        "nickname": nickname,
        "tailnet": tailnet,
        "account": account,
        "selected": selected,
    }


class ParseAccountsTest(unittest.TestCase):
    def test_parse_accounts_valid(self):
        data = [acc("c947", True, "work"), acc("a299", False, "home")]
        self.assertEqual(parse_accounts(json.dumps(data)), data)

    def test_parse_accounts_invalid(self):
        for raw in ("not json", "{}", "null"):
            with self.subTest(raw=raw):
                self.assertEqual(parse_accounts(raw), [])

    def test_parse_accounts_skips_items_without_id(self):
        raw = json.dumps([{"nickname": "x"}, acc("a1")])
        self.assertEqual([a["id"] for a in parse_accounts(raw)], ["a1"])


class LabelTest(unittest.TestCase):
    def test_label_prefers_nickname(self):
        self.assertEqual(account_label(acc("1", nickname="work", account="a@x")), "work")

    def test_label_falls_back_to_account(self):
        self.assertEqual(account_label(acc("1", nickname="", account="a@x")), "a@x")


class SelectionTest(unittest.TestCase):
    def test_selected_account(self):
        a, b = acc("1"), acc("2", selected=True)
        self.assertIs(selected_account([a, b]), b)
        self.assertIsNone(selected_account([acc("1"), acc("2")]))

    def test_switch_targets(self):
        a, b, c = acc("1"), acc("2", selected=True), acc("3")
        self.assertEqual(switch_targets([a, b, c]), [a, c])


class ErrorMessageTest(unittest.TestCase):
    def test_error_with_stderr(self):
        self.assertEqual(
            cli_error_message("tailscale switch", "boom\n"),
            "tailscale switch failed: boom",
        )

    def test_error_empty_stderr(self):
        self.assertEqual(cli_error_message("tailscale up", ""), "tailscale up failed")

    def test_error_permission_hint(self):
        hint = " — try: sudo tailscale set --operator=$USER"
        for stderr in ("Access denied: prefs write access denied", "Permission denied"):
            with self.subTest(stderr=stderr):
                self.assertTrue(cli_error_message("tailscale up", stderr).endswith(hint))


class ParseStatusTest(unittest.TestCase):
    def node(self, host, ips, online=True):
        return {"HostName": host, "TailscaleIPs": ips, "Online": online}

    def test_self_and_peers(self):
        raw = json.dumps({
            "Self": self.node("me", ["fd7a::1", "100.0.0.1"]),
            "Peer": {"k": self.node("nas", ["100.1.1.1"], False)},
        })
        nodes, online = parse_status(raw)
        self.assertTrue(online)
        self.assertEqual(nodes, [
            {"hostname": "me", "ipv4": "100.0.0.1", "online": True},
            {"hostname": "nas", "ipv4": "100.1.1.1", "online": False},
        ])

    def test_stopped_backend_with_null_peers_and_ips(self):
        raw = json.dumps({"Self": self.node("me", None, False), "Peer": None})
        nodes, online = parse_status(raw)
        self.assertFalse(online)
        self.assertEqual(nodes, [{"hostname": "me", "ipv4": "", "online": False}])

    def test_garbage(self):
        for raw in ("not json", "null", "{}"):
            with self.subTest(raw=raw):
                self.assertEqual(parse_status(raw), ([], False))


if __name__ == "__main__":
    unittest.main()
