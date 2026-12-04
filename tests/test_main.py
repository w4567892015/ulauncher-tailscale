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

    def test_picker_lists_all_accounts_with_current_marked(self):
        self.accounts(account("w", True, "work"), account("h", False, "home"))
        items = self.ext.render_account_picker("q").result_list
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
        self.assertEqual([i.get_name() for i in items], ["Status", "Devices"])
        self.assertEqual(items[1]._description, "3 devices · 3 online · Enter to browse")
        self.assertEqual(enter_data(items[1]), {"action": "pick_device", "query": None})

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
        items = self.ext.render_device_picker(None).result_list
        self.assertEqual([i.get_name() for i in items], ["me (offline)", "nas", "pi (offline)"])
        self.assertEqual(items[1]._description, "100.1.1.1")
        self.assertIsInstance(items[1]._on_enter, main.CopyToClipboardAction)

    def test_device_picker_falls_back_to_main_list_without_nodes(self):
        self.nodes("")
        self.assertIn("Status", self.names(self.ext.render_device_picker(None)))


if __name__ == "__main__":
    unittest.main()
