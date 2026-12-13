import json
import os
import unittest
from unittest import mock

# ulauncher's Client refuses to construct without this; no connection is made.
os.environ.setdefault("ULAUNCHER_WS_API", "ws://127.0.0.1:1/test")

try:
    import main
except ImportError:  # ulauncher not installed
    main = None


def status(online, peers=()):
    return json.dumps(
        {
            "Self": {"HostName": "me", "TailscaleIPs": ["100.0.0.1"], "Online": online},
            "Peer": {p: {"HostName": p, "TailscaleIPs": ["100.1.1.1"], "Online": True} for p in peers}
            or None,
        }
    )


class ExtensionFixture:
    def setUp(self):
        self.ext = main.TailscaleExtension.__new__(main.TailscaleExtension)
        with mock.patch.object(main.TailscaleExtension, "_status_json", return_value=status(True)):
            main.TailscaleExtension.__init__(self.ext)
        self.ext.preferences = {"limit": "9"}
        self.ext._list_accounts = lambda: []
        self.ext._dns_status_json = lambda: ""


@unittest.skipIf(main is None, "ulauncher not installed")
class CacheAfterCliTest(ExtensionFixture, unittest.TestCase):
    def test_offline_result_is_not_cached(self):
        self.ext._status_json = mock.Mock(side_effect=[status(False), status(True, ["nas"])])
        self.assertEqual(len(self.ext.list_nodes()), 1)
        self.assertEqual([n["hostname"] for n in self.ext.list_nodes()], ["me", "nas"])

    def test_switch_waits_until_backend_online(self):
        self.ext.run_cli = lambda args: None
        self.ext._status_json = mock.Mock(
            side_effect=[status(False), status(False), status(True, ["nas"])] + [status(True, ["nas"])] * 5
        )
        with mock.patch.object(main.time, "sleep"):
            action = self.ext.handle_switch_action("p1", None)
        devices = [i for i in action.result_list if i.get_name() == "Devices"]
        self.assertEqual(devices[0]._description, "2 devices · 2 online · Enter to browse")
        self.assertTrue(self.ext.online)

    def test_poll_gives_up_after_deadline(self):
        self.ext.run_cli = lambda args: None
        self.ext._status_json = mock.Mock(return_value=status(False))
        with mock.patch.object(main.time, "sleep"):
            self.ext.handle_switch_action("p1", None)
        self.assertLessEqual(self.ext._status_json.call_count, 20)
        self.assertFalse(self.ext.online)


def account(id, selected, nickname):
    return {"id": id, "nickname": nickname, "tailnet": f"{nickname}.ts", "account": "a@x", "selected": selected}


def content(action):
    """Rows of a sub-list without its leading "← Back" row."""
    rows = action.result_list
    return rows[1:] if rows and rows[0].get_name() == "← Back" else rows


def enter_data(item):
    import pickle

    data = item._on_enter._data
    return pickle.loads(data) if isinstance(data, bytes) else data


@unittest.skipIf(main is None, "ulauncher not installed")
class AccountPickerTest(ExtensionFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.ext._status_json = lambda: status(True)

    def accounts(self, *accs):
        self.ext._list_accounts = lambda: list(accs)
        self.ext.invalidate_cache()

    def account_row(self):
        rows = [i for i in self.ext.render(None).result_list if i.get_name().startswith("Account")]
        return rows[0] if rows else None

    def test_account_row_opens_picker_with_two_accounts(self):
        self.accounts(account("w", True, "work"), account("h", False, "home"))
        row = self.account_row()
        self.assertEqual(row._description, "work.ts · Enter to choose account")
        self.assertEqual(enter_data(row)["action"], "pick_account")

    def test_account_row_shown_with_single_account(self):
        self.accounts(account("w", True, "work"))
        row = self.account_row()
        self.assertEqual(row.get_name(), "Account: work")
        self.assertEqual(row._description, "work.ts")

    def test_picker_lists_all_accounts_with_current_marked(self):
        self.accounts(account("w", True, "work"), account("h", False, "home"))
        items = content(self.ext.render_account_picker("q"))
        self.assertEqual([i.get_name() for i in items], ["✓ work", "home"])
        self.assertEqual(items[0]._description, "work.ts · current")
        self.assertEqual(enter_data(items[0]), {"action": "back", "query": "q"})
        self.assertEqual(enter_data(items[1]), {"action": "switch", "id": "h", "query": "q"})

    def test_picker_falls_back_to_main_list_when_no_targets(self):
        self.accounts(account("w", True, "work"))
        names = [i.get_name() for i in self.ext.render_account_picker(None).result_list]
        self.assertIn("Status", names)


@unittest.skipIf(main is None, "ulauncher not installed")
class DevicesTest(ExtensionFixture, unittest.TestCase):
    def nodes(self, json_status):
        self.ext._status_json = lambda: json_status
        self.ext.invalidate_cache()

    def names(self, action):
        return [i.get_name() for i in action.result_list]

    def test_root_collapses_nodes_into_devices_row(self):
        self.nodes(status(True, ["nas", "pi"]))
        items = self.ext.render(None).result_list
        self.assertEqual([i.get_name() for i in items], ["Disconnect", "Status", "Devices", "Admin console"])
        self.assertEqual(items[2]._description, "3 devices · 3 online · Enter to browse")
        self.assertEqual(enter_data(items[2]), {"action": "pick_device", "query": None})

    def test_query_matches_devices_row_not_individual_nodes(self):
        self.nodes(status(True, ["nas"]))
        self.assertEqual(self.names(self.ext.render("dev")), ["Devices"])
        self.assertNotIn("nas", self.names(self.ext.render("nas")))

    def test_devices_row_hidden_without_nodes(self):
        self.nodes("")
        self.assertNotIn("Devices", self.names(self.ext.render(None)))

    def test_device_picker_lists_every_node_ignoring_limit(self):
        self.ext.preferences = {"limit": "1"}
        raw = json.loads(status(False, ["nas", "pi"]))
        raw["Peer"]["pi"]["Online"] = False
        self.nodes(json.dumps(raw))
        items = content(self.ext.render_device_picker(None))
        self.assertEqual([i.get_name() for i in items], ["me (offline)", "nas", "pi (offline)"])
        self.assertEqual(items[1]._description, "100.1.1.1")
        self.assertIsInstance(items[1]._on_enter, main.CopyToClipboardAction)

    def test_device_picker_marks_shared_devices(self):
        raw = json.loads(status(True, ["nas", "mac"]))
        raw["CurrentTailnet"] = {"MagicDNSSuffix": "tail1.ts.net"}
        raw["Peer"]["nas"]["DNSName"] = "nas.tail1.ts.net."
        raw["Peer"]["mac"]["DNSName"] = "mac.tail2.ts.net."
        self.nodes(json.dumps(raw))
        raw["Peer"]["mac"]["HostName"] = "a&b"
        self.nodes(json.dumps(raw))
        items = content(self.ext.render_device_picker(None))
        self.assertEqual(items[1].get_name(), "nas")
        self.assertEqual(items[2].get_name(), "a&amp;b" + main.SHARED_BADGE)
        self.assertEqual(items[2]._description, "100.1.1.1")
        self.assertFalse(items[2]._highlightable)

    def test_device_picker_falls_back_to_main_list_without_nodes(self):
        self.nodes("")
        self.assertIn("Status", self.names(self.ext.render_device_picker(None)))


def full_status(state="Running", health=(), **self_extra):
    d = json.loads(status(state == "Running", ["nas"]))
    d.update({"BackendState": state, "Version": "1.106.3-abc", "Health": list(health),
              "ClientVersion": {"RunningLatest": True}, "AuthURL": ""})
    d["Self"].update(self_extra)
    return json.dumps(d)


@unittest.skipIf(main is None, "ulauncher not installed")
class StatusTest(ExtensionFixture, unittest.TestCase):
    def use(self, raw):
        self.ext._status_json = lambda: raw
        self.ext.invalidate_cache()

    def root(self):
        return {i.get_name(): i for i in self.ext.render(None).result_list}

    def test_root_has_status_and_separate_toggle(self):
        self.use(full_status())
        rows = self.ext.render(None).result_list
        self.assertEqual([i.get_name() for i in rows], ["Disconnect", "Status", "Devices", "Admin console"])
        self.assertEqual(rows[1]._description, "Running · Enter for details")
        self.assertEqual(rows[1]._icon, "images/tailscale.png")
        self.assertEqual(enter_data(rows[1]), {"action": "show_status", "query": None})
        self.assertEqual(rows[0]._description, "Turn Tailscale off")
        self.assertEqual(enter_data(rows[0]), {"action": "toggle", "query": None})

    def test_root_order_with_account(self):
        self.ext._list_accounts = lambda: [
            {"id": "w", "nickname": "work", "tailnet": "w.ts", "account": "a", "selected": True},
            {"id": "h", "nickname": "home", "tailnet": "h.ts", "account": "b", "selected": False},
        ]
        self.use(full_status())
        names = [i.get_name() for i in self.ext.render(None).result_list]
        self.assertEqual(names, ["Disconnect", "Status", "Account: work", "Devices", "Admin console"])

    def test_console_row_opens_admin_console(self):
        self.use(full_status())
        row = self.root()["Admin console"]
        self.assertEqual(row._on_enter.url, "https://login.tailscale.com/admin")
        self.assertEqual([i.get_name() for i in self.ext.render("console").result_list], ["Admin console"])

    def test_toggle_row_says_connect_when_stopped(self):
        self.use(full_status("Stopped"))
        root = self.root()
        self.assertEqual(root["Status"]._description, "Stopped · Enter for details")
        self.assertEqual(root["Connect"]._description, "Turn Tailscale on")

    def test_status_row_warns_about_health_issues(self):
        self.use(full_status(health=["DNS not working", "Clock skew"]))
        self.assertEqual(self.root()["Status"]._description, "Running · ⚠ 2 issues · Enter for details")

    def test_status_details_list(self):
        self.use(full_status(KeyExpiry="2099-01-01T00:00:00Z"))
        rows = content(self.ext.render_status_details("q"))
        got = [(i.get_name(), i._description) for i in rows]
        self.assertEqual(got[0], ("State", "Running"))
        self.assertEqual(got[1], ("This device", "me · 100.0.0.1"))
        self.assertIn(("Health", "No issues"), got)
        self.assertIn(("Version", "1.106.3 (up to date)"), got)
        self.assertTrue(any(n == "Key expiry" and d.startswith("Expires in") for n, d in got))
        self.assertNotIn("Exit node", [n for n, _ in got])
        self.assertIsInstance(rows[1]._on_enter, main.CopyToClipboardAction)
        self.assertEqual(enter_data(rows[0]), {"action": "back", "query": "q"})

    def test_status_details_one_row_per_health_issue(self):
        self.use(full_status(health=["DNS not working", "Clock skew"]))
        got = [(i.get_name(), i._description) for i in self.ext.render_status_details(None).result_list]
        self.assertIn(("⚠ Health", "DNS not working"), got)
        self.assertIn(("⚠ Health", "Clock skew"), got)

    def test_needs_login_copies_auth_url(self):
        raw = json.loads(full_status("NeedsLogin"))
        raw["AuthURL"] = "https://login.example/abc"
        self.use(json.dumps(raw))
        state = content(self.ext.render_status_details(None))[0]
        self.assertEqual(state._description, "Needs login · Enter to copy login URL")
        self.assertIsInstance(state._on_enter, main.CopyToClipboardAction)

    def test_status_details_fall_back_when_status_unreadable(self):
        self.use("")
        names = [i.get_name() for i in self.ext.render_status_details(None).result_list]
        self.assertIn("Status", names)
        self.assertNotIn("State", names)


@unittest.skipIf(main is None, "ulauncher not installed")
class DnsTest(ExtensionFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.ext._status_json = lambda: full_status()
        self.ext.invalidate_cache()

    def resolvers(self, *addrs):
        self.ext._dns_status_json = lambda: json.dumps({"Resolvers": [{"Addr": a} for a in addrs]})

    def details(self):
        return {i.get_name(): i for i in self.ext.render_status_details("q").result_list}

    def test_status_details_has_dns_servers_row_after_this_device(self):
        self.resolvers("100.100.100.100", "1.1.1.1")
        rows = self.ext.render_status_details("q").result_list
        names = [i.get_name() for i in rows]
        self.assertEqual(names.index("DNS servers"), names.index("This device") + 1)
        row = self.details()["DNS servers"]
        self.assertEqual(row._description, "2 resolvers · Enter to view")
        self.assertEqual(enter_data(row), {"action": "show_dns", "query": "q"})

    def test_single_resolver_wording(self):
        self.resolvers("1.1.1.1")
        self.assertEqual(self.details()["DNS servers"]._description, "1 resolver · Enter to view")

    def test_no_resolvers_row_goes_back(self):
        self.resolvers()
        row = self.details()["DNS servers"]
        self.assertEqual(row._description, "No resolvers")
        self.assertEqual(enter_data(row), {"action": "back", "query": "q"})

    def test_dns_picker_lists_resolvers_and_copies(self):
        self.resolvers("100.100.100.100", "1.1.1.1")
        items = content(self.ext.render_dns_picker(None))
        self.assertEqual([(i.get_name(), i._description) for i in items],
                         [("100.100.100.100", "Resolver"), ("1.1.1.1", "Resolver")])
        self.assertIsInstance(items[0]._on_enter, main.CopyToClipboardAction)

    def test_dns_picker_falls_back_to_status_details_when_empty(self):
        self.resolvers()
        names = [i.get_name() for i in self.ext.render_dns_picker(None).result_list]
        self.assertIn("State", names)


@unittest.skipIf(main is None, "ulauncher not installed")
class BackRowTest(ExtensionFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.ext._status_json = lambda: full_status()
        self.ext._dns_status_json = lambda: json.dumps({"Resolvers": [{"Addr": "1.1.1.1"}]})
        self.ext._list_accounts = lambda: [
            {"id": "w", "nickname": "work", "tailnet": "w.ts", "account": "a", "selected": True},
            {"id": "h", "nickname": "home", "tailnet": "h.ts", "account": "b", "selected": False},
        ]
        self.ext.invalidate_cache()

    def first(self, action):
        return action.result_list[0]

    def test_sub_lists_start_with_back_to_main(self):
        for render in (self.ext.render_device_picker, self.ext.render_account_picker,
                       self.ext.render_status_details):
            with self.subTest(render=render.__name__):
                row = self.first(render("q"))
                self.assertEqual(row.get_name(), "← Back")
                self.assertEqual(row._description, "Back to main list")
                self.assertEqual(row._icon, "images/back.png")
                self.assertEqual(enter_data(row), {"action": "back", "query": "q"})

    def test_dns_back_goes_to_status(self):
        row = self.first(self.ext.render_dns_picker("q"))
        self.assertEqual(row.get_name(), "← Back")
        self.assertEqual(row._description, "Back to Status")
        self.assertEqual(enter_data(row), {"action": "show_status", "query": "q"})

    def test_back_rows_do_not_shift_content(self):
        devices = self.ext.render_device_picker(None).result_list
        self.assertEqual(devices[1].get_name(), "me")
        accounts = self.ext.render_account_picker(None).result_list
        self.assertEqual([i.get_name() for i in accounts[1:]], ["✓ work", "home"])


if __name__ == "__main__":
    unittest.main()
