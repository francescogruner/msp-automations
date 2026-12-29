"""Strict, deterministic one-tenant snapshot comparison."""

import csv
import io
import json
import re
from pathlib import Path

MAX_BYTES = 8 * 1024 * 1024
FIELDS = ["organization_id", "period", "sku_id", "contracted"]
STATUSES = ("matched", "different", "missing_contract", "missing_subscription")
GUID = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", re.ASCII | re.I)


class SeatError(Exception):
    """Public diagnostics deliberately exclude input values, file paths and tokens."""


def guid(value, field):
    if not isinstance(value, str) or not GUID.fullmatch(value) or not value.strip("0-"):
        raise SeatError(f"{field} must be a nonzero, hyphenated GUID.")
    return value.lower()


def check_period(value):
    if not re.fullmatch(r"(?!0000)[0-9]{4}-(0[1-9]|1[0-2])", value):
        raise SeatError("Use a valid YYYY-MM period.")


def count(value, field):
    if type(value) is not int or not 0 <= value <= 2_147_483_647:
        raise SeatError(f"{field} must be a nonnegative 32-bit integer.")
    return value


def read_file(path: Path):
    try:
        with path.open("rb") as source:
            data = source.read(MAX_BYTES + 1)
    except (OSError, ValueError):
        raise SeatError("Cannot read input. Check file paths and permissions.") from None
    if len(data) > MAX_BYTES:
        raise SeatError("Input exceeds the 8 MiB limit.")
    return data


def parse_contracts(data, organization_id, period):
    result = {}
    try:
        rows = csv.reader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
        if next(rows, []) != FIELDS:
            raise SeatError("Expected CSV header " + ",".join(FIELDS))
        for line, row in enumerate(rows, start=2):
            context = f"CSV record {line}"
            if len(row) != 4:
                raise SeatError(f"{context} must contain exactly four fields.")
            tenant, month, raw_id, seats = row
            if guid(tenant, context + " organization_id") != organization_id or month != period:
                raise SeatError(f"{context} is for another organization or period.")
            sku = guid(raw_id, context + " sku_id")
            if sku in result:
                raise SeatError(f"Duplicate sku_id at {context}.")
            if not re.fullmatch(r"[0-9]{1,10}", seats):
                raise SeatError(f"{context} requires a whole, nonnegative contracted count.")
            result[sku] = count(int(seats), context + " contracted")
    except (UnicodeError, csv.Error):
        raise SeatError("Invalid UTF-8 CSV.") from None
    if not result:
        raise SeatError("Provide at least one contract row to establish the tenant and period.")
    return result


def _unique_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise SeatError("Duplicate JSON key.")
        obj[key] = value
    return obj


def _invalid_constant(_):
    raise SeatError("Invalid JSON number.")


def collection(data, resource):
    try:
        root = json.loads(data.decode("utf-8-sig"), object_pairs_hook=_unique_keys,
                          parse_constant=_invalid_constant)
    except (ValueError, RecursionError):
        raise SeatError("Invalid UTF-8 JSON.") from None
    if not isinstance(root, dict) or "error" in root or not isinstance(root.get("value"), list):
        raise SeatError("Expected a complete Graph response with a value array.")
    if any(key.lower().endswith(("nextlink", "deltalink")) for key in root):
        raise SeatError("Pagination detected. Supply a complete consolidated snapshot.")
    if "@odata.count" in root and count(root["@odata.count"], "@odata.count") != len(root["value"]):
        raise SeatError("Graph count does not match the number of records.")
    if "@odata.context" in root:
        context = root["@odata.context"]
        if not isinstance(context, str) or not re.search(r"#" + resource + r"(?:\([^#]*\))?$", context):
            raise SeatError("Unexpected Graph resource in @odata.context.")
    if not all(isinstance(item, dict) for item in root["value"]):
        raise SeatError("Each Graph record must be an object.")
    return root


def parse_skus(data, organization_id, period):
    root = collection(data, "subscribedSkus")
    # Optional exporter metadata. An unmodified Graph response has neither field.
    if "organization_id" in root and guid(root["organization_id"], "organization_id") != organization_id:
        raise SeatError("Graph snapshot belongs to another organization.")
    if "period" in root and root["period"] != period:
        raise SeatError("Graph snapshot belongs to another period.")
    result = {}
    for index, item in enumerate(root["value"], start=1):
        context = f"Graph record {index}"
        sku = guid(item.get("skuId"), context + " skuId")
        if sku in result:
            raise SeatError(f"Duplicate skuId at {context}.")
        units = item.get("prepaidUnits")
        if not isinstance(units, dict):
            raise SeatError(f"{context} requires prepaidUnits.")
        part = item.get("skuPartNumber")
        if part is not None and (not isinstance(part, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", part)):
            raise SeatError(f"Unexpected skuPartNumber at {context}.")
        applies = item.get("appliesTo")
        if applies not in ("User", "Company", None):
            raise SeatError(f"Unexpected appliesTo at {context}.")
        result[sku] = {
            "sku_part_number": part,
            "applies_to": applies,
            "enabled": count(units.get("enabled"), context + " prepaidUnits.enabled"),
            "consumed": count(item.get("consumedUnits"), context + " consumedUnits"),
            "warning": count(units["warning"], context + " warning") if "warning" in units else None,
            "suspended": count(units["suspended"], context + " suspended") if "suspended" in units else None,
            "locked_out": count(units["lockedOut"], context + " lockedOut") if "lockedOut" in units else None,
        }
    return result


def reconcile(mode, organization_id, period, contracts, subscriptions):
    summary = dict.fromkeys(STATUSES, 0)
    rows = []
    for sku in sorted(contracts.keys() | subscriptions.keys()):
        contracted = contracts.get(sku)
        graph = subscriptions.get(sku, {})
        enabled = graph.get("enabled")
        delta = None
        if contracted is None:
            status = "missing_contract"
        elif enabled is None:
            status = "missing_subscription"
        else:
            delta = enabled - contracted
            status = "different" if delta else "matched"
        summary[status] += 1
        rows.append({
            "sku_id": sku,
            "sku_part_number": graph.get("sku_part_number"),
            "applies_to": graph.get("applies_to"),
            "contracted": contracted,
            "enabled": enabled,
            "consumed": graph.get("consumed"),
            "enabled_minus_contracted": delta,
            "warning": graph.get("warning"),
            "suspended": graph.get("suspended"),
            "locked_out": graph.get("locked_out"),
            "status": status,
        })
    return {"mode": mode, "organization_id": organization_id, "period": period,
            "summary": summary, "rows": rows}
