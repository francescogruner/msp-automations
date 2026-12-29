#!/usr/bin/env python3
"""Compare one customer's Windows inventory. Local files by default. Python 3.10+."""

import argparse
import csv
import http.client
import io
import json
import os
import re
import sys
import uuid
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib import error, parse, request

MAX_ROWS = 50_000
MAX_PAGES = 1_000
MAX_BYTES = 16 * 1024 * 1024
NINJA_REGIONS = {k: "https://" + k + ".ninjarmm.com" for k in ("eu", "app", "us2", "oc")}
GRAPH = "https://graph.microsoft.com/v1.0/deviceManagement/managedDevices"
DEMO = Path(__file__).resolve().parent / "sample"
DEMO_TENANT = "11111111-2222-4333-8444-555555555555"


class CheckError(Exception):
    """Only safe, context-free diagnostics may be printed by the CLI."""


def require(condition, code):
    if not condition:
        raise CheckError(code)


def scalar(value):
    if value is None:
        return ""
    require(type(value) in (str, int), "FIELD_TYPE")
    value = str(value).strip()
    require(len(value) <= 256 and not re.search(r"[\x00-\x1f\x7f]", value), "FIELD_FORMAT")
    return value


def tenant_id(value):
    try:
        tenant = uuid.UUID(scalar(value))
    except ValueError:
        raise CheckError("TENANT_UUID") from None
    require(tenant.int != 0, "TENANT_UUID")
    return str(tenant)


def org_id(value):
    value = scalar(value)
    require(re.fullmatch(r"[1-9]\d{0,9}", value, re.ASCII) and int(value) <= 2147483647,
            "ORGANIZATION_ID")
    return value


def unique_object(items):
    result = {}
    for key, value in items:
        require(key not in result, "DUPLICATE_FIELD")
        result[key] = value
    return result


def decode(data):
    require(len(data) <= MAX_BYTES, "INPUT_SIZE")
    return data.decode("utf-8-sig")


def parse_json(blob):
    try:
        return json.loads(decode(blob), object_pairs_hook=unique_object)
    except (ValueError, RecursionError):
        raise CheckError("INVALID_JSON") from None


def load_export(path):
    with path.open("rb") as f:
        blob = f.read(MAX_BYTES + 1)
    if path.suffix.lower() == ".json":
        data = parse_json(blob)
        if isinstance(data, dict):
            require(not data.get("@odata.nextLink"), "PARTIAL_EXPORT")
            # A complete Microsoft Graph response or a JSON array is supported.
            data = data.get("value")
        require(isinstance(data, list), "EXPECTED_ROWS")
        yield from data
    elif path.suffix.lower() == ".csv":
        data = decode(blob)
        head = data.partition("\n")[0]
        delimiter = ";" if head.count(";") > head.count(",") else ","
        reader = csv.DictReader(io.StringIO(data, newline=""), delimiter=delimiter, strict=True)
        headers = reader.fieldnames or []
        require(headers and all(headers) and len(headers) == len(set(headers)), "CSV_HEADERS")
        for row in reader:
            require(None not in row and None not in row.values(), "CSV_WIDTH")
            yield row
    else:
        raise CheckError("EXPECTED_CSV_OR_JSON")


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise CheckError("HTTP_REDIRECT")


def fetch(url, *, token=None, form=None):
    """The only POST is the OAuth token exchange. Never print HTTP response bodies."""
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    data = parse.urlencode(form).encode("ascii") if form is not None else None
    req = request.Request(url, data=data, headers=headers)
    try:
        with request.build_opener(NoRedirect()).open(req, timeout=25) as response:
            require(response.status == 200, "HTTP_STATUS")
            return parse_json(response.read(MAX_BYTES + 1))
    except error.HTTPError as exc:
        exc.close()
        raise CheckError(f"HTTP_{exc.code}") from None
    except (OSError, ValueError, http.client.HTTPException):
        raise CheckError("NETWORK") from None


def app_token(endpoint, scope, client_id, secret, transport):
    data = transport(endpoint, form={
        "grant_type": "client_credentials", "scope": scope,
        "client_id": client_id, "client_secret": secret,
    })
    require(isinstance(data, dict) and str(data.get("token_type")).lower() == "bearer",
            "TOKEN_TYPE")
    value = data.get("access_token")
    require(isinstance(value, str) and value.isascii() and value.isprintable()
            and 0 < len(value) <= 32768 and not re.search(r"\s", value), "TOKEN_FORMAT")
    if scope == "monitoring" and "scope" in data:
        require(data["scope"] == scope, "NINJA_SCOPE")
    return value


def ninja_rows(base, org, token, transport=fetch):
    """NinjaOne uses the last node ID as the next page cursor."""
    require(base in NINJA_REGIONS.values(), "NINJA_REGION")
    after = 0
    for _ in range(MAX_PAGES):
        params = {"df": "org = " + org_id(org), "pageSize": 100}
        if after:
            params["after"] = after
        rows = transport(base + "/v2/devices-detailed?" + parse.urlencode(params), token=token)
        require(isinstance(rows, list), "NINJA_PAGE")
        if not rows:
            return
        for row in rows:
            require(isinstance(row, dict), "NINJA_ROW")
            require(org_id(row.get("organizationId")) == org, "ORGANIZATION_MISMATCH")
            current = row.get("id")
            require(type(current) is int and current > after, "NINJA_PAGE_ORDER")
            after = current
            yield row
    raise CheckError("TOO_MANY_PAGES")


def graph_rows(token, transport=fetch):
    url = GRAPH + "?$select=id,serialNumber,operatingSystem"
    seen = set()
    for _ in range(MAX_PAGES):
        # Keep the complete continuation, including opaque skip tokens. Never
        # forward the bearer token to another host or another API resource.
        require(isinstance(url, str) and url.startswith(GRAPH + "?") and url.isascii()
                and len(url) <= 32768 and not re.search(r"[\x00-\x20\x7f#\\]", url),
                "GRAPH_NEXT_LINK")
        require(url not in seen, "GRAPH_LOOP")
        seen.add(url)
        page = transport(url, token=token)
        require(isinstance(page, dict) and isinstance(page.get("value"), list), "GRAPH_PAGE")
        yield from page["value"]
        if "@odata.nextLink" not in page:
            return
        url = page["@odata.nextLink"]
    raise CheckError("TOO_MANY_PAGES")


def api_sources(org, tenant, region, transport=fetch):
    """Explicit API mode. Application secrets never come from CLI arguments."""
    variables = ["MSP_NINJA_CLIENT_ID", "MSP_NINJA_CLIENT_SECRET"]
    if tenant:
        tenant = tenant_id(tenant)
        variables.extend(("MSP_GRAPH_CLIENT_ID", "MSP_GRAPH_CLIENT_SECRET"))
    require(all(os.environ.get(k) for k in variables), "OAUTH_CONFIGURATION")
    org = org_id(org)
    base = NINJA_REGIONS[region]
    ninja = app_token(base + "/oauth/token", "monitoring", os.environ[variables[0]],
                      os.environ[variables[1]], transport)
    result = {"ninja": ninja_rows(base, org, ninja, transport)}
    if tenant:
        graph_url = "https://login.microsoftonline.com/" + tenant + "/oauth2/v2.0/token"
        graph = app_token(graph_url, "https://graph.microsoft.com/.default",
                          os.environ[variables[2]], os.environ[variables[3]], transport)
        result["intune"] = graph_rows(graph, transport)
    return result


PLACEHOLDERS = {"NA", "NONE", "NULL", "UNKNOWN", "NOTAVAILABLE", "NOTSPECIFIED",
                "TOBEFILLEDBYOEM", "DEFAULTSTRING", "SYSTEMSERIALNUMBER", "NOSERIAL",
                "NOSERIALNUMBER", "NOTAPPLICABLE", "SERIALNUMBER", "OEM"}


def normalize(value):
    serial = scalar(value).upper()
    compact = re.sub("[^A-Z0-9]", "", serial)
    if not compact or compact in PLACEHOLDERS or not compact.strip("0"):
        return ""
    return serial


def serial_for(source, row):
    system = row.get("system") if source == "ninja" else None
    if system is None:
        system = {}
    require(isinstance(system, dict), "NINJA_SYSTEM")
    serials = {normalize(row.get("serialNumber"))}
    if source == "ninja":
        serials.update(normalize(v) for v in (
            system.get("serialNumber"), system.get("biosSerialNumber"),
            row.get("system.serialNumber"), row.get("system.biosSerialNumber"),
            row.get("biosSerialNumber")))
    serials.discard("")
    if len(serials) > 1:
        return "", "conflicting_serials"
    if not serials:
        return "", "missing_serial"
    return serials.pop(), ""


def in_scope(source, row, org, tenant, attested, live):
    if "organizationId" in row:
        require(org_id(row["organizationId"]) == org, "ORGANIZATION_MISMATCH")
    elif source != "intune":
        require(attested and not live, "MISSING_ORGANIZATION")
    if "tenantId" in row:
        require(tenant_id(row["tenantId"]) == tenant, "TENANT_MISMATCH")
    elif source == "intune":
        require(live or attested, "MISSING_TENANT")
    if source == "ninja":
        kind = scalar(row.get("nodeClass")).upper()
        require(kind, "MISSING_NODE_CLASS")
        if kind != "WINDOWS_WORKSTATION":
            return "other_node_class"
        status = scalar(row.get("approvalStatus")).upper()
        require(status in ("PENDING", "STAGED", "APPROVED", "DECOMMISSIONED"),
                "APPROVAL_STATUS")
        if status != "APPROVED":
            return "not_approved"
    if source == "intune":
        platform = scalar(row.get("operatingSystem")).upper()
        require(platform, "MISSING_PLATFORM")
        if platform != "WINDOWS":
            return "other_os"
    return ""


def compare(sources, org, tenant, *, attested=False, live=False):
    """Count distinct serial groups. No pairing by name, address or user."""
    org = org_id(org)
    tenant = tenant_id(tenant) if tenant else None
    require(len(set(sources) & {"ninja", "atera"}) == 1 and
            set(sources) <= {"ninja", "atera", "intune", "contract"} and
            len(sources) >= 2, "SOURCE_SET")
    require(("intune" in sources) == bool(tenant), "TENANT_REQUIRED_FOR_INTUNE_ONLY")
    groups = defaultdict(lambda: defaultdict(list))
    counts = {}
    errors = []
    for source, rows in sources.items():
        seen = set()
        stats = Counter()
        for row in rows:
            stats["received"] += 1
            require(stats["received"] <= MAX_ROWS, "ROW_LIMIT")
            require(isinstance(row, dict), "ROW_FORMAT")
            skipped = in_scope(source, row, org, tenant, attested, live and source != "contract")
            key = scalar(row.get("assetId" if source == "contract" else "id"))
            require(key and "|" not in key and key not in seen, "MISSING_OR_REPEATED_RECORD_ID")
            seen.add(key)
            if skipped:
                stats[skipped] += 1
                continue
            stats["included"] += 1
            serial, problem = serial_for(source, row)
            if problem:
                stats[problem] += 1
                errors.append({"issue": problem + "_" + source, "serial": "",
                               source + "_ids": key})
            else:
                stats["identified"] += 1
                groups[serial][source].append(key)
        # Empty and unidentifiable datasets may indicate wrong filters or permissions.
        require(stats["identified"], "NO_USABLE_ROWS_" + source.upper())
        counts[source] = dict(stats)
    matched = 0
    for serial, records in sorted(groups.items()):
        duplicate = [name for name in sources if len(records[name]) > 1]
        missing = [name for name in sources if not records[name]]
        if not duplicate and not missing:
            matched += 1
            continue
        labels = ["duplicate_" + s for s in duplicate] + ["unseen_" + s for s in missing]
        # One row per exception group. IDs (never names or users) identify source records.
        errors.append({"issue": "|".join(labels), "serial": serial,
                       **{source + "_ids": "|".join(records[source]) for source in sources}})
    return {
        "sources": counts, "matched_groups": matched,
        "identified_groups": len(groups), "exceptions": len(errors),
        "issues": dict(sorted(Counter(issue for row in errors
                                      for issue in row["issue"].split("|")).items())),
    }, errors


def render(summary, lang):
    labels = {
        "it": (
            "Confronto degli inventari Windows",
            "Gruppi con un solo riferimento in ogni fonte",
            "Gruppi con seriale utilizzabile",
            "Eccezioni da verificare",
            "righe incluse su", "ricevute", "con seriale utilizzabile",
            "Ogni seriale ambiguo o assente richiede una verifica. Una differenza tra "
            "gli elenchi non prova né una scopertura né un problema di sicurezza.",
            "Dati fittizi", "Esportazioni locali", "Lettura API",
            "Dettagli in exceptions.csv. Conserva il file in un percorso protetto.",
        ),
        "en": (
            "Windows inventory comparison",
            "Groups with one record in every source",
            "Groups with a usable serial",
            "Exceptions to review",
            "included out of", "received", "with a usable serial",
            "Check ambiguous or missing identifiers. A discrepancy alone does not "
            "establish a coverage gap or security issue.",
            "Synthetic data", "Local exports", "API read",
            "See exceptions.csv. Keep it in a protected location.",
        ),
    }[lang]
    lines = [labels[0], labels[{"demo": 8, "exports": 9, "api": 10}[summary["mode"]]]
             + " · " + summary["checked_at_utc"], ""]
    names = {"ninja": "NinjaOne", "atera": "Atera", "intune": "Intune",
             "contract": "Contratto" if lang == "it" else "Contract"}
    for source, stats in summary["sources"].items():
        lines.append(f'{names[source]} · {stats["included"]} {labels[4]} '
                     f'{stats["received"]} {labels[5]}, {stats["identified"]} {labels[6]}')
    lines += ["", f'{labels[1]} · {summary["matched_groups"]}',
              f'{labels[2]} · {summary["identified_groups"]}',
              f'{labels[3]} · {summary["exceptions"]}', "", labels[7], labels[11]]
    return "\n".join(lines) + "\n"


def safe_cell(value):
    # Avoid formula evaluation when a technician opens the CSV in a spreadsheet.
    if value.lstrip().startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠")):
        return "'" + value
    return value


def write_report(folder, summary, errors, message):
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    fields = ["issue", "serial"] + [s + "_ids" for s in summary["sources"]]
    # The final JSON serves as the success marker for local schedulers.
    with (folder / "exceptions.csv").open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, quoting=csv.QUOTE_ALL)
        writer.writeheader()
        for row in errors:
            writer.writerow({k: safe_cell(v) for k, v in row.items()})
    with (folder / "summary.txt").open("x", encoding="utf-8") as stream:
        stream.write(message)
    with (folder / "summary.json").open("x", encoding="utf-8") as stream:
        json.dump(summary, stream, indent=2)
        stream.write("\n")


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--demo", action="store_true", help="Bundled synthetic data, offline")
    mode.add_argument("--api", action="store_true", help="Read NinjaOne API. Add --tenant to read Intune too")
    mode.add_argument("--ninja", type=Path, help="NinjaOne CSV or JSON file, offline")
    mode.add_argument("--atera", type=Path, help="Normalized Windows export from atera_adapter.py")
    cli.add_argument("--intune", type=Path, help="Intune CSV or JSON file, offline")
    cli.add_argument("--contract", type=Path, help="Optional contracted Windows assets CSV or JSON")
    cli.add_argument("--region", choices=NINJA_REGIONS, help="Required for API mode")
    cli.add_argument("--org", help="NinjaOne organization ID or Atera customer ID")
    cli.add_argument("--tenant", help="Microsoft Entra tenant UUID")
    cli.add_argument("--attest-exports", action="store_true",
                     help="I checked customer scope for exported rows without a tenant or org ID")
    cli.add_argument("--lang", choices=["it", "en"], default="en")
    cli.add_argument("--out", type=Path, required=True, help="New, private output directory")
    args = cli.parse_args(argv)
    try:
        require(not args.out.exists() and not args.out.is_symlink(), "OUTPUT_EXISTS")
        if args.demo:
            require(not any((args.org, args.tenant, args.intune, args.contract,
                             args.region, args.attest_exports)), "DEMO_ARGS")
            args.org, args.tenant = "42", DEMO_TENANT
            args.ninja = DEMO / "ninja.json"
            args.intune = DEMO / "intune.csv"
            args.contract = DEMO / "contract.csv"
        org = org_id(args.org)
        tenant = tenant_id(args.tenant) if args.tenant is not None else None
        if args.api:
            require(args.region and (tenant or args.contract) and not args.intune
                    and not args.attest_exports, "API_ARGS")
            sources = api_sources(org, tenant, args.region)
        else:
            require((args.intune or args.contract) and not args.region
                    and bool(args.intune) == bool(tenant), "EXPORT_ARGS")
            sources = ({"ninja": load_export(args.ninja)} if args.ninja
                       else {"atera": load_export(args.atera)})
            if args.intune:
                sources["intune"] = load_export(args.intune)
        if args.contract:
            sources["contract"] = load_export(args.contract)
        summary, exceptions = compare(sources, org, tenant,
                                      attested=args.attest_exports, live=args.api)
        summary.update(
            mode="demo" if args.demo else ("api" if args.api else "exports"),
            checked_at_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            language=args.lang, export_scope_attested=args.attest_exports,
        )
        message = render(summary, args.lang)
        write_report(args.out, summary, exceptions, message)
        print(message, end="")
        return 0
    except (CheckError, OSError, ValueError, csv.Error) as exc:
        # Never include credentials, source records or addresses in diagnostics.
        code = str(exc) if isinstance(exc, CheckError) else type(exc).__name__
        label = "Confronto interrotto" if args.lang == "it" else "Check stopped"
        print(f"{label} [{code}]", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
