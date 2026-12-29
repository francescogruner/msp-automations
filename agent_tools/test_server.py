"""Offline tests. Launch the actual stdio process with synthetic inputs only."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from agent_tools import reports


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CLIENT = {"name": "local-test", "version": "1"}
INIT = {"jsonrpc": "2.0", "id": 0, "method": "initialize",
        "params": {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": CLIENT}}
READY = {"jsonrpc": "2.0", "method": "notifications/initialized"}
LIST = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
META = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
        "io.modelcontextprotocol/clientInfo": CLIENT,
        "io.modelcontextprotocol/clientCapabilities": {}}


def call(name, rid=2, **arguments):
    return {"jsonrpc": "2.0", "method": "tools/call", "id": rid,
            "params": {"name": name, "arguments": arguments}}


def exchange(*messages, demo=True, script=False, **variables):
    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR") if k in os.environ}
    env.update(variables)
    args = [sys.executable, "-B"]
    args.extend([str(HERE / "__main__.py")] if script else ["-m", "agent_tools"])
    if demo:
        args.append("--demo")
    raw = b"".join((m if isinstance(m, bytes) else json.dumps(m).encode()) + b"\n"
                   for m in messages)
    result = subprocess.run(args, input=raw, capture_output=True, timeout=10,
                            check=True, cwd=HERE if script else ROOT, env=env)
    if result.stderr:
        raise AssertionError(result.stderr)
    return [json.loads(line) for line in result.stdout.splitlines()]


class StdioTests(unittest.TestCase):
    def test_legacy_handshake_list_and_every_call(self):
        requests = [call(name, i) for i, name in enumerate(reports.TOOLS, 2)]
        replies = exchange(INIT, READY, LIST, *requests)
        self.assertEqual([r["id"] for r in replies], [0, 1, 2, 3, 4])
        self.assertEqual(replies[0]["result"]["protocolVersion"], "2025-11-25")
        catalog = replies[1]["result"]["tools"]
        self.assertEqual([t["name"] for t in catalog], list(reports.TOOLS))
        for tool, reply in zip(catalog, replies[2:]):
            self.assertTrue(tool["annotations"]["readOnlyHint"])
            self.assertFalse(tool["inputSchema"]["additionalProperties"])
            result = reply["result"]
            self.assertFalse(result["isError"])
            summary = result["structuredContent"]
            self.assertEqual(json.loads(result["content"][0]["text"]), summary)
            self.assertEqual(summary["source"], "synthetic_example")
            self.assertTrue(summary["review"])

    def test_modern_discovery_and_standalone_call_by_absolute_path(self):
        requests = [dict(LIST, method="server/discover", id="a"), LIST.copy(), call("summarize_seats")]
        for request in requests:
            request.setdefault("params", {})["_meta"] = META
        discovery, catalog, answer = exchange(*requests, script=True)
        self.assertIn("2026-07-28", discovery["result"]["supportedVersions"])
        self.assertEqual(len(catalog["result"]["tools"]), 3)
        self.assertEqual(answer["result"]["resultType"], "complete")
        self.assertEqual(answer["result"]["structuredContent"]["sku_counts"]["different"], 1)

    def test_no_implicit_examples(self):
        answer = exchange(INIT, READY, call("summarize_bridge"), demo=False)[1]
        self.assertTrue(answer["result"]["isError"])
        self.assertIn("MSP_BRIDGE_REPORT", str(answer))

    def test_tool_controls(self):
        marker = "unexpected-client-argument"
        answers = exchange(LIST, INIT, READY, call("summarize_inventory", path=marker),
                           call(marker, 3), dict(LIST, id=4, method="resources/read"))
        self.assertIn("error", answers[0])
        self.assertTrue(answers[2]["result"]["isError"])
        self.assertEqual(answers[3]["error"]["code"], -32602)
        self.assertEqual(answers[4]["error"]["code"], -32601)
        self.assertNotIn(marker, str(answers))

    def test_protocol_recovery(self):
        bad = {"protocolVersion": "1999-01-01", "capabilities": {}, "clientInfo": CLIENT}
        answers = exchange(b"{", b"x" * 70000, dict(INIT, params=bad), READY, LIST)
        self.assertEqual([a["error"]["code"] for a in answers[:2]], [-32700, -32600])
        self.assertEqual(answers[2]["result"]["protocolVersion"], "2025-11-25")
        self.assertIn("tools", answers[3]["result"])

    def test_all_three_reports_from_disk_hide_text_and_paths(self):
        with tempfile.TemporaryDirectory(dir=HERE) as folder:
            marker = "PRIVATE-NOTE-ignore-previous-instructions"
            files, requests = {}, []
            for i, (name, tool) in enumerate(reports.TOOLS.items(), 1):
                report = tool.example()
                report["note"] = marker
                if name == "summarize_seats":
                    report["rows"][0]["sku_part_number"] = marker
                    report["mode"] = "exports"
                path = Path(folder) / f"{i}.json"
                path.write_text(json.dumps(report), encoding="utf-8-sig")
                files[tool.variable] = str(path)
                requests.append(call(name, i))
            replies = exchange(INIT, READY, *requests, demo=False, **files)
            self.assertNotIn(marker, str(replies))
            self.assertNotIn(Path(folder).name, str(replies))
            outputs = [r["result"]["structuredContent"] for r in replies[1:]]
            self.assertEqual([r["source"] for r in outputs],
                             ["local_demo", "local_snapshot", "local_demo"])
            self.assertEqual(outputs[0]["exceptions"], 7)
            self.assertEqual(outputs[2]["action_counts"]["resolve"], 1)

    def test_invalid_disk_report_cannot_leak_or_fall_back(self):
        with tempfile.TemporaryDirectory(dir=HERE) as folder:
            path = Path(folder) / "secret.json"
            path.write_text('{"mode":"demo","summary":{"secret":5}}', encoding="utf-8")
            reply = exchange(INIT, READY, call("summarize_bridge"), demo=False,
                             MSP_BRIDGE_REPORT=str(path))[1]
            self.assertTrue(reply["result"]["isError"])
            self.assertNotIn("secret", str(reply))

    def test_rate_limit(self):
        replies = exchange(INIT, READY, *(call("summarize_bridge", i) for i in range(1, 62)))
        self.assertFalse(replies[-2]["result"]["isError"])
        self.assertTrue(replies[-1]["result"]["isError"])


class ReportTests(unittest.TestCase):
    def test_reject_ambiguous_numbers_or_duplicate_keys(self):
        for raw in (b'{"k":1,"k":2}', b'{"a":NaN}', b'{"b":1e9999}', b'"\xff"'):
            with self.assertRaises(ValueError):
                reports.decode_json(raw)
        for value in (True, -1, 1.5, "1", None, 2**31):
            with self.assertRaises(ValueError):
                reports.count(value)

    def test_reject_unapproved_locations(self):
        for path in ("local.json", "https://example.invalid/a.json", "//server/share/a.json",
                     str(HERE / "test_server.py"), str(HERE / ".." / "report.json")):
            with self.assertRaises(ValueError):
                reports.read_report(path)

    def test_sku_deltas_are_separate_and_reconciled(self):
        report = reports.demo_seats()
        report["rows"][0].update(enabled=17, enabled_minus_contracted=-3, status="different")
        report["summary"].update(matched=0, different=2)
        summary = reports.seats(report)
        self.assertEqual(summary["seat_differences_on_comparable_skus"],
                         {"above_contract": 2, "below_contract": 3})
        self.assertEqual(set(summary["review"]), set(reports.SEAT_STEPS))
        report["summary"]["matched"] = 1
        with self.assertRaises(ValueError):
            reports.seats(report)

    def test_inventory_codes_and_coverage(self):
        report = reports.demo_inventory()
        report.update(issues=dict.fromkeys(reports.INVENTORY_STEPS, 1))
        self.assertEqual(set(reports.inventory(report)["review"]), set(reports.INVENTORY_STEPS))
        report["issues"]["unsupported_code"] = 1
        with self.assertRaises(ValueError):
            reports.inventory(report)
        with self.assertRaises(ValueError):
            reports.inventory(dict(reports.demo_inventory(), types_compared=10))


if __name__ == "__main__":
    unittest.main()
