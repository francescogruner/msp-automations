# Ask an agent to review three local reports

[Italiano](README.it.md)

Use Python 3.11+ and the standard library. The server reads approved JSON once at startup and returns counts and review steps. It has no tenant credentials, HTTP endpoint, model calls, shell tools or update operations.

## Try the synthetic data

From the repository root, run these commands to print a preview and test the actual stdio process.

```sh
python -B -m agent_tools --preview
python -B -m unittest -v agent_tools.test_server
```

Expect seven inventory exceptions, two enabled units above contract on comparable SKUs and one bridge decision in each category. A single inventory exception can carry several issue codes.

## Connect a local MCP client

For hosts with a `mcpServers` setting, replace both absolute paths below. On Windows, forward slashes work in JSON paths such as `C:/Tools/msp-automations/agent_tools/__main__.py`.

```json
{
  "mcpServers": {
    "msp-review": {
      "command": "/usr/bin/python3",
      "args": ["-B", "/opt/msp-automations/agent_tools/__main__.py", "--demo"]
    }
  }
}
```

If the host starts in the repository root, `python -B -m agent_tools --demo` is equivalent. The process waits silently for JSON-RPC on stdin. Discover the three tools and call each with `{}`. The host can close stdin to stop it. The `--demo` and `--preview` flags ignore report paths.

## Use approved reports

Remove `--demo` and add an `env` object next to `args` in the host configuration. Set only the variables you need.

```json
{
  "MSP_INVENTORY_REPORT": "/srv/review/inventory/summary.json",
  "MSP_SEATS_REPORT": "/srv/review/seats.json",
  "MSP_BRIDGE_REPORT": "/srv/review/bridge.json"
}
```

| Tool | Source | First check |
| --- | --- | --- |
| `summarize_inventory` | `summary.json` from `inventory/halo_check.py` | Check requested fields and compared pairs before interpreting issue counts. |
| `summarize_seats` | Complete JSON output from `python -B -m seats` | Separate SKU counts from seat differences. Missing values stay unknown. |
| `summarize_bridge` | JSON plan from `python -B -m zabbix_halo` | Review ambiguous events before proposed creates or resolutions. |

Use one customer and review period per process. Check report dates and provenance locally. Keep reports outside the repository in a private directory that the agent cannot change. Use absolute paths to ordinary local `.json` files in UTF-8, up to 8 MiB each. Avoid network mounts. UNC paths, relative paths, symlinks and Windows reparse points are rejected. Restart after changing a report.

The server validates the fields used for each summary, ignores unrelated text and returns only counts, flags, known codes and fixed guidance. `source` distinguishes `synthetic_example`, `local_demo` and `local_snapshot`. A mode such as `live` or `apply` describes the supplied file. The server cannot verify freshness or whether another system acted. Missing or invalid inputs produce a tool error. The host may share results with its model provider, so review its access and retention settings.

## Prompts to try

- “Call `summarize_inventory`. Label the source, report the exception count once, and group checks by device ownership and data quality. Identify any fields that were skipped.”
- “Call `summarize_seats`. Give procurement a table with shortages, surpluses and missing records. Keep opposite differences separate. List evidence needed before a billing decision.”
- “Call `summarize_bridge`. Prepare a shift handover. Start with events needing review, then list checks for proposed ticket changes. Do not send anything.”

## Protocol and limits

Single-process, sequential [stdio](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/stdio), with [per-request metadata](https://modelcontextprotocol.io/specification/2026-07-28/basic/versioning) or an [initialize handshake](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle). Supports [tool discovery and calls](https://modelcontextprotocol.io/specification/2026-07-28/server/tools), up to 64 KiB per request line and 60 tool calls per minute per process. Tests exercise both flows with a subprocess. No external MCP host or customer tenant is required.
