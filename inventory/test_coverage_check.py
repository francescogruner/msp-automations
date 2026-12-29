"""Synthetic tests. This suite never needs tenant access or network."""
import csv
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from unittest.mock import patch
from urllib import error, parse

import coverage_check as c


def ninja(serial, key=1, **kw):
    return {"id": key, "organizationId": 42, "nodeClass": "WINDOWS_WORKSTATION",
            "approvalStatus": "APPROVED", "system": {"serialNumber": serial}, **kw}


def intune(serial, key=1, **kw):
    return {"id": key, "operatingSystem": "Windows", "serialNumber": serial,
            "tenantId": c.DEMO_TENANT, **kw}


def asset(serial, key=1):
    return {"assetId": key, "organizationId": 42, "serialNumber": serial}


def compare(n, i, **kw):
    return c.compare({"ninja": n, "intune": i}, "42", c.DEMO_TENANT, **kw)


class CoverageTests(unittest.TestCase):
    def setUp(self):
        # Unexpected live HTTP must fail the test, even when credentials are set.
        guard = patch("urllib.request.OpenerDirector.open", side_effect=AssertionError("network"))
        guard.start()
        self.addCleanup(guard.stop)
        t = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)

    def cli(self, *args, expected=0, folder="report"):
        output = io.StringIO()
        path = self.root / folder
        with redirect_stdout(output), redirect_stderr(output):
            code = c.main([str(a) for a in (*args, "--out", path)])
        self.assertEqual(expected, code, output.getvalue())
        return path, output.getvalue()

    def test_demo_outputs_have_expected_exceptions(self):
        for lang in ("it", "en"):
            path, out = self.cli("--demo", "--lang", lang, folder=lang)
            self.assertIn("Dati fittizi" if lang == "it" else "Synthetic data", out)
            self.assertEqual(out.strip(), (path / "summary.txt").read_text("utf8").strip())
            summary = json.loads((path / "summary.json").read_text("utf8"))
            self.assertEqual(summary["mode"], "demo")
            self.assertEqual(summary["matched_groups"], 2)
            self.assertEqual(summary["identified_groups"], 7)
            self.assertEqual(summary["exceptions"], 6)
            self.assertEqual(summary["sources"]["ninja"]["included"], 7)
            self.assertEqual(summary["sources"]["intune"]["other_os"], 1)
            with (path / "exceptions.csv").open(encoding="utf-8-sig", newline="") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), 6)
            self.assertEqual(rows[2]["issue"], "duplicate_ninja")
            self.assertEqual(rows[2]["ninja_ids"], "103|104")
            self.assertNotIn("ABC-01", str(rows))
            self.assertNotIn("ABC-02", str(rows))

    def test_export_ninja_contract_only(self):
        path, out = self.cli("--ninja", c.DEMO / "ninja.json", "--contract",
                             c.DEMO / "contract.csv", "--org", "42")
        result = json.loads((path / "summary.json").read_text("utf8"))
        self.assertEqual(set(result["sources"]), {"ninja", "contract"})
        self.assertEqual(result["matched_groups"], 3)
        self.assertNotIn("Intune", out)
        self.assertNotIn("ABC-", out)

    def test_atera_contract_only(self):
        p = self.root / "atera.csv"
        p.write_text("id,organizationId,serialNumber\nagent-X,42,ABC-02\n", "utf8")
        folder, _ = self.cli("--atera", p, "--org", "42", "--contract", c.DEMO / "contract.csv")
        summary = json.loads((folder / "summary.json").read_text("utf8"))
        self.assertEqual(summary["matched_groups"], 1)
        self.assertEqual(summary["issues"]["unseen_atera"], 5)

    def test_contract_counts_and_scope(self):
        data = {"ninja": [ninja("A")], "contract": [asset("A"), asset("B", 2)]}
        summary, rows = c.compare(data, "42", None)
        self.assertEqual(summary["matched_groups"], 1)
        self.assertEqual(rows, [{"issue": "unseen_ninja", "serial": "B",
                                 "ninja_ids": "", "contract_ids": "2"}])
        data["contract"][0]["organizationId"] = 43
        with self.assertRaisesRegex(c.CheckError, "ORGANIZATION_MISMATCH"):
            c.compare(data, "42", None, attested=True)

    def test_serial_matching_preserves_leading_zeroes_and_internal_punctuation(self):
        s, issues = compare([ninja(" 000A "), ninja("12-34", 2)],
                            [intune("000a"), intune("1234", 2)])
        self.assertEqual(s["matched_groups"], 1)
        self.assertEqual({i["serial"] for i in issues}, {"12-34", "1234"})

    def test_no_match_via_device_name_or_bogus_id(self):
        s, rows = compare([ninja("NA", systemName="SECRET"), ninja("B", 2)],
                          [intune("", deviceName="SECRET"), intune("C", 2)])
        self.assertEqual(s["matched_groups"], 0)
        self.assertEqual(s["exceptions"], 4)
        self.assertNotIn("SECRET", str((s, rows)))

    def test_missing_and_conflicting(self):
        s, rows = compare([ninja("A", serialNumber="unexpected"), ninja("B", 2),
                           ninja("To Be Filled By O.E.M.", 3)], [intune("A"), intune("B", 2)])
        self.assertEqual(s["issues"]["conflicting_serials_ninja"], 1)
        self.assertEqual(s["issues"]["missing_serial_ninja"], 1)
        self.assertEqual(s["matched_groups"], 1)

    def test_blank_chassis_uses_bios(self):
        d = ninja("")
        d["system"]["biosSerialNumber"] = "SKU-001"
        self.assertEqual(compare([d], [intune("sku-001")])[0]["matched_groups"], 1)

    def test_duplicate_serial_is_one_ambiguous_group(self):
        s, rows = compare([ninja("AA"), ninja("AA", 2)], [intune("AA"), intune("aa", 2)])
        self.assertEqual(s["exceptions"], 1)
        self.assertEqual(s["matched_groups"], 0)
        self.assertEqual(rows[0]["issue"], "duplicate_ninja|duplicate_intune")

    def test_source_id_must_be_unique(self):
        with self.assertRaisesRegex(c.CheckError, "REPEATED_RECORD_ID"):
            compare([ninja("A"), ninja("B")], [intune("A")])

    def test_scope_mismatch_precedes_device_filters(self):
        with self.assertRaisesRegex(c.CheckError, "ORGANIZATION_MISMATCH"):
            compare([ninja("A", organizationId=9, nodeClass="MAC")], [intune("A")], attested=True)
        with self.assertRaisesRegex(c.CheckError, "TENANT_MISMATCH"):
            compare([ninja("A")], [intune("A", tenantId="22222222-2222-4222-8444-555555555555")],
                    attested=True)

    def test_unscoped_exports_require_attestation(self):
        row = intune("A")
        del row["tenantId"]
        with self.assertRaisesRegex(c.CheckError, "MISSING_TENANT"):
            compare([ninja("A")], [row])
        self.assertEqual(compare([ninja("A")], [row], attested=True)[0]["matched_groups"], 1)

    def test_empty_source_is_not_zero_coverage(self):
        with self.assertRaisesRegex(c.CheckError, "NO_USABLE_ROWS"):
            compare([ninja("A")], [intune("0000")])
        with self.assertRaisesRegex(c.CheckError, "NO_USABLE_ROWS"):
            compare([ninja("B", approvalStatus="PENDING")], [intune("B")])

    def test_csv_formula_mitigation(self):
        s, rows = compare([ninja("=1+1", key="@ABC")], [intune("A")])
        p = self.root / "test"
        c.write_report(p, s, rows, "test")
        with (p / "exceptions.csv").open(encoding="utf-8-sig", newline="") as f:
            entry = next(r for r in csv.DictReader(f) if r["ninja_ids"])
        self.assertEqual(entry["serial"], "'=1+1")
        self.assertEqual(entry["ninja_ids"], "'@ABC")

    def test_no_overwrite(self):
        path, _ = self.cli("--demo")
        old = (path / "summary.json").read_bytes()
        _, message = self.cli("--demo", expected=2)
        self.assertIn("OUTPUT_EXISTS", message)
        self.assertEqual(old, (path / "summary.json").read_bytes())

    def test_csv_width_and_duplicates(self):
        for body in ("id,id\n3,5", "id,serialNumber\n1,2,3", "id,serialNumber\n1"):
            p = self.root / "x.csv"
            p.write_text(body, "utf8")
            with self.assertRaisesRegex(c.CheckError, "CSV_"):
                list(c.load_export(p))
        with self.assertRaisesRegex(c.CheckError, "DUPLICATE_FIELD"):
            c.parse_json(b'{"id": 1, "id": 2}')

    def test_incomplete_json_rejected_without_fetching_continuation(self):
        p = self.root / "x.json"
        p.write_text('{"value":[],"@odata.nextLink":"https://example.invalid"}', "utf8")
        path, msg = self.cli("--ninja", c.DEMO / "ninja.json", "--org", "42", "--intune",
                             p, "--tenant", c.DEMO_TENANT, expected=2)
        self.assertIn("PARTIAL_EXPORT", msg)
        self.assertFalse(path.exists())

    def test_ninja_paging_including_short_pages(self):
        seen = []

        def page(url, *, token):
            params = parse.parse_qs(parse.urlsplit(url).query)
            self.assertEqual(token, "dummy")
            self.assertEqual(params["df"], ["org = 42"])
            after = int(params.get("after", [0])[0])
            seen.append(after)
            return {0: [ninja("A", 4), ninja("B", 8)], 8: [ninja("C", 12)], 12: []}[after]

        rows = list(c.ninja_rows(c.NINJA_REGIONS["eu"], "42", "dummy", page))
        self.assertEqual(len(rows), 3)
        self.assertEqual(seen, [0, 8, 12])

    def test_ninja_cursor_and_scope_guard(self):
        for data, reason in ((ninja("A", organizationId=104), "ORGANIZATION_MISMATCH"),
                             (ninja("A"), "NINJA_PAGE_ORDER")):
            with self.assertRaisesRegex(c.CheckError, reason):
                list(c.ninja_rows(c.NINJA_REGIONS["eu"], "42", "dummy", lambda *a, **k: [data]))

    def test_graph_opaque_pagination(self):
        continuation = c.GRAPH + "?$skiptoken=example%2F123%3D%3D"
        pages = iter(({"value": [intune("A")], "@odata.nextLink": continuation},
                      {"value": [intune("B", 2)]}))
        calls = []

        def page(url, *, token):
            self.assertEqual(token, "dummy")
            calls.append(url)
            return next(pages)

        self.assertEqual(len(list(c.graph_rows("dummy", page))), 2)
        self.assertEqual(calls[-1], continuation)

    def test_graph_bad_link_never_used(self):
        for bad in ("https://example.invalid/", c.GRAPH + "/other?q=1", c.GRAPH + "?q=1#x", None):
            seen = []

            def page(url, *, token):
                seen.append(url)
                return {"value": [], "@odata.nextLink": bad}

            with self.assertRaisesRegex(c.CheckError, "GRAPH_NEXT_LINK"):
                list(c.graph_rows("dummy", page))
            self.assertEqual(len(seen), 1)

    def test_graph_repeated_page_is_an_error(self):
        with self.assertRaisesRegex(c.CheckError, "GRAPH_LOOP"):
            list(c.graph_rows("dummy", lambda url, **kw: {"value": [], "@odata.nextLink": url}))

    def test_api_uses_only_two_authorized_token_endpoints_and_read_only_gets(self):
        calls = []
        nin = c.NINJA_REGIONS["eu"]
        login = "https://login.microsoftonline.com/" + c.DEMO_TENANT + "/oauth2/v2.0/token"

        def fake(url, *, token=None, form=None):
            calls.append(url)
            if form:
                self.assertIsNone(token)
                self.assertEqual(form["grant_type"], "client_credentials")
                self.assertIn(url, (nin + "/oauth/token", login))
                self.assertEqual(form["scope"], "monitoring" if url.startswith(nin)
                                 else "https://graph.microsoft.com/.default")
                return {"token_type": "Bearer", "access_token": "fixture"}
            self.assertEqual(token, "fixture")
            if url.startswith(nin + "/v2/devices-detailed?"):
                return [] if "after" in url else [ninja("A")]
            self.assertEqual(url, c.GRAPH + "?$select=id,serialNumber,operatingSystem")
            return {"value": [{"operatingSystem": "Windows", "id": "test", "serialNumber": "A"}]}

        env = {"MSP_" + k: "synthetic" for k in ("NINJA_CLIENT_ID", "NINJA_CLIENT_SECRET",
                                                  "GRAPH_CLIENT_ID", "GRAPH_CLIENT_SECRET")}
        with patch.dict(os.environ, env, clear=True):
            sources = c.api_sources("42", c.DEMO_TENANT, "eu", fake)
            s, rows = c.compare(sources, "42", c.DEMO_TENANT, live=True)
        self.assertEqual(len(calls), 5)
        self.assertEqual(s["matched_groups"], 1)
        self.assertEqual(rows, [])
        self.assertNotIn("synthetic", str(s))

    def test_no_optional_graph_credentials_needed_for_contract_mode(self):
        def fake(url, **kwargs):
            self.assertTrue(url.startswith(c.NINJA_REGIONS["eu"]))
            if "form" in kwargs:
                return {"token_type": "bearer", "access_token": "fixture"}
            return [] if "after" in url else [ninja("A")]

        env = {"MSP_NINJA_CLIENT_ID": "id", "MSP_NINJA_CLIENT_SECRET": "fake"}
        with patch.dict(os.environ, env, clear=True):
            sources = c.api_sources("42", None, "eu", fake)
            sources["contract"] = [asset("A")]
            self.assertEqual(c.compare(sources, "42", None, live=True)[0]["matched_groups"], 1)

    def test_no_network_without_valid_configuration(self):
        with patch.dict(os.environ, {}, clear=True):
            path, msg = self.cli("--api", "--org", "42", "--region", "eu",
                                 "--tenant", c.DEMO_TENANT, expected=2)
        self.assertIn("OAUTH_CONFIGURATION", msg)
        self.assertFalse(path.exists())

    def test_http_errors_do_not_spill_or_redirect(self):
        with self.assertRaisesRegex(c.CheckError, "HTTP_REDIRECT"):
            c.NoRedirect().redirect_request(None)
        failure = error.HTTPError("https://example.invalid/", 429, "private", {}, io.BytesIO())
        with patch("urllib.request.OpenerDirector.open", side_effect=failure):
            with self.assertRaises(c.CheckError) as raised:
                c.fetch(c.GRAPH, token="dummy")
            self.assertEqual(str(raised.exception), "HTTP_429")


if __name__ == "__main__":
    unittest.main()
