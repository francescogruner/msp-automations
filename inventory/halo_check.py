#!/usr/bin/env python3
"""Offline review of one NinjaOne organization against one HaloPSA client export."""

import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from coverage_check import (
    CheckError, DEMO, MAX_BYTES, MAX_ROWS, in_scope, load_export, normalize,
    org_id, parse_json, require, safe_cell, scalar, serial_for,
)


def load_json(path, cap=MAX_BYTES):
    with path.open("rb") as stream:
        blob = stream.read(cap + 1)
    require(len(blob) <= cap, "INPUT_SIZE")
    return parse_json(blob)


def key_path(key):
    if isinstance(key, str):
        key = [key]
    require(isinstance(key, list) and 1 <= len(key) <= 8 and
            all(isinstance(s, str) and scalar(s) for s in key), "MAP_PATH")
    return tuple(key)


def read_at(obj, key):
    for part in key_path(key):
        require(isinstance(obj, dict) and part in obj, "MAP_FIELD_MISSING")
        obj = obj[part]
    return obj


def validate_map(config):
    required = {"id", "client", "serial"}
    columns = required | {"name", "type"}
    require(isinstance(config, dict) and required <= set(config)
            and set(config) <= columns | {"classes", "rows"}, "MAP_FIELDS")
    keys = [key_path(config[k]) for k in columns if k in config]
    require(len(keys) == len(set(keys)), "MAP_REUSED_COLUMN")
    if "rows" in config:
        key_path(config["rows"])
    classes = config.get("classes", {})
    require(isinstance(classes, dict) and bool(classes) == ("type" in config), "TYPE_MAP")
    for label, code in classes.items():
        require(label and scalar(label) == label and isinstance(code, str)
                and code and scalar(code) == code and code.isupper(), "TYPE_MAP")


def halo_rows(path, config):
    if "rows" in config:
        require(path.suffix.lower() == ".json", "ROWS_NEED_JSON")
        rows = read_at(load_json(path), config["rows"])
        require(isinstance(rows, list), "EXPECTED_ROWS")
        yield from rows
    else:
        yield from load_export(path)


def project(row, source, scope, config):
    require(isinstance(row, dict), "ROW_FORMAT")
    if source == "ninja":
        skipped = in_scope("ninja", row, scope, None, False, False)
        key = scalar(row.get("id"))
        serial, problem = serial_for("ninja", row) if not skipped else ("", "")
        name = scalar(row.get("systemName")) if "name" in config else ""
        kind = scalar(row.get("nodeClass")).upper()
    else:
        require(org_id(read_at(row, config["client"])) == scope, "HALO_CLIENT_MISMATCH")
        skipped = ""
        key = scalar(read_at(row, config["id"]))
        serial = normalize(read_at(row, config["serial"]))
        problem = "" if serial else "missing_serial"
        name = scalar(read_at(row, config["name"])) if "name" in config else ""
        kind = scalar(read_at(row, config["type"])) if "type" in config else ""
    require(key and "|" not in key, "INVALID_RECORD_ID")
    return skipped, problem, serial, {"id": key, "name": name, "type": kind}


def attribute_issues(ninja, halo, config, checks):
    labels = []
    if "name" in config:
        for side, record in (("ninja", ninja), ("halo", halo)):
            if not record["name"]:
                labels.append("missing_name_" + side)
        if ninja["name"] and halo["name"]:
            checks["names_compared"] += 1
            if ninja["name"].casefold() != halo["name"].casefold():
                labels.append("name_mismatch")
    if "type" in config:
        kind = halo["type"]
        if not kind:
            labels.append("missing_type_halo")
        elif kind not in config["classes"]:
            labels.append("unmapped_type_halo")
        else:
            checks["types_compared"] += 1
            if config["classes"][kind] != ninja["type"]:
                labels.append("type_mismatch")
    return labels


def reconcile(ninja_rows, assets, org, client, config, labels=False):
    validate_map(config)
    groups = defaultdict(lambda: {"ninja": [], "halo": []})
    errors = []
    counts = {}
    checks = Counter()
    for source, rows, scope in (("ninja", ninja_rows, org_id(org)),
                                ("halo", assets, org_id(client))):
        stats = Counter()
        seen = set()
        for row in rows:
            stats["received"] += 1
            require(stats["received"] <= MAX_ROWS, "ROW_LIMIT")
            skipped, problem, serial, fields = project(row, source, scope, config)
            require(fields["id"] not in seen, "REPEATED_RECORD_ID")
            seen.add(fields["id"])
            if skipped:
                stats[skipped] += 1
                continue
            stats["included"] += 1
            if problem:
                stats[problem] += 1
                errors.append({"issue": problem + "_" + source, source + "_ids": fields["id"]})
                continue
            stats["identified"] += 1
            groups[serial][source].append(fields)
        require(stats["identified"], "NO_USABLE_ROWS_" + source.upper())
        counts[source] = dict(stats)
    matched = 0
    for serial, sides in sorted(groups.items()):
        problems = []
        detail = {"serial": serial}
        for source, entries in sides.items():
            detail[source + "_ids"] = "|".join(r["id"] for r in entries)
            if not entries:
                problems.append("unseen_" + source)
            elif len(entries) > 1:
                problems.append("duplicate_" + source)
        if not problems:
            matched += 1
            n, h = sides["ninja"][0], sides["halo"][0]
            problems = attribute_issues(n, h, config, checks)
            for column in ("name", "type"):
                if labels and column in config:
                    detail["ninja_" + column] = n[column]
                    detail["halo_" + column] = h[column]
        if problems:
            detail["issue"] = "|".join(problems)
            errors.append(detail)
    summary = {
        "sources": counts, "identified_groups": len(groups), "unique_pairs": matched,
        "names_requested": "name" in config, "types_requested": "type" in config,
        "names_compared": checks["names_compared"], "types_compared": checks["types_compared"],
        "exceptions": len(errors),
        "issues": dict(sorted(Counter(issue for row in errors
                                      for issue in row["issue"].split("|")).items())),
    }
    return summary, errors


def render(s):
    it = s["language"] == "it"
    def t(a, b):
        return a if it else b
    title = t("NinjaOne e HaloPSA · verifica dei beni", "NinjaOne and HaloPSA · asset review")
    source = (t("Dati fittizi", "Synthetic data") if s["mode"] == "demo"
              else t("Esportazioni locali", "Local exports"))
    lines = [title, source + " · " + s["checked_at_utc"], ""]
    for key, name in (("ninja", "NinjaOne"), ("halo", "HaloPSA")):
        v = s["sources"][key]
        lines.append(f'{name} · {v["included"]}/{v["received"]} '
                     + t("righe incluse", "rows included"))
    lines.append(t("Seriali presenti una volta in ogni fonte", "Serials found once on both sides")
                 + f' · {s["unique_pairs"]}')
    for column, subject in (("names", t("Nomi confrontati", "Names compared")),
                            ("types", t("Tipi confrontati", "Types compared"))):
        value = (str(s[column + "_compared"]) if s[column + "_requested"]
                 else t("controllo escluso", "check disabled"))
        lines.append(subject + " · " + value)
    lines += [t("Eccezioni da verificare", "Exceptions to review") + f' · {s["exceptions"]}', "",
              t("Le coppie univoche possono avere nomi o tipi diversi. Verifica le righe in "
                "exceptions.csv. Gli inventari da soli non dimostrano la copertura del contratto.",
                "Unique pairs can still have name or type discrepancies. Review exceptions.csv. "
                "Inventories alone do not prove contract coverage.")]
    return "\n".join(lines) + "\n"


def write(folder, summary, errors, message):
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    headers = ["issue", "serial", "ninja_ids", "halo_ids"]
    if summary["show_labels"]:
        headers.extend(("ninja_name", "halo_name", "ninja_type", "halo_type"))
    with (folder / "exceptions.csv").open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=headers, quoting=csv.QUOTE_ALL)
        writer.writeheader()
        for row in errors:
            writer.writerow({k: safe_cell(v) for k, v in row.items()})
    with (folder / "summary.txt").open("x", encoding="utf8") as stream:
        stream.write(message)
    with (folder / "summary.json").open("x", encoding="utf8") as stream:
        json.dump(summary, stream, indent=2)
        stream.write("\n")


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--demo", action="store_true", help="Bundled synthetic inventory")
    cli.add_argument("--ninja", type=Path, help="NinjaOne CSV or JSON file")
    cli.add_argument("--org", help="NinjaOne organization ID")
    cli.add_argument("--halo", type=Path, help="Single-client HaloPSA CSV or JSON file")
    cli.add_argument("--halo-client", help="HaloPSA client ID as present in this export")
    cli.add_argument("--map", type=Path, help="JSON with field mappings selected by the operator")
    cli.add_argument("--show-labels", action="store_true", help="Write names/types for unique discrepancies")
    cli.add_argument("--lang", choices=["it", "en"], default="en")
    cli.add_argument("--out", type=Path, required=True, help="New, private output folder")
    args = cli.parse_args(argv)
    try:
        require(not args.out.exists() and not args.out.is_symlink(), "OUTPUT_EXISTS")
        fields = (args.ninja, args.org, args.halo, args.halo_client, args.map)
        if args.demo:
            require(all(v is None for v in fields), "DEMO_ARGS")
            args.ninja, args.org = DEMO / "ninja-halo.csv", "42"
            args.halo, args.halo_client = DEMO / "halo.csv", "17"
            args.map = DEMO / "halo-map.json"
        else:
            require(all(fields), "EXPORT_ARGS")
        config = load_json(args.map, 65536)
        summary, errors = reconcile(load_export(args.ninja), halo_rows(args.halo, config),
                                    args.org, args.halo_client, config, args.show_labels)
        summary.update(mode="demo" if args.demo else "exports", language=args.lang,
                       checked_at_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                       show_labels=args.show_labels)
        message = render(summary)
        write(args.out, summary, errors, message)
        print(message, end="")
        return 0
    except (CheckError, OSError, ValueError, csv.Error) as exc:
        code = str(exc) if isinstance(exc, CheckError) else type(exc).__name__
        label = "Confronto interrotto" if args.lang == "it" else "Check stopped"
        print(f"{label} [{code}]", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
