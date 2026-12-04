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


@unittest.skipIf(main is None, "ulauncher not installed")
class CacheAfterCliTest(unittest.TestCase):
    def setUp(self):
        self.ext = main.TailscaleExtension.__new__(main.TailscaleExtension)
        with mock.patch.object(main.TailscaleExtension, "_status_json", return_value=status(True)):
            main.TailscaleExtension.__init__(self.ext)
        self.ext.preferences = {"limit": "9"}
        self.ext._list_accounts = lambda: []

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


if __name__ == "__main__":
    unittest.main()
