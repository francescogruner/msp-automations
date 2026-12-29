"""Synthetic cases only. The Graph transport and environment are replaced in live tests."""

import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import Mock, call, patch

from seats import graph
from seats.__main__ import DEMO_ORG, DEMO_PERIOD, FIXTURES, main, run
from seats.reconcile import SeatError, parse_contracts, parse_skus, reconcile

CSV = (FIXTURES / "contracts.csv").read_bytes().replace(b"\r\n", b"\n")
SNAPSHOT = (FIXTURES / "subscribedSkus.json").read_bytes()
OTHER = "22222222-2222-4222-8222-222222222222"
ARGS = ["--organization-id", DEMO_ORG, "--contracts", str(FIXTURES / "contracts.csv"),
        "--period", DEMO_PERIOD]
EXPORT = ARGS + ["--graph", str(FIXTURES / "subscribedSkus.json")]


def skus(doc):
    return parse_skus(json.dumps(doc).encode(), DEMO_ORG, DEMO_PERIOD)


class ComparisonTests(unittest.TestCase):
    def test_demo_and_exports_are_identical_except_mode(self):
        with patch.object(graph, "live_snapshot", side_effect=AssertionError):
            demo = run(["--demo"])
            self.assertEqual(demo["mode"], "demo")
            self.assertEqual(run(EXPORT), dict(demo, mode="exports"))
        self.assertEqual(demo["summary"], {"matched": 1, "different": 1,
                                           "missing_contract": 1, "missing_subscription": 1})
        matched, diff, unlisted, missing = demo["rows"]
        self.assertEqual(matched["status"], "matched")
        self.assertEqual(matched["consumed"], 16)
        self.assertEqual((diff["enabled"], diff["contracted"], diff["consumed"],
                          diff["enabled_minus_contracted"]), (12, 10, 9, 2))
        self.assertIsNone(unlisted["contracted"])
        self.assertIsNone(missing["enabled"])
        self.assertIsNone(unlisted["enabled_minus_contracted"])
        self.assertIsNone(missing["enabled_minus_contracted"])

    def test_zero_enabled_is_present_even_with_assignments_and_suspended_units(self):
        item = json.loads(SNAPSHOT)["value"][0]
        item["prepaidUnits"] = {"enabled": 0, "suspended": 20}
        item["skuId"] = item["skuId"].upper()
        item["accountName"] = "private@example.invalid"
        item["subscriptionIds"] = ["private-subscription"]
        report = reconcile("exports", DEMO_ORG, DEMO_PERIOD,
                           parse_contracts(CSV, DEMO_ORG, DEMO_PERIOD), skus({"value": [item]}))
        self.assertNotIn("private", json.dumps(report))
        row = report["rows"][0]
        self.assertEqual((row["status"], row["enabled_minus_contracted"]), ("different", -20))
        self.assertIsNone(row["warning"])

    def test_no_subscriptions_and_zero_contract_are_distinct(self):
        agreements = parse_contracts(CSV.replace(b",20\n", b",0\n"), DEMO_ORG, DEMO_PERIOD)
        self.assertIn(0, agreements.values())
        report = reconcile("exports", DEMO_ORG, DEMO_PERIOD, agreements, skus({"value": []}))
        self.assertEqual(report["summary"]["missing_subscription"], 3)

    def test_strict_contract_schema(self):
        head, row, *_ = CSV.splitlines(keepends=True)
        for bad in [b"", head, row, head + row + row.upper(), head + row + b",ignored",
                    CSV.replace(b"2026-01", b"2026-02", 1),
                    CSV.replace(DEMO_ORG.encode(), OTHER.encode(), 1),
                    *[CSV.replace(b",20\n", b"," + n + b"\n") for n in
                      (b"-2", b"2.0", b"", b"+1", b"2147483648")]]:
            with self.subTest(case=bad[:12]), self.assertRaises(SeatError):
                parse_contracts(bad, DEMO_ORG, DEMO_PERIOD)

    def test_missing_fields_and_invalid_numbers(self):
        item = json.loads(SNAPSHOT)["value"][0]
        for bad in [None, False, -1, 1.5, "12", 2**31]:
            with self.subTest(value=bad), self.assertRaises(SeatError):
                skus({"value": [dict(item, consumedUnits=bad)]})
            with self.subTest(value=bad), self.assertRaises(SeatError):
                skus({"value": [dict(item, prepaidUnits={"enabled": bad})]})
        for updates in [{"prepaidUnits": {}}, {"skuId": "invalid"}, {"appliesTo": []},
                        {"skuPartNumber": "private@example.invalid"}]:
            with self.assertRaises(SeatError):
                skus({"value": [dict(item, **updates)]})

    def test_reject_incomplete_or_wrong_export(self):
        for addition in [{"@odata.nextLink": "https://example.invalid/"}, {"@odata.count": 4},
                         {"@odata.context": "#users"}, {"error": {}}, {"value": {}},
                         {"organization_id": OTHER}, {"period": "2025-12"}]:
            with self.subTest(case=addition), self.assertRaises(SeatError):
                skus(dict(json.loads(SNAPSHOT), **addition))

    def test_reject_duplicate_skus_and_json_keys(self):
        item = json.loads(SNAPSHOT)["value"][0]
        with self.assertRaises(SeatError):
            skus({"value": [item, dict(item, skuId=item["skuId"].upper())]})
        for raw in [b'{"value":[],"value":[]}', b'{"value":[NaN]}', b"{", b"\xff"]:
            with self.assertRaises(SeatError):
                parse_skus(raw, DEMO_ORG, DEMO_PERIOD)

    def test_no_partial_output_or_unrecognized_values_in_errors(self):
        for args in [[], ["--live"], ARGS + ["--demo"], EXPORT + ["--live"],
                     ["--demo", "--token", "do-not-print"], EXPORT + ["--period", "2026-13"]]:
            with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
                self.assertEqual(main(args), 2)
            self.assertEqual(out.getvalue(), "")
            self.assertNotIn("do-not-print", err.getvalue())


def response(data, status=200):
    return Mock(status=status, read=Mock(return_value=data))


class GuardedGraphTests(unittest.TestCase):
    def setUp(self):
        self.transport = self.enterContext(patch.object(graph.http.client, "HTTPSConnection"))
        self.client = self.transport.return_value
        self.env = {"M365_GRAPH_TOKEN": "fixture"}
        self.enterContext(patch.object(graph, "os")).environ = self.env
        self.clock = self.enterContext(patch.object(graph, "current_period", return_value=DEMO_PERIOD))
        self.organization = json.dumps({"value": [{"id": DEMO_ORG}]}).encode()

    def test_exact_allowed_gets_only(self):
        self.client.getresponse.side_effect = [response(self.organization), response(SNAPSHOT)]
        self.assertEqual(run(ARGS + ["--live"]), dict(run(["--demo"]), mode="live"))
        self.assertEqual(self.transport.call_args_list, [call("graph.microsoft.com", timeout=15)] * 2)
        self.assertEqual([c.args for c in self.client.request.call_args_list],
                         [("GET", graph.ORGANIZATION), ("GET", graph.SKUS)])
        self.assertEqual(self.client.close.call_count, 2)

    def test_mismatch_and_redirect_block_before_skus(self):
        for bad in [response(self.organization.replace(DEMO_ORG.encode(), OTHER.encode())),
                    response(b'{"value":[]}'), response(b"", 302), response(b"", 403)]:
            self.client.reset_mock()
            self.client.getresponse.return_value = bad
            with self.assertRaises(SeatError):
                run(ARGS + ["--live"])
            self.assertEqual(self.client.request.call_count, 1)

    def test_bad_credentials_or_scope_prevent_requests(self):
        with self.assertRaises(SeatError):
            graph._get("/v1.0/users", "fixture")
        with self.assertRaises(SeatError):
            graph.live_snapshot(DEMO_ORG, "2001-02")
        with self.assertRaises(SeatError):
            run(["--organization-id", OTHER, *ARGS[2:], "--live"])
        for token in ("", "header\r\ninjection"):
            self.env["M365_GRAPH_TOKEN"] = token
            with self.assertRaises(SeatError):
                run(ARGS + ["--live"])
        self.transport.assert_not_called()

    def test_pagination_never_contacted(self):
        partial = b'{"value":[],"@odata.nextLink":"https://example.invalid"}'
        self.client.getresponse.side_effect = [response(self.organization), response(partial)]
        with self.assertRaises(SeatError):
            run(ARGS + ["--live"])
        self.assertEqual(self.client.request.call_count, 2)

    def test_network_failure_does_not_disclose_details(self):
        self.client.getresponse.side_effect = OSError("private-error")
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            self.assertEqual(main(ARGS + ["--live"]), 2)
        self.assertNotIn("private-error", err.getvalue())
        self.assertEqual(out.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
