"""Compare host IDs against an approved, single-client Halo asset export locally."""

import argparse
import csv
import json
import os
import sys
from pathlib import Path

from .bridge import Stop, event_id
from .zabbix import Zabbix, ZabbixError

COLUMNS = ["client_id", "asset_id", "zabbix_host_id"]


def compare(hosts, rows, client):
    expected = event_id(client)
    actual = {event_id(host) for host in hosts}
    if not 0 < len(actual) == len(hosts) <= 500:
        raise Stop("Expected 1 to 500 distinct Zabbix hosts.")
    assets, mapped = set(), {}
    for row in rows:
        if set(row) != set(COLUMNS) or row["client_id"] != expected:
            raise Stop("Invalid export or unexpected client ID.")
        asset = event_id(row["asset_id"])
        if asset in assets or len(assets) >= 5000:
            raise Stop("Duplicate asset ID or more than 5,000 assets.")
        assets.add(asset)
        host = row["zabbix_host_id"]
        if host != "":
            mapped.setdefault(event_id(host), []).append(asset)
    if not assets:
        raise Stop("Check the empty asset export.")
    linked = {h for h in actual if len(mapped.get(h, [])) == 1}
    missing = actual.difference(mapped)
    duplicates = {host for host in mapped if len(mapped[host]) > 1}
    orphan = mapped.keys() - actual
    return dict(summary=dict(matched=len(linked), hosts_without_asset=len(missing),
                             duplicate_links=len(duplicates), unknown_host=len(orphan),
                             assets_unmapped=len(assets) - sum(map(len, mapped.values()))),
                local_review=dict(hosts_without_asset=sorted(missing),
                                  duplicate_links={k: mapped[k] for k in sorted(duplicates)},
                                  unknown_host=sorted(orphan)))


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--demo", action="store_true")
    group.add_argument("--halo-csv", type=Path)
    args = parser.parse_args()
    if args.demo:
        sample = [["17", "101", "1"], ["17", "102", "3"], ["17", "103", "3"],
                  ["17", "104", "4"], ["17", "105", ""]]
        return compare(["1", "2", "3"], [dict(zip(COLUMNS, line)) for line in sample], "17")
    client = event_id(os.environ["HALO_CLIENT_ID"])
    if not args.halo_csv.is_file() or args.halo_csv.stat().st_size > 2 * 1024 * 1024:
        raise Stop("Expected a regular CSV file up to 2 MiB.")
    with args.halo_csv.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.DictReader(stream, strict=True)
        if rows.fieldnames != COLUMNS:
            raise Stop("Expected client_id,asset_id,zabbix_host_id")
        source = Zabbix(os.environ["ZABBIX_URL"], os.environ["ZABBIX_TOKEN"],
                        os.environ["ZABBIX_GROUP_ID"])
        return compare(source.host_ids(), rows, client)


if __name__ == "__main__":
    try:
        print(json.dumps(run(), sort_keys=True))
    except (Stop, ZabbixError) as error:
        sys.exit(str(error))
    except (KeyError, OSError, csv.Error, ValueError):
        sys.exit("Check environment and the local Halo asset export.")
