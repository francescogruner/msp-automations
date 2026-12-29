import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from .assets import compare
from .bridge import Stop, confirm, database, demo, execute, plan
from .halo import Halo


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        self.file = Path(self.home.name) / "pilot.sqlite"
        self.db = self.connect(init=True)
        self.source = Mock()
        self.data = dict(id="701", state="open", severity=4, title="Private host description")
        self.source.events.return_value = [self.data]
        self.desk = Mock(recovered=9)
        self.desk.create.return_value = 4201

    def connect(self, **kw):
        db = database(self.file, ["group", 17], **kw)
        self.addCleanup(db.close)
        return db

    def poll(self):
        return execute(self.db, self.desk, plan(self.db, self.source, 4), "apply")["summary"]

    def test_demo(self):
        with patch("socket.socket", side_effect=AssertionError):
            self.assertEqual(demo(), {"mode": "demo", "summary":
                                      dict(create=1, unchanged=1, review=1, resolve=1)})

    def test_full_lifecycle_with_restart(self):
        self.assertEqual(self.poll()["create"], 1)
        self.desk.create.assert_called_once_with("701", 4)
        self.db.close()
        self.db = self.connect()
        self.assertEqual(self.poll()["unchanged"], 1)
        self.source.events.return_value = []
        self.assertEqual(self.poll()["review"], 1)
        self.desk.resolve.assert_not_called()
        self.source.events.return_value = [dict(self.data, state="resolved", severity=1)]
        self.assertEqual(self.poll()["resolve"], 1)
        self.desk.resolve.assert_called_once_with("701", 4201)
        self.source.events.return_value = [self.data]
        self.assertEqual(self.poll()["review"], 1)
        self.desk.create.assert_called_once()

    def test_preview_read_only(self):
        db = self.connect(readonly=True)
        self.assertEqual(execute(db, self.desk, plan(db, self.source, 4), "preview")
                         ["summary"]["create"], 1)
        self.assertFalse(self.desk.mock_calls)
        self.assertEqual(self.poll()["create"], 1)

    def test_partial_create_fails_closed(self):
        self.desk.create.side_effect = Stop("Unknown outcome")
        with self.assertRaises(Stop):
            self.poll()
        self.db.close()
        self.db = self.connect()
        self.assertEqual(self.poll()["review"], 1)
        self.desk.create.assert_called_once()
        self.desk.check.return_value = 1
        confirm(self.db, self.desk, "701", 4201)
        self.desk.check.assert_called_once_with("701", 4201)
        self.assertEqual(self.poll()["unchanged"], 1)

    def test_pending_recovery(self):
        self.poll()
        self.source.events.return_value = [dict(self.data, state="resolved")]
        self.desk.resolve.side_effect = Stop("Unknown outcome")
        with self.assertRaises(Stop):
            self.poll()
        self.assertEqual(self.poll()["review"], 1)
        with self.assertRaises(Stop):
            confirm(self.db, self.desk, "701", 42)
        self.desk.check.return_value = 9
        confirm(self.db, self.desk, "701", 4201)
        self.source.events.return_value = []
        self.assertFalse(any(self.poll().values()))
        self.desk.resolve.assert_called_once()

    def test_no_incorrect_state_or_automatic_reinitialization(self):
        with self.assertRaises(Stop):
            database(self.file, ["another group", 17])
        with self.assertRaises(FileExistsError):
            self.connect(init=True)
        with self.assertRaises(Stop):
            database(self.file.with_suffix(".missing"), ["group", 17])

    def test_overlapping_plans_and_input_guards(self):
        second = self.connect()
        stale = plan(second, self.source, 4)
        self.poll()
        with self.assertRaises(sqlite3.IntegrityError):
            execute(second, self.desk, stale, "apply")
        self.desk.create.assert_called_once()
        for bad in (dict(self.data, severity=True), dict(self.data, id="01"),
                    dict(self.data, id="-1"), dict(self.data, state="removed")):
            self.source.events.return_value = [bad]
            with self.assertRaises(Stop):
                self.poll()

    def test_batch_cap_and_threshold(self):
        self.source.events.return_value = [dict(self.data, severity=2)]
        self.assertEqual(self.poll()["unchanged"], 1)
        self.source.events.return_value = [dict(self.data, id=str(i)) for i in range(1, 12)]
        with self.assertRaises(Stop):
            self.poll()
        self.assertFalse(self.desk.mock_calls)


class TicketTests(unittest.TestCase):
    def setUp(self):
        self.args = ("app", "example", "edit:tickets", 17, 7, 1, 9, "a1")
        self.halo = Halo("https://desk.example", *self.args)
        self.ticket = dict(id=4201, client_id=17, tickettype_id=7, status_id=1,
                           summary="[ZBX a1 #701] Monitoring alert")

    def test_synthetic_round_trip(self):
        self.halo.request = Mock(side_effect=[{"access_token": "fixture"}, [{"id": 4201}],
                                             self.ticket, self.ticket, {"id": 4201},
                                             dict(self.ticket, status_id=9)])
        self.halo.authenticate()
        self.assertEqual(self.halo.create("701", 4), 4201)
        self.halo.resolve("701", 4201)
        calls = self.halo.request.call_args_list
        self.assertEqual(calls[0].args[1], "/auth/token")
        self.assertEqual(calls[1].args[:2], ("POST", "/api/Tickets"))
        self.assertEqual(json.loads(calls[1].args[2])[0]["summary"], self.ticket["summary"])
        self.assertEqual(json.loads(calls[4].args[2]), [dict(id=4201, status_id=9)])
        self.assertEqual(calls[5].args, ("GET", "/api/Tickets/4201"))

    def test_ticket_identity_and_operator_changes(self):
        for diff in (dict(id=42), dict(summary="new title"), dict(client_id=18),
                     dict(tickettype_id=8), dict(status_id=5)):
            self.halo.request = Mock(return_value=dict(self.ticket, **diff))
            with self.assertRaises(Stop):
                self.halo.resolve("701", 4201)
            self.halo.request.assert_called_once_with("GET", "/api/Tickets/4201")

    def test_destination_validation_and_redirect(self):
        for url in ("http://desk.example", "https://desk.example@other.example",
                    "https://desk.example/path", "https://desk.example?key=0"):
            with self.assertRaises(Stop):
                Halo(url, *self.args)
        with patch("http.client.HTTPSConnection") as factory:
            connection = factory.return_value
            connection.getresponse.return_value.status = 302
            with self.assertRaises(Stop):
                self.halo.authenticate()
            self.assertEqual(connection.request.call_count, 1)
            connection.close.assert_called_once()

    def test_already_recovered_no_second_write(self):
        self.halo.request = Mock(return_value=dict(self.ticket, status_id=9))
        self.halo.resolve("701", 4201)
        self.halo.request.assert_called_once_with("GET", "/api/Tickets/4201")

    def test_invalid_confirmation(self):
        for bad in ([], [self.ticket] * 2, {"id": True}, {"id": -1}):
            self.halo.request = Mock(return_value=bad)
            with self.assertRaises(Stop):
                self.halo.create("701", 4)


class AssetTests(unittest.TestCase):
    def test_duplicates_and_missing_links(self):
        rows = [dict(asset_id=str(i), client_id="17", zabbix_host_id=v)
                for i, v in enumerate(("1", "3", "3", "4", ""), 1)]
        self.assertEqual(compare(["1", "2", "3"], rows, "17")["summary"],
                         dict(matched=1, hosts_without_asset=1, duplicate_links=1,
                              unknown_host=1, assets_unmapped=1))
        for bad in ([dict(rows[0], client_id="18")], [rows[0], rows[0]], [],
                    [dict(rows[0], zabbix_host_id="A")]):
            with self.assertRaises(Stop):
                compare(["1"], bad, "17")
