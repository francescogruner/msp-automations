"""Small synchronous MCP stdio server. No network, subprocess or file-write API."""

import argparse
from collections import deque
import json
import sys
import time

if __package__:
    from .reports import TOOLS, decode_json, snapshots
else:  # Absolute script path in desktop MCP configurations.
    from reports import TOOLS, decode_json, snapshots


MODERN = "2026-07-28"
LEGACY = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
PREFIX = "io.modelcontextprotocol/"
INFO = {"name": "msp-automations", "version": "0.1.0"}
CAPABILITIES = {"tools": {}}
INSTRUCTIONS = (
    "State the source of each summary. Synthetic examples are for practice only. "
    "Missing reports mean unknown coverage. Suggest checks for human review only."
)
MAX_FRAME = 64 * 1024


def error(request_id, code, message, **data):
    detail = {"code": code, "message": message}
    if data:
        detail["data"] = data
    return {"jsonrpc": "2.0", "id": request_id, "error": detail}


def tool_error(description):
    return {"content": [{"type": "text", "text": description}], "isError": True}


def catalog(version):
    for name, tool in TOOLS.items():
        item = {
            "name": name,
            "description": tool.description,
            "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        }
        if version != "2024-11-05":
            item["annotations"] = {
                "readOnlyHint": True, "destructiveHint": False,
                "idempotentHint": True, "openWorldHint": False,
            }
        yield item


class Server:
    def __init__(self, demo):
        self.data = snapshots(demo)
        self.legacy = None
        self.ready = False
        self.calls = deque()

    def call(self, name, arguments, version):
        now = time.monotonic()
        while self.calls and self.calls[0] <= now - 60:
            self.calls.popleft()
        if len(self.calls) >= 60:
            return tool_error("Rate limit reached. Retry in one minute.")
        self.calls.append(now)
        if arguments:
            return tool_error("This tool takes no arguments. Retry with {}.")
        summary = self.data[name]
        if isinstance(summary, str):
            return tool_error(summary)
        result = {
            "content": [{"type": "text", "text": json.dumps(summary, separators=(",", ":"))}],
            "isError": False,
        }
        if version >= "2025-06-18":
            result["structuredContent"] = summary
        return result

    def dispatch(self, message):
        if (not isinstance(message, dict) or message.get("jsonrpc") != "2.0"
                or not isinstance(message.get("method"), str)):
            return error(None, -32600, "Invalid request")
        method = message["method"]
        params = message.get("params", {})
        if "id" not in message:
            if method == "notifications/initialized" and self.legacy and isinstance(params, dict):
                self.ready = True
            return None
        rid = message["id"]
        if type(rid) not in (str, int):
            return error(None, -32600, "Invalid request id")
        invalid = error(rid, -32602, "Invalid parameters")
        if not isinstance(params, dict) or not isinstance(params.get("_meta", {}), dict):
            return invalid
        meta = params.get("_meta", {})
        modern = PREFIX + "protocolVersion" in meta
        version = self.legacy
        if modern:
            version = meta[PREFIX + "protocolVersion"]
            if not isinstance(version, str):
                return invalid
            if version != MODERN:
                return error(rid, -32022, "Unsupported protocol version",
                             supported=[MODERN, *LEGACY], requested=version)
            if not isinstance(meta.get(PREFIX + "clientCapabilities"), dict):
                return invalid

        if method == "initialize" and not modern:
            requested = params.get("protocolVersion")
            client = params.get("clientInfo")
            if (self.legacy or not isinstance(requested, str)
                    or not isinstance(params.get("capabilities"), dict)
                    or not isinstance(client, dict)
                    or any(not isinstance(client.get(k), str) for k in ("name", "version"))):
                return invalid
            self.legacy = requested if requested in LEGACY else LEGACY[0]
            result = {"protocolVersion": self.legacy, "serverInfo": INFO,
                      "capabilities": CAPABILITIES, "instructions": INSTRUCTIONS}
        elif method == "server/discover" and modern:
            result = {"supportedVersions": [MODERN, *LEGACY], "capabilities": CAPABILITIES,
                      "instructions": INSTRUCTIONS, "ttlMs": 0, "cacheScope": "private"}
        elif method == "ping":
            result = {}
        elif not modern and not self.ready:
            return error(rid, -32002, "Initialize the MCP session first")
        elif method == "tools/list":
            if params.get("cursor") not in (None, ""):
                return invalid
            result = {"tools": list(catalog(version))}
            if modern:
                result.update(ttlMs=0, cacheScope="private")
        elif method == "tools/call":
            name, args = params.get("name"), params.get("arguments", {})
            if (not isinstance(name, str) or name not in TOOLS or not isinstance(args, dict)
                    or set(params) - {"name", "arguments", "_meta"}):
                return invalid
            result = self.call(name, args, version)
        else:
            return error(rid, -32601, "Method not found")
        if modern:
            result.update(resultType="complete", _meta={PREFIX + "serverInfo": INFO})
        return {"jsonrpc": "2.0", "id": rid, "result": result}

    def serve(self, source, target):
        while line := source.readline(MAX_FRAME + 1):
            if len(line) > MAX_FRAME:
                while line and not line.endswith(b"\n"):
                    line = source.readline(MAX_FRAME + 1)
                reply = error(None, -32600, "Request too large")
            else:
                try:
                    reply = self.dispatch(decode_json(line))
                except (ValueError, RecursionError):
                    reply = error(None, -32700, "Parse error")
            if reply is not None:
                target.write(json.dumps(reply, separators=(",", ":")).encode("utf-8") + b"\n")
                target.flush()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--demo", action="store_true", help="Serve only built-in synthetic data")
    mode.add_argument("--preview", action="store_true", help="Print all synthetic summaries and exit")
    args = parser.parse_args()
    if args.preview:
        print(json.dumps(snapshots(True), indent=2))
    else:
        Server(args.demo).serve(sys.stdin.buffer, sys.stdout.buffer)


if __name__ == "__main__":
    main()
