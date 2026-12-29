"""Reduce pre-approved reports to counts and fixed review steps before serving."""

from collections import Counter
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import re
import stat
from typing import Callable


MAX_BYTES = 8 * 1024 * 1024


def check(condition):
    if not condition:
        raise ValueError("Invalid input")


def unique_object(pairs):
    obj = dict(pairs)
    check(len(obj) == len(pairs))
    return obj


def finite_number(value):
    number = float(value)
    check(math.isfinite(number))
    return number


def decode_json(raw):
    return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_object,
                      parse_float=finite_number, parse_constant=finite_number)


def read_report(location):
    path = Path(location)
    check(path.is_absolute() and path.suffix.lower() == ".json" and ".." not in path.parts)
    check(not location.replace("\\", "/").startswith("//"))
    if os.name == "nt":
        check(re.fullmatch("[a-zA-Z]:", path.drive) and ":" not in location[2:])
    for part in (*reversed(path.parents), path):
        info = part.lstat()
        check(not stat.S_ISLNK(info.st_mode))
        check(not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    check(stat.S_ISREG(info.st_mode) and info.st_size <= MAX_BYTES)
    with path.open("rb") as handle:
        raw = handle.read(MAX_BYTES + 1)
    check(len(raw) <= MAX_BYTES)
    data = decode_json(raw)
    check(isinstance(data, dict))
    return data


def count(value):
    check(type(value) is int and 0 <= value <= 2_147_483_647)
    return value


def counts(values, keys):
    check(isinstance(values, dict) and set(values) == set(keys))
    return {key: count(values[key]) for key in keys}


def guidance(totals, steps):
    return {code: text for code, text in steps.items() if totals[code]}


INVENTORY_STEPS = {
    "conflicting_serials_ninja": "Compare the different serial sources with chassis labels "
                                 "and board replacement records. Hold the match until resolved.",
    "missing_name_ninja": "Inspect the NinjaOne hostname fields and export settings. "
                          "Verify the current device name in the inventory.",
    "missing_name_halo": "Check the selected HaloPSA asset name field and its export. "
                         "Obtain the canonical name from the owner.",
    "missing_type_halo": "Check that the HaloPSA asset type was exported and confirm "
                         "its classification with the asset owner.",
    "unmapped_type_halo": "Compare the HaloPSA type with the approved category map. "
                          "Propose a mapping and validate it on a fresh export.",
    "missing_serial_ninja": "Check the NinjaOne hardware record against the asset tag. "
                            "Obtain a reliable serial before attempting a match.",
    "missing_serial_halo": "Confirm the serial with the HaloPSA asset owner and inventory "
                           "evidence before proposing a correction.",
    "duplicate_ninja": "Compare agent IDs and last check-ins for possible reinstalls. "
                       "Have the technician identify the active record.",
    "duplicate_halo": "Review asset history, ownership and linked tickets. Ask the asset "
                      "owner to identify the canonical record before any merge.",
    "unseen_halo": "Check HaloPSA client scope, inactive assets and serial formatting "
                   "before proposing a missing asset for registration.",
    "unseen_ninja": "Check NinjaOne organisation filters, agent enrolment and retirement "
                    "evidence before classifying a device as unmanaged.",
    "name_mismatch": "Verify recent renames and aliases against the device serial. "
                     "Confirm the authoritative hostname with the service desk.",
    "type_mismatch": "Compare hardware class with the HaloPSA category mapping. "
                     "Review any mapping changes with the asset owner.",
}


def inventory(report):
    check(report["mode"] in ("demo", "exports"))
    pairs = count(report["unique_pairs"])
    exceptions = count(report["exceptions"])
    issues = report["issues"]
    check(isinstance(issues, dict) and issues.keys() <= INVENTORY_STEPS.keys())
    totals = {key: count(issues.get(key, 0)) for key in INVENTORY_STEPS}
    check(max(totals.values()) <= exceptions <= sum(totals.values()))
    included, compared, requested = {}, {}, {}
    for source in ("ninja", "halo"):
        row = report["sources"][source]
        included[source] = count(row["included"])
        check(pairs <= count(row["identified"]) <= included[source] <= count(row["received"]))
    for field in ("names", "types"):
        requested[field] = report[field + "_requested"]
        check(type(requested[field]) is bool)
        compared[field] = count(report[field + "_compared"])
        check(compared[field] <= (pairs if requested[field] else 0))
    return {
        "included": included, "unique_pairs": pairs, "checks_requested": requested,
        "pairs_compared": compared, "exceptions": exceptions,
        "issue_counts": {k: v for k, v in totals.items() if v},
        "review": guidance(totals, INVENTORY_STEPS),
        "scope": "A single exception may have multiple issues. Check coverage before "
                 "interpreting a zero count. Absence from one export is inconclusive.",
    }


def demo_inventory():
    return {
        "mode": "demo", "sources": {
            "ninja": {"received": 9, "included": 9, "identified": 8},
            "halo": {"received": 7, "included": 7, "identified": 7},
        },
        "unique_pairs": 5, "names_requested": True, "types_requested": True,
        "names_compared": 5, "types_compared": 5, "exceptions": 7,
        "issues": {"duplicate_ninja": 1, "missing_serial_ninja": 1, "name_mismatch": 2,
                   "type_mismatch": 2, "unseen_halo": 1, "unseen_ninja": 1},
    }


SEAT_KEYS = ("matched", "different", "missing_contract", "missing_subscription")
SEAT_STEPS = {
    "above_contract": "Compare the enabled surplus with approved additions and effective dates. "
                      "Have the contract owner verify any unrecorded commitment.",
    "below_contract": "Check provisioning, suspended units and recent reductions against the "
                      "signed quantity before escalating a possible shortfall.",
    "missing_contract": "Check for trials, bundled rights or a different SKU mapping in the "
                        "same tenant and billing period. Ask the owner for the order.",
    "missing_subscription": "Check export completeness, SKU replacement and cancellation dates "
                            "before asking the provider to trace the subscription.",
}


def seats(report):
    check(report["mode"] in ("demo", "exports", "live"))
    check(isinstance(report["organization_id"], str) and report["organization_id"])
    check(re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", report["period"]))
    totals = counts(report["summary"], SEAT_KEYS)
    check(isinstance(report["rows"], list))
    statuses, seen = Counter(), set()
    above = below = 0
    for row in report["rows"]:
        sku = row["sku_id"]
        check(isinstance(sku, str) and sku.strip() and sku.casefold() not in seen)
        seen.add(sku.casefold())
        contract, enabled = row["contracted"], row["enabled"]
        check(contract is not None or enabled is not None)
        if contract is not None:
            count(contract)
        if enabled is not None:
            count(enabled)
            count(row["consumed"])
        else:
            check(row["consumed"] is None)
        delta = row["enabled_minus_contracted"]
        if contract is None or enabled is None:
            status = "missing_contract" if contract is None else "missing_subscription"
            check(delta is None)
        else:
            check(type(delta) is int and delta == enabled - contract)
            status = "different" if delta else "matched"
            above += max(delta, 0)
            below += max(-delta, 0)
        check(row["status"] == status)
        statuses[status] += 1
    check(all(statuses[key] == totals[key] for key in SEAT_KEYS))
    units = {"above_contract": above, "below_contract": below}
    return {
        "sku_counts": totals,
        "seat_differences_on_comparable_skus": units,
        "review": guidance(totals | units, SEAT_STEPS),
        "scope": "Enabled versus contracted units for one period. Separate SKU differences "
                 "cannot be netted for billing. Assigned counts do not establish usage.",
    }


def demo_seats():
    rows = []
    for i, (contract, enabled, consumed, delta) in enumerate((
            (20, 20, 16, 0), (10, 12, 9, 2), (None, 5, 3, None), (4, None, None, None))):
        rows.append({"sku_id": f"example-{i}", "contracted": contract, "enabled": enabled,
                     "consumed": consumed, "enabled_minus_contracted": delta, "status": SEAT_KEYS[i]})
    return {"mode": "demo", "organization_id": "example", "period": "2026-01",
            "summary": dict.fromkeys(SEAT_KEYS, 1), "rows": rows}


BRIDGE_STEPS = {
    "review": "Quarantine ambiguous cases. Verify customer routing, event identifiers "
              "and ticket history with the on-call operator before any retry.",
    "create": "Confirm the problem is active, maps to the correct customer and has "
              "no existing ticket for its correlation key.",
    "resolve": "Verify recovery against the original problem and linked ticket. "
               "Check for remaining impact and manual holds before proposing closure.",
    "unchanged": "Keep the existing state. Sample repeated events to verify that "
                 "the expected ticket remains linked without duplication.",
}


def bridge(report):
    check(report["mode"] in ("demo", "preview", "apply"))
    totals = counts(report["summary"], BRIDGE_STEPS)
    return {
        "action_counts": totals,
        "review": guidance(totals, BRIDGE_STEPS),
        "scope": "These are decisions in the supplied Zabbix to HaloPSA report. "
                 "This summary cannot confirm ticket creation or closure.",
    }


def demo_bridge():
    return {"mode": "demo", "summary": dict.fromkeys(BRIDGE_STEPS, 1)}


@dataclass(frozen=True)
class Tool:
    description: str
    variable: str
    reduce: Callable
    example: Callable


TOOLS = {
    "summarize_inventory": Tool(
        "Review NinjaOne and HaloPSA inventory coverage, exception counts and proposed checks.",
        "MSP_INVENTORY_REPORT", inventory, demo_inventory,
    ),
    "summarize_seats": Tool(
        "Compare Microsoft 365 enabled and contracted seats by SKU, keeping gaps separate.",
        "MSP_SEATS_REPORT", seats, demo_seats,
    ),
    "summarize_bridge": Tool(
        "Review Zabbix to HaloPSA ticket decisions without sending events or changing tickets.",
        "MSP_BRIDGE_REPORT", bridge, demo_bridge,
    ),
}


def snapshots(demo):
    """Read once at startup. Never fall back to examples on an input error."""
    data = {}
    for name, tool in TOOLS.items():
        try:
            if demo:
                report = tool.example()
            else:
                location = os.getenv(tool.variable)
                if not location:
                    data[name] = f"No report configured. Ask the operator to set {tool.variable} and restart."
                    continue
                report = read_report(location)
            summary = tool.reduce(report)
            source = "synthetic_example" if demo else "local_snapshot"
            if not demo and report.get("mode") == "demo":
                source = "local_demo"
            data[name] = {"source": source, "report_mode": report["mode"], **summary}
        except (OSError, ValueError, KeyError, TypeError, RecursionError, OverflowError):
            data[name] = (f"Cannot validate {tool.variable}. Ask the operator to check the "
                          "report format, size and local path, then restart.")
    return data
