"""Synthetic tests for the optional Atera adapter. No network or real credentials."""
import csv
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import atera_adapter as a


def agent(key=1, **changes):
    return {"AgentID": key, "CustomerID": 42, "OSType": "Work Station",
            "OS": "Microsoft Windows 11 Pro", "VendorSerialNumber": "ABC-01",
            "MachineName": "PRIVATE_NAME", "LastLoginUser": "PRIVATE_USER",
            "OfficeSerialNumber": "PRIVATE_LICENCE", "WindowsSerialNumber": "PRIVATE_KEY",
            **changes}


def envelope(items, page=1, pages=1, count=None, **changes):
    return json.dumps({"items": items, "page": page, "totalPages": pages,
                       "totalItemCount": len(items) if count is None else count,
                       **changes}).encode()


class AteraTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.raw = self.root / "source.json"
        self.out = self.root / "result.csv"
        self.cli_args = ["--input", str(self.raw), "--org", "42", "--out", str(self.out)]
        # Unexpected real network calls fail the test, even in the --api CLI branch.
        transport = patch.object(a.http.client, "HTTPSConnection", autospec=True)
        self.conn = transport.start()
        self.addCleanup(transport.stop)
        self.conn.side_effect = AssertionError("Unexpected network access")
        delay = patch.object(a.time, "sleep")
        delay.start()
        self.addCleanup(delay.stop)
        environment = patch.dict(os.environ, {"MSP_ATERA_TOKEN": ""})
        environment.start()
        self.addCleanup(environment.stop)

    def cli(self, args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = a.main([str(item) for item in args])
        self.assertNotIn("PRIVATE", out.getvalue() + err.getvalue())
        return code, out.getvalue(), err.getvalue()

    def test_demo_matches_checker(self):
        import coverage_check
        for suffix in [".json", ".csv"]:
            with self.subTest(suffix=suffix):
                output = self.root / ("demo" + suffix)
                code, status, _ = self.cli(["--demo", "--out", output])
                self.assertEqual(code, 0)
                c = json.loads(status)
                self.assertEqual((c["received"], c["included"], c["missing_serial"],
                                  c["other_os"], c["servers"]), (7, 5, 1, 1, 1))
                report = self.root / ("report" + suffix)
                contract = Path(__file__).parent / "sample" / "contract.csv"
                with redirect_stdout(io.StringIO()):
                    rc = coverage_check.main(["--atera", str(output), "--org", "42",
                                              "--contract", str(contract), "--out", str(report)])
                self.assertEqual(rc, 0)
                summary = json.loads((report / "summary.json").read_text(encoding="utf-8"))
                self.assertEqual(summary["matched_groups"], 3)
                self.assertEqual(summary["exceptions"], 5)
                self.assertEqual(summary["issues"]["missing_serial_atera"], 1)
        self.conn.assert_not_called()

    def test_one_complete_page_filters_and_minimizes(self):
        rows = [agent(1, VendorSerialNumber="000341"),
                agent(2, OS="Windows Server 2022"), agent(3, DeviceType="Server"),
                agent(4, OS="macOS"), agent(5, OS="Ubuntu Linux"),
                agent(6, VendorSerialNumber="To Be Filled By O.E.M."),
                agent(7, VendorSerialNumber=None)]
        self.raw.write_bytes(envelope(rows))
        code, result, _ = self.cli(self.cli_args)
        self.assertEqual(code, 0)
        data = self.out.read_text(encoding="utf8")
        self.assertNotIn("PRIVATE", data)
        self.assertEqual(data.splitlines()[0], "id,organizationId,serialNumber")
        self.assertEqual([x["serialNumber"] for x in csv.DictReader(io.StringIO(data))],
                         ["000341", "", ""])
        self.assertEqual(json.loads(result)["missing_serial"], 2)

    def test_csv_semicolon_bom_and_duplicates(self):
        raw = self.root / "source.csv"
        raw.write_text("CustomerID;AgentID;OS;VendorSerialNumber;MachineName\n"
                       "42;2;Windows 10;AB;PRIVATE_MACHINE\n"
                       "42;3;Windows 11;ab;PRIVATE_MACHINE\n", encoding="utf-8-sig")
        code, stats, _ = self.cli(["--org", 42, "--input", raw, "--out", self.out])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(stats)["duplicate_serial_groups"], 1)
        self.assertNotIn("PRIVATE", self.out.read_text())

    def test_export_not_replaced(self):
        self.out.write_bytes(b"previous")
        self.raw.write_bytes(envelope([agent()]))
        self.assertEqual(self.cli(self.cli_args)[0], 2)
        self.assertEqual(self.out.read_bytes(), b"previous")

    def test_mixed_org_even_on_non_windows_row_stops_export(self):
        self.raw.write_bytes(envelope([agent(), agent(2, CustomerID=43, OS="Linux")]))
        code, _, error = self.cli(self.cli_args)
        self.assertEqual(code, 2)
        self.assertIn("CUSTOMER_MISMATCH", error)
        self.assertFalse(self.out.exists())

    def test_incomplete_or_invalid_json_rejected(self):
        for value in (envelope([agent()], pages=2), envelope([agent()], count=2),
                      envelope([agent()], nextLink="PRIVATE_URL"),
                      b'[{"AgentID":1,"AgentID":2}]', b"[{", b'{"value":[]}'):
            with self.subTest(blob_size=len(value)):
                self.raw.write_bytes(value)
                self.assertEqual(self.cli(self.cli_args)[0], 2)
                self.assertFalse(self.out.exists())

    def test_bad_rows_do_not_produce_an_export(self):
        for data in ([agent(), agent()], [agent(0)], [agent(True)],
                     [agent(1, OS="Windows", OSType="Windows")],
                     [agent(OS="Linux", OSType="Windows")],
                     [agent(OS="Unknown", OSType="Work Station")],
                     [agent(OS="Windows Server 2019")],
                     [agent(VendorSerialNumber=None)],
                     [agent(VendorSerialNumber="=PRIVATE_FORMULA")],
                     [agent(VendorSerialNumber="bad\nline")], [], [None]):
            with self.assertRaises(a.InventoryError):
                a.normalize(data, "42")

    def test_bad_headers_or_truncated_row(self):
        path = self.root / "source.csv"
        for content in ("AgentID,AgentID\n1,2\n", "AgentID,CustomerID,OS\n1,42",
                        "AgentID,CustomerID,OS\n1,42,Windows,extra"):
            path.write_text(content)
            with self.assertRaises(a.InventoryError):
                list(a.load_file(path))

    def test_api_pages_scoped_and_ignore_link_target(self):
        calls = []
        def page(path, token, timeout):
            self.assertEqual(token, "PRIVATE_API")
            calls.append(path)
            return envelope([agent(len(calls))], len(calls), 2, 2,
                            nextLink="https://invalid.example/" if len(calls) == 1 else None)
        rows, _ = a.normalize(a.api_rows("42", "PRIVATE_API", page), "42")
        self.assertEqual(len(rows), 2)
        self.assertEqual(calls, [
            "/api/v3/agents/customer/42?page=1&itemsInPage=50",
            "/api/v3/agents/customer/42?page=2&itemsInPage=50"])

    def test_bad_customer_or_token_rejected_before_fetch(self):
        for customer, token in [("42/3", "x"), ("7?x=3", "x"), (0, "x"), ("42", None),
                                (42, "a b"), (42, "bad\nheader")]:
            with self.assertRaises(a.InventoryError):
                list(a.api_rows(customer, token))
        self.conn.assert_not_called()

    def test_bad_page_or_changing_totals(self):
        pages = [envelope([agent()], page=2), envelope([agent()], pages=101),
                 envelope([agent()], count=3), envelope([], count=0),
                 envelope([agent()], nextLink="https://invalid.example"),
                 envelope([agent()], pages=2, count=2), b'{"items":{}}']
        for blob in pages:
            def page(path, token, timeout):
                if "?page=2" in path:
                    return envelope([agent(2)], 2, pages=2, count=3)
                return blob
            with self.assertRaises(a.InventoryError):
                list(a.api_rows(42, "PRIVATE_API", page))

    def test_api_cli_fixed_get_and_errors_hide_token(self):
        self.conn.side_effect = None
        connection = self.conn.return_value
        response = connection.getresponse.return_value
        response.getheader.return_value = "application/json; charset=utf-8"
        response.read.return_value = envelope([agent()])
        args = ["--api", "--org", 42, "--out", self.out]
        self.assertEqual(self.cli(args)[0], 2)
        self.conn.assert_not_called()
        os.environ["MSP_ATERA_TOKEN"] = "PRIVATE_API"
        for status in (301, 401, 403, 429, 500, 200):
            response.status = status
            code, _, _ = self.cli(args)
            self.assertEqual(code, 0 if status == 200 else 2)
            self.assertEqual(self.out.exists(), status == 200)
            self.assertEqual(self.conn.call_args.args[0], "api.atera.com")
            self.assertEqual(connection.request.call_args.args,
                             ("GET", "/api/v3/agents/customer/42?page=1&itemsInPage=50"))
            headers = connection.request.call_args.kwargs["headers"]
            self.assertEqual(headers["Authorization"], "Bearer PRIVATE_API")
            self.assertNotIn("X-API-KEY", headers)
        self.assertEqual(response.read.call_count, 1)

    def test_api_failure_discards_partial_data(self):
        self.conn.side_effect = None
        resp = self.conn.return_value.getresponse.return_value
        resp.status = 200
        resp.getheader.return_value = "application/json"
        resp.read.side_effect = [envelope([agent()], 1, 2, 2), OSError("PRIVATE_ERROR")]
        os.environ["MSP_ATERA_TOKEN"] = "PRIVATE_API"
        code, _, _ = self.cli(["--api", "--org", 42, "--out", self.out])
        self.assertEqual(code, 2)
        self.assertFalse(self.out.exists())


if __name__ == "__main__":
    unittest.main()
