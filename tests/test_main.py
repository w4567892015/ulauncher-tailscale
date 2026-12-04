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
        names = [item.get_name() for item in action.result_list]
        self.assertIn("nas", names)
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


if __name__ == "__main__":
    unittest.main()
