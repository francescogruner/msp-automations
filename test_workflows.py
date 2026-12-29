"""Prove the report producers and real MCP stdio server work together offline."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from agent_tools.test_server import INIT, READY, LIST, call, exchange

ROOT = Path(__file__).resolve().parent


def run(*args, settings=None):
    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR") if k in os.environ}
    env.update(settings or {})
    return subprocess.run([sys.executable, "-B", "-X", "utf8", *args], env=env, cwd=ROOT,
                          capture_output=True, check=True, timeout=15).stdout


class IntegrationTests(unittest.TestCase):
    def test_three_producers_and_mcp(self):
        with tempfile.TemporaryDirectory() as folder:
            temp = Path(folder).resolve()
            run("inventory/halo_check.py", "--demo", "--out", str(temp / "check"))
            seats = temp / "seats.json"
            bridge = temp / "bridge.json"
            seats.write_bytes(run("-m", "seats", "--demo"))
            bridge.write_bytes(run("-m", "zabbix_halo", "--demo"))
            replies = exchange(INIT, READY, LIST, call("summarize_inventory", 2),
                               call("summarize_seats", 3), call("summarize_bridge", 4),
                               demo=False, script=True,
                               MSP_INVENTORY_REPORT=str(temp / "check/summary.json"),
                               MSP_SEATS_REPORT=str(seats), MSP_BRIDGE_REPORT=str(bridge))
            self.assertEqual(len(replies), 5)
            data = [r["result"]["structuredContent"] for r in replies[2:]]
            self.assertTrue(all(d["source"] == "local_demo" for d in data))
            self.assertEqual(data[0]["exceptions"], 7)
            self.assertNotIn("DEMO_PLUS", json.dumps(data))
            self.assertNotIn("organization_id", json.dumps(data))

    def test_empty_ledger_and_first_preview_config(self):
        with tempfile.TemporaryDirectory() as folder:
            dest = str(Path(folder).resolve() / "monitor.db")
            options = dict(HALO_URL="https://desk.example", HALO_CLIENT_ID="17",
                           HALO_TICKET_TYPE_ID="7", HALO_INITIAL_STATUS_ID="1",
                           HALO_RECOVERED_STATUS_ID="9", BRIDGE_SOURCE="a1",
                           ZABBIX_URL="https://internal.example/api_jsonrpc.php",
                           ZABBIX_GROUP_ID="3")
            cmd = ["-m", "zabbix_halo", "--state", dest]
            self.assertEqual(json.loads(run(*cmd, "--init", settings=options)), {"initialized": True})
            self.assertEqual(json.loads(run(*cmd, "--pending", settings=options)), {"pending": []})
            with self.assertRaises(subprocess.CalledProcessError):
                run(*cmd, "--init", settings=options)
            with self.assertRaises(subprocess.CalledProcessError):
                run(*cmd, "--preview", settings=options)  # No Zabbix token.
            with self.assertRaises(subprocess.CalledProcessError):
                run(*cmd, "--pending", settings=dict(options, HALO_CLIENT_ID="19"))
