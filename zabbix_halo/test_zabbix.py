"""Synthetic Zabbix API tests. All network calls are replaced."""

import json
import ssl
import unittest
from unittest.mock import Mock, patch

from .zabbix import Zabbix, ZabbixError, _MAX_BYTES


URL = "https://monitor.example:8443/zabbix/api_jsonrpc.php"
TOKEN = "fixture-secret"
GROUP = [{"groupid": "17"}]
OPEN = [{"eventid": "10"}]
HOST = [{"hostid": "33"}]


def event(ident="10", recovery="0", **changes):
    row = {"eventid": ident, "r_eventid": recovery, "value": "1", "source": "0",
           "object": "0", "severity": "4", "name": "Disk usage high", "hosts": HOST}
    return {**row, **changes}


class PollTests(unittest.TestCase):
    def setUp(self):
        self.client = Zabbix(URL, TOKEN, "17")
        self.rpc = self.enterContext(patch.object(self.client, "_rpc"))

    def test_inventory_requests_only_scoped_host_ids(self):
        self.rpc.side_effect = [GROUP, HOST + [{"hostid": "5"}], "2"]
        self.assertEqual(self.client.host_ids(), ["5", "33"])
        group, hosts, count = self.rpc.call_args_list
        self.assertEqual(group.args, ("hostgroup.get",))
        self.assertEqual(hosts.args, ("host.get",))
        self.assertEqual(hosts.kwargs, {"output": ["hostid"], "groupids": ["17"], "limit": 501})
        self.assertEqual(count.args, ("host.get",))
        self.assertEqual(count.kwargs, {"groupids": ["17"], "countOutput": True})
        self.rpc.side_effect = [GROUP, [], "0"]
        self.assertEqual(self.client.host_ids(), [])

    def test_inventory_fails_closed(self):
        oversized = [{"hostid": str(i + 1)} for i in range(501)]
        for replies in ([[]], [GROUP + [{"groupid": "2"}]], [GROUP, HOST + HOST],
                        [GROUP, [{"hostid": "0"}]], [GROUP, oversized],
                        [GROUP, HOST, "2"], [GROUP, HOST, True]):
            self.rpc.side_effect = replies
            with self.assertRaises(ZabbixError):
                self.client.host_ids()

    def test_scoped_open_and_confirmed_recovery_only(self):
        self.rpc.side_effect = [GROUP, OPEN, "1", [event(), event("4", "9"), event("6")], HOST]
        self.assertEqual(self.client.events(["4", "4", "6", "7"]), [
            {"id": "4", "state": "resolved", "severity": 4, "title": "Disk usage high"},
            {"id": "10", "state": "open", "severity": 4, "title": "Disk usage high"}])
        group, opened, count, details, members = self.rpc.call_args_list
        self.assertEqual(group.kwargs, {"output": ["groupid"], "limit": 2})
        for call in (opened, count, details, members):
            self.assertEqual(call.kwargs["groupids"], ["17"])
        self.assertFalse(opened.kwargs["recent"])
        self.assertTrue(count.kwargs["countOutput"])
        self.assertEqual(details.kwargs["value"], 1)
        self.assertEqual(set(details.kwargs["eventids"]), {"4", "6", "7", "10"})
        self.assertEqual(members.kwargs["hostids"], ["33"])

    def test_recovery_between_requests_wins(self):
        self.rpc.side_effect = [GROUP, OPEN, 1, [event("10", "12")], HOST]
        self.assertEqual(self.client.events(["10"])[0]["state"], "resolved")
        self.rpc.side_effect = [GROUP, OPEN, 1, [event("10", "12")]]
        self.assertEqual(self.client.events([]), [])

    def test_missing_does_not_close_or_reopen(self):
        self.rpc.side_effect = [GROUP, [], "0", [], GROUP, [], 0, [event()]]
        for _ in range(2):
            self.assertEqual(self.client.events(["10"]), [])

    def test_empty_snapshot_does_not_request_all_events(self):
        self.rpc.side_effect = [GROUP, [], "0"]
        self.assertEqual(self.client.events([]), [])
        self.assertEqual(self.rpc.call_count, 3)

    def test_isolation(self):
        for reply in ([], [{"groupid": "18"}], GROUP + [{"groupid": "18"}]):
            self.rpc.side_effect = [reply]
            with self.assertRaises(ZabbixError):
                self.client.events([])
        for members in ([], [{"hostid": "35"}], HOST + HOST):
            self.rpc.side_effect = [GROUP, OPEN, "1", [event()], members]
            with self.assertRaises(ZabbixError):
                self.client.events([])

    def test_incomplete_or_duplicate_results(self):
        oversized = [{"eventid": str(i + 1)} for i in range(501)]
        for replies in ([GROUP, oversized], [GROUP, OPEN + OPEN], [GROUP, OPEN, 2],
                        [GROUP, OPEN, 1, []], [GROUP, OPEN, 1, [event("12")]],
                        [GROUP, OPEN, 1, [event(), event()]]):
            self.rpc.side_effect = replies
            with self.assertRaises(ZabbixError):
                self.client.events([])

    def test_malformed_events_fail_closed(self):
        for changes in ({"hosts": []}, {"hosts": HOST + [{"hostid": "44"}]}, {"severity": True},
                        {"severity": "6"}, {"source": 1}, {"object": "2"}, {"value": "0"},
                        {"r_eventid": None}, {"r_eventid": "10"}, {"r_eventid": "-2"},
                        {"name": " "}, {"name": "spoof\nline"}, {"name": "\ud800"}):
            with self.subTest(changes=changes):
                self.rpc.side_effect = [GROUP, OPEN, 1, [event(**changes)]]
                with self.assertRaises(ZabbixError):
                    self.client.events([])

    def test_bad_configuration_and_tracked_ids_are_rejected_locally(self):
        for url in (URL.replace("https", "http"), URL + "?", URL + "#", URL + "/",
                    URL.replace("monitor", "user@monitor"), URL.replace("8443", "65536"),
                    URL.replace("zabbix", ".."), URL.replace("zabbix", "a\\b"), URL + "\n"):
            with self.assertRaises(ZabbixError):
                Zabbix(url, TOKEN, "17")
        for bad in (None, 1, "0", "-1", "01", " 1", "١", str(2**63)):
            with self.assertRaises(ZabbixError):
                Zabbix(URL, TOKEN, bad)
            with self.assertRaises(ZabbixError):
                self.client.events([bad])
        for token in ("", "test\r\nInjected"):
            with self.assertRaises(ZabbixError):
                Zabbix(URL, token, "17")
        with self.assertRaises(ZabbixError):
            self.client.events(["10"] * 501)
        self.rpc.assert_not_called()


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.client = Zabbix(URL, TOKEN, "17")
        self.connect = self.enterContext(patch("http.client.HTTPSConnection"))
        self.conn = self.connect.return_value
        self.reply = Mock(status=200, chunked=False)
        self.reply.getheader.return_value = None
        self.conn.getresponse.return_value = self.reply

    def test_write_methods_are_blocked_before_connecting(self):
        with self.assertRaises(ZabbixError):
            self.client._rpc("event.acknowledge")
        self.connect.assert_not_called()

    def test_verified_direct_https_and_header_only_token(self):
        self.reply.read.return_value = b'{"jsonrpc":"2.0","id":1,"result":[]}'
        self.assertEqual(self.client._rpc("problem.get", recent=False), [])
        self.assertEqual(self.connect.call_args.args, ("monitor.example", 8443))
        options = self.connect.call_args.kwargs
        self.assertTrue(options["context"].check_hostname)
        self.assertEqual(options["context"].verify_mode, ssl.CERT_REQUIRED)
        self.assertEqual(options["timeout"], 15)
        call = self.conn.request.call_args
        self.assertEqual(call.args, ("POST", "/zabbix/api_jsonrpc.php"))
        self.assertEqual(call.kwargs["headers"]["Authorization"], "Bearer " + TOKEN)
        self.assertNotIn(TOKEN, call.kwargs["body"])
        self.assertEqual(json.loads(call.kwargs["body"])["method"], "problem.get")
        self.reply.read.assert_called_once_with(_MAX_BYTES + 1)
        self.conn.close.assert_called_once()

    def test_redirect_is_never_followed(self):
        self.reply.status = 307
        with self.assertRaises(ZabbixError):
            self.client.events([])
        self.connect.assert_called_once()
        self.reply.read.assert_not_called()
        self.conn.close.assert_called_once()

    def test_sanitized_errors_and_invalid_replies(self):
        for raw in (b'{"jsonrpc":"2.0","id":1,"error":"fixture-secret"}',
                    b'{"jsonrpc":"2.0","id":2,"result":[]}',
                    b'{"jsonrpc":"2.0","id":1,"result":[],"result":[]}',
                    b'{"jsonrpc":"2.0","id":true,"result":[]}', b'\xff', b'x' * (_MAX_BYTES + 1)):
            self.reply.read.return_value = raw
            with self.assertRaises(ZabbixError) as error:
                Zabbix(URL, TOKEN, "17")._rpc("problem.get")
            self.assertNotIn(TOKEN, str(error.exception))
        self.conn.request.side_effect = TimeoutError(TOKEN)
        with self.assertRaises(ZabbixError) as error:
            self.client.events([])
        self.assertNotIn(TOKEN, str(error.exception))

    def test_incomplete_body(self):
        self.reply.getheader.return_value = "100"
        self.reply.read.return_value = b'{"jsonrpc":"2.0","id":1,"result":[]}'
        with self.assertRaises(ZabbixError):
            self.client._rpc("problem.get")
