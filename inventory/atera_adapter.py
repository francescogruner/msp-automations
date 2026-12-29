#!/usr/bin/env python3
"""Read one Atera customer's Windows PC inventory. Offline unless --api is explicit."""

import argparse
from collections import Counter
import csv
import http.client
import io
import json
import os
from pathlib import Path
import re
import sys
import time

HOST = "api.atera.com"
OUTPUT_FIELDS = ("id", "organizationId", "serialNumber")
MAX_INPUT = 16 * 1024 * 1024
MAX_ROWS = 50_000
PAGE_SIZE = 50
MAX_PAGES = 100
MAX_PAGE_BYTES = 4 * 1024 * 1024
MAX_API_BYTES = 64 * 1024 * 1024
MISSING = {"NA", "NONE", "NULL", "UNKNOWN", "NOTAVAILABLE", "NOTSPECIFIED",
           "TOBEFILLEDBYOEM", "DEFAULTSTRING", "SYSTEMSERIALNUMBER", "NOSERIAL",
           "NOSERIALNUMBER", "NOTAPPLICABLE", "SERIALNUMBER", "OEM"}


class InventoryError(Exception):
    """Fixed diagnostic codes only. No raw fields, URLs, credentials or filenames."""


def check(ok, code):
    if not ok:
        raise InventoryError(code)


def identifier(value, code):
    check(type(value) in (str, int), code)
    value = str(value).strip()
    check(re.fullmatch(r"[1-9][0-9]{0,9}", value) and int(value) <= 2147483647, code)
    return value


def text(value):
    if value is None:
        return ""
    check(type(value) in (str, int), "FIELD_TYPE")
    value = str(value)
    check(len(value) <= 256 and value.isprintable(), "INVALID_FIELD")
    return value.strip()


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        check(key not in result, "DUPLICATE_FIELD")
        result[key] = value
    return result


def decode_json(blob):
    try:
        return json.loads(blob.decode("utf-8-sig"), object_pairs_hook=unique_object)
    except (ValueError, RecursionError):
        raise InventoryError("INVALID_JSON") from None


def load_file(path):
    check(path.suffix.lower() in (".csv", ".json"), "INPUT_FORMAT")
    check(path.is_file() and not path.is_symlink(), "INPUT_FILE")
    with path.open("rb") as stream:
        blob = stream.read(MAX_INPUT + 1)
    check(len(blob) <= MAX_INPUT, "INPUT_SIZE")
    if path.suffix.lower() == ".json":
        data = decode_json(blob)
        if isinstance(data, dict):
            check(type(data.get("page")) is int and data["page"] == 1 and
                  type(data.get("totalPages")) is int and data["totalPages"] == 1 and
                  not data.get("nextLink") and type(data.get("items")) is list and
                  type(data.get("totalItemCount")) is int and
                  data["totalItemCount"] == len(data["items"]), "PARTIAL_EXPORT")
            data = data["items"]
        check(type(data) is list, "EXPECTED_ARRAY")
        yield from data
        return
    content = blob.decode("utf-8-sig")
    header = content.partition("\n")[0]
    sep = ";" if header.count(";") > header.count(",") else ","
    reader = csv.DictReader(io.StringIO(content, newline=""), delimiter=sep, strict=True)
    names = reader.fieldnames or []
    check(names and all(names) and len(names) == len(set(names)), "CSV_HEADERS")
    for row in reader:
        check(None not in row and None not in row.values(), "CSV_WIDTH")
        yield row


def get_page(path, token, timeout):
    # Fixed host. HTTPSConnection never follows redirects and doesn't read proxy settings.
    conn = http.client.HTTPSConnection(HOST, timeout=timeout)
    try:
        conn.request("GET", path, headers={"Accept": "application/json",
                                           "Accept-Encoding": "identity",
                                           "Authorization": "Bearer " + token})
        response = conn.getresponse()
        check(response.status not in (401, 403), "CHECK_READ_PERMISSION")
        check(response.status != 429, "RATE_LIMIT")
        check(response.status == 200, "HTTP_STATUS")
        mime = response.getheader("Content-Type", "").partition(";")[0].strip().lower()
        check(mime == "application/json" or mime.endswith("+json"), "EXPECTED_JSON")
        blob = response.read(MAX_PAGE_BYTES + 1)
        check(len(blob) <= MAX_PAGE_BYTES, "PAGE_SIZE")
        return blob
    finally:
        conn.close()


def api_rows(org, token, fetch=get_page):
    """Only GET /agents/customer/{id}. No global fallback and no nextLink traversal."""
    org = identifier(org, "CUSTOMER_ID")
    check(isinstance(token, str) and 1 <= len(token) <= 32768 and token.isascii()
          and token.isprintable() and not re.search(r"\s", token), "MSP_ATERA_TOKEN")
    deadline = time.monotonic() + 60
    total_bytes = received = 0
    expected = None
    for page in range(1, MAX_PAGES + 1):
        if page > 1:
            time.sleep(0.2)
        left = deadline - time.monotonic()
        check(left > 0, "API_TIMEOUT")
        path = f"/api/v3/agents/customer/{org}?page={page}&itemsInPage={PAGE_SIZE}"
        blob = fetch(path, token, min(10, left))
        total_bytes += len(blob)
        check(len(blob) <= MAX_PAGE_BYTES and total_bytes <= MAX_API_BYTES, "PAGE_SIZE")
        data = decode_json(blob)
        check(type(data) is dict and type(data.get("items")) is list, "INVALID_PAGE")
        check(type(data.get("page")) is int and data["page"] == page, "PAGE_NUMBER")
        pages, count = data.get("totalPages"), data.get("totalItemCount")
        check(type(pages) is int and type(count) is int and 0 <= pages <= MAX_PAGES
              and 0 <= count <= MAX_PAGES * PAGE_SIZE, "PAGE_TOTALS")
        if expected is None:
            expected = (pages, count)
        check(expected == (pages, count), "CHANGING_TOTALS")
        rows = data["items"]
        check(0 < len(rows) <= PAGE_SIZE and page <= pages, "EMPTY_OR_INVALID_PAGE")
        received += len(rows)
        check(received <= count, "TOTAL_MISMATCH")
        yield from rows
        if page == pages:
            check(not data.get("nextLink") and received == count, "TOTAL_MISMATCH")
            return
    raise InventoryError("PAGE_LIMIT")


def exclusion(row):
    os_name, os_type, device = (text(row.get(k)).lower() for k in ("OS", "OSType", "DeviceType"))
    info = " ".join((os_name, os_type, device))
    if "server" in info or "domain controller" in info or os_type in ("dc", "domaincontroller"):
        return "servers"
    other = re.search(r"\b(?:linux|ubuntu|centos|debian|mac(?:os)?|os x|android|ios|unix|fedora|red hat)\b", info)
    windows = re.search(r"\bwindows\b", info)
    check(not (other and windows), "CONFLICTING_PLATFORM")
    if other:
        return "other_os"
    # Unknown class, e.g. 'Windows' without an edition or a workstation marker,
    # cannot be treated as evidence of a workstation.
    workstation = re.search(r"\b(?:work\s*station|laptop|desktop|notebook)\b", info)
    client_os = re.search(r"\bwindows\s+(?:11|10|8(?:\.1)?|7|vista|xp)\b", os_name)
    check(windows and (workstation or client_os), "UNKNOWN_PLATFORM_OR_CLASS")
    return ""


def vendor_serial(row):
    # Other serials (Office, Windows) can identify a licence rather than hardware.
    serial = text(row.get("VendorSerialNumber"))
    compact = re.sub("[^A-Z0-9]", "", serial.upper())
    if not compact or compact in MISSING or not compact.strip("0"):
        return ""
    # No spreadsheet formula prefixes, no text repair that could change an asset ID.
    check(serial[0] not in "=+-@'＝＋－＠" and serial.isascii(), "UNSAFE_SERIAL")
    return serial


def normalize(rows, org):
    org = identifier(org, "CUSTOMER_ID")
    seen, output, counts = set(), [], Counter()
    for row in rows:
        counts["received"] += 1
        check(counts["received"] <= MAX_ROWS, "ROW_LIMIT")
        check(type(row) is dict, "EXPECTED_OBJECT")
        check(identifier(row.get("CustomerID"), "CUSTOMER_ID") == org, "CUSTOMER_MISMATCH")
        aid = identifier(row.get("AgentID"), "AGENT_ID")
        check(aid not in seen, "DUPLICATE_AGENT_ID")
        seen.add(aid)
        reason = exclusion(row)
        if reason:
            counts[reason] += 1
            continue
        serial = vendor_serial(row)
        if not serial:
            counts["missing_serial"] += 1
        output.append(dict(id=aid, organizationId=org, serialNumber=serial))
    check(output, "NO_WINDOWS_WORKSTATIONS")
    check(len(output) > counts["missing_serial"], "NO_USABLE_HARDWARE_SERIAL")
    counts["included"] = len(output)
    counts["duplicate_serial_groups"] = sum(
        1 for n in Counter(item["serialNumber"].upper() for item in output if item["serialNumber"]).values()
        if n > 1)
    return output, counts


def demo_rows():
    for index, value in enumerate(("ABC-01", "ABC-02", "ABC-04", "ABC-07", None), 1):
        yield dict(CustomerID=42, AgentID=index, OSType="Work Station",
                   OS="Microsoft Windows 11 Pro", VendorSerialNumber=value)
    yield dict(CustomerID=42, AgentID=6, OS="Microsoft Windows Server 2022")
    yield dict(CustomerID=42, AgentID=7, OS="Linux")


def save(path, rows):
    if path.suffix.lower() == ".json":
        payload = json.dumps(rows, separators=(",", ":"), ensure_ascii=False) + "\n"
    else:
        stream = io.StringIO(newline="")
        writer = csv.DictWriter(stream, fieldnames=OUTPUT_FIELDS)
        writer.writeheader()
        writer.writerows(rows)
        payload = stream.getvalue()
    data = payload.encode("utf-8")
    check(len(data) <= MAX_INPUT, "OUTPUT_SIZE")
    # Publish a complete file exclusively, without replacing an earlier result.
    import tempfile
    temp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with temp:
            temp.write(data)
            temp.flush()
            os.fsync(temp.fileno())
        os.link(temp.name, path)
    finally:
        os.unlink(temp.name)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--demo", action="store_true", help="Synthetic customer 42, offline")
    mode.add_argument("--input", type=Path, help="Local Atera CSV or complete JSON, offline")
    mode.add_argument("--api", action="store_true", help="Opt in to Atera read-only API for one customer")
    cli.add_argument("--org", help="Atera CustomerID, required outside the demo")
    cli.add_argument("--out", type=Path, required=True, help="New .csv or .json in a private directory")
    args = cli.parse_args(argv)
    try:
        path = args.out
        check(path.suffix.lower() in (".csv", ".json"), "OUTPUT_FORMAT")
        check(path.parent.is_dir() and not path.exists() and not path.is_symlink(), "OUTPUT_PATH")
        if args.demo:
            check(args.org in (None, "42"), "DEMO_CUSTOMER_42")
            org, rows = "42", demo_rows()
        else:
            org = identifier(args.org, "CUSTOMER_ID")
            rows = api_rows(org, os.environ.get("MSP_ATERA_TOKEN")) if args.api else load_file(args.input)
        output, counts = normalize(rows, org)
        save(path, output)
        print(json.dumps(dict(mode="demo" if args.demo else "api" if args.api else "offline", **counts)))
        return 0
    except InventoryError as exc:
        print("Atera:", exc, file=sys.stderr)
    except (OSError, ValueError, csv.Error, http.client.HTTPException):
        print("Atera: FILE_OR_NETWORK_ERROR", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
