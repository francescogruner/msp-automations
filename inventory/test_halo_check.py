"""Offline fixtures for NinjaOne to HaloPSA comparisons."""

import csv
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from unittest.mock import patch

import halo_check as h


def ninja(serial, key=1, **fields):
    return {"id": key, "organizationId": 42, "nodeClass": "WINDOWS_WORKSTATION",
            "approvalStatus": "APPROVED", "system": {"biosSerialNumber": serial},
            "systemName": "PC", **fields}


def asset(serial, key=1, **fields):
    return {"id": key, "client_id": 17, "serial_number": serial,
            "asset_name": "PC", "asset_type": "Desktop", **fields}


class HaloTests(unittest.TestCase):
    def setUp(self):
        guard = patch("urllib.request.OpenerDirector.open", side_effect=AssertionError("network"))
        guard.start()
        self.addCleanup(guard.stop)
        t = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        self.map = h.load_json(h.DEMO / "halo-map.json")

    def test_examples_are_reproducible_in_both_languages(self):
        for lang in ("it", "en"):
            out = self.d / lang
            buffer = io.StringIO()
            args = ["--demo", "--lang", lang, "--out", str(out)]
            with redirect_stdout(buffer):
                self.assertEqual(h.main(args), 0)
            s = json.loads((out / "summary.json").read_text("utf8"))
            self.assertEqual(s["unique_pairs"], 5)
            self.assertEqual(s["identified_groups"], 8)
            self.assertEqual(s["exceptions"], 7)
            self.assertEqual(s["issues"]["name_mismatch"], 2)
            self.assertEqual(s["issues"]["type_mismatch"], 2)
            self.assertEqual(s["issues"]["unseen_ninja"], 1)
            self.assertEqual(s["issues"]["unseen_halo"], 1)
            self.assertEqual(s["issues"]["duplicate_ninja"], 1)
            self.assertEqual(s["issues"]["missing_serial_ninja"], 1)
            self.assertIn("Dati fittizi" if lang == "it" else "Synthetic data", buffer.getvalue())
            self.assertNotIn("PC-06-OLD", (out / "exceptions.csv").read_text("utf-8-sig"))
            with redirect_stderr(buffer):
                self.assertEqual(h.main(args), 2)
            self.assertIn("OUTPUT_EXISTS", buffer.getvalue())

    def test_nested_json_fields_and_custom_header(self):
        source = self.d / "halo.json"
        config = {"id": "Asset ID", "client": ["customer", "key"], "serial": ["custom", "SN"],
                  "rows": ["response", "assets"]}
        source.write_text(json.dumps({"response": {"assets": [
            {"Asset ID": 1, "customer": {"key": 17}, "custom": {"SN": "Serial-1"}}]}}), "utf8")
        summary, issues = h.reconcile([ninja("serial-1")], h.halo_rows(source, config),
                                      "42", "17", config)
        self.assertEqual(issues, [])
        self.assertEqual(summary["unique_pairs"], 1)
        self.assertFalse(summary["names_requested"])
        self.assertFalse(summary["types_requested"])

    def test_unscoped_or_wrong_organizations_fail_even_if_filtered(self):
        cases = [
            (ninja("A", organizationId=55, nodeClass="MAC"), asset("A"), "ORGANIZATION_MISMATCH"),
            (ninja("A"), asset("A", client_id=99), "HALO_CLIENT_MISMATCH"),
        ]
        for n, a, code in cases:
            with self.assertRaisesRegex(h.CheckError, code):
                h.reconcile([n], [a], 42, 17, self.map)
        bad = asset("A")
        del bad["client_id"]
        with self.assertRaisesRegex(h.CheckError, "MAP_FIELD_MISSING"):
            h.reconcile([ninja("A")], [bad], 42, 17, self.map)

    def test_missing_and_unmapped_attributes_require_review(self):
        summary, rows = h.reconcile([ninja("A", systemName=""), ninja("B", 2)],
                                    [asset("A", asset_type="Other"), asset("B", 2, asset_name="",
                                     asset_type="")], 42, 17, self.map)
        self.assertEqual(len(rows), 2)
        self.assertEqual(summary["names_compared"], 0)
        self.assertEqual(summary["types_compared"], 0)
        self.assertEqual(set(summary["issues"]), {"missing_name_ninja", "unmapped_type_halo",
                                                  "missing_name_halo", "missing_type_halo"})

    def test_ambiguous_pairs_are_never_joined_by_hostname(self):
        summary, rows = h.reconcile([ninja("A")], [asset("A"), asset("A", 2, asset_type="Printer")],
                                    42, 17, self.map)
        self.assertEqual(summary["types_compared"], 0)
        self.assertEqual(summary["unique_pairs"], 0)
        self.assertEqual(rows[0]["issue"], "duplicate_halo")

    def test_same_name_and_different_serial_are_separate(self):
        summary, _ = h.reconcile([ninja("ABC-1")], [asset("ABC1")], 42, 17, self.map)
        self.assertEqual(summary["issues"], {"unseen_ninja": 1, "unseen_halo": 1})

    def test_repeated_id_is_not_equivalent_to_duplicate_serial(self):
        with self.assertRaisesRegex(h.CheckError, "REPEATED_RECORD_ID"):
            h.reconcile([ninja("A")], [asset("A"), asset("B")], 42, 17, self.map)

    def test_explicit_type_map_is_required(self):
        with self.assertRaisesRegex(h.CheckError, "TYPE_MAP"):
            h.validate_map({**self.map, "classes": {}})
        with self.assertRaisesRegex(h.CheckError, "MAP_REUSED_COLUMN"):
            h.validate_map({**self.map, "name": self.map["serial"]})

    def test_label_export_is_explicit_and_formula_safe(self):
        summary, rows = h.reconcile([ninja("A")], [asset("A", asset_name="=1+1")],
                                    42, 17, self.map, labels=True)
        summary["show_labels"] = True
        out = self.d / "test"
        h.write(out, summary, rows, "ok")
        with (out / "exceptions.csv").open("r", encoding="utf-8-sig", newline="") as stream:
            row = next(csv.DictReader(stream))
        self.assertEqual(row["halo_name"], "'=1+1")
        self.assertEqual(row["ninja_type"], "WINDOWS_WORKSTATION")

    def test_missing_map_key_does_not_produce_partial_output(self):
        broken = self.d / "bad.json"
        broken.write_text(json.dumps({**self.map, "serial": "wrong_header"}), "utf8")
        out = self.d / "failed"
        buf = io.StringIO()
        with redirect_stderr(buf):
            status = h.main(["--ninja", str(h.DEMO / "ninja-halo.csv"), "--org", "42",
                             "--halo", str(h.DEMO / "halo.csv"), "--halo-client", "17",
                             "--map", str(broken), "--out", str(out)])
        self.assertEqual(status, 2)
        self.assertIn("MAP_FIELD_MISSING", buf.getvalue())
        self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()
