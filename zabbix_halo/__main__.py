"""Run once from a locally controlled scheduler. JSON on stdout is aggregate only."""

import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path

from .bridge import Stop, confirm, database, demo, event_id, execute, plan
from .halo import Halo
from .zabbix import Zabbix, ZabbixError


def required(key):
    value = os.getenv(key, "")
    if not value:
        raise Stop("Missing " + key)
    return value


def environment():
    halo = Halo(required("HALO_URL"), os.getenv("HALO_APP_ID"), os.getenv("HALO_APP_SECRET"),
                os.getenv("HALO_SCOPE"), int(event_id(required("HALO_CLIENT_ID"))),
                int(event_id(required("HALO_TICKET_TYPE_ID"))),
                int(event_id(required("HALO_INITIAL_STATUS_ID"))),
                int(event_id(required("HALO_RECOVERED_STATUS_ID"))), required("BRIDGE_SOURCE"))
    url, group = required("ZABBIX_URL"), event_id(required("ZABBIX_GROUP_ID"))
    floor = os.getenv("BRIDGE_MIN_SEVERITY", "4")
    if floor not in list("012345"):
        raise Stop("BRIDGE_MIN_SEVERITY must be 0 to 5.")
    binding = [url, group, halo.host, halo.source, halo.client,
               halo.kind, halo.initial, halo.recovered, floor]
    return halo, binding


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    for name in ("demo", "init", "preview", "inspect", "apply", "pending"):
        mode.add_argument("--" + name, action="store_true")
    mode.add_argument("--confirm", nargs=2, metavar=("EVENT", "TICKET"))
    parser.add_argument("--state", type=Path)
    args = parser.parse_args()
    if args.demo:
        if args.state:
            parser.error("--demo never uses a state file")
        return demo()
    if not args.state:
        parser.error("--state with an absolute ledger path is required")
    halo, binding = environment()
    if args.init:
        Zabbix(binding[0], "format-check", binding[1])
    db = database(args.state, binding, init=args.init, readonly=args.preview or args.pending or args.inspect)
    try:
        if args.init:
            return dict(initialized=True)
        if args.pending:
            return dict(pending=[dict(event_id=e, ticket_id=t, phase=p) for e, t, p in
                                 db.execute("SELECT event,ticket,phase FROM links "
                                            "WHERE phase IN ('creating','recovering')")])
        if args.confirm:
            confirm(db, halo, args.confirm[0], int(event_id(args.confirm[1])))
            return dict(confirmed=True)
        source = Zabbix(binding[0], required("ZABBIX_TOKEN"), binding[1])
        changes = plan(db, source, int(binding[-1]))
        if args.inspect:
            return dict(local_review=[dict(decision=a, event_id=e, ticket_id=t)
                                      for a, e, t, _ in changes if a != "unchanged"])
        return execute(db, halo, changes, "apply" if args.apply else "preview")
    finally:
        db.close()


if __name__ == "__main__":
    try:
        result = run()
    except (Stop, ZabbixError) as error:
        sys.exit(f"{error} Inspect the ledger and Halo before retrying any write.")
    except (ValueError, sqlite3.Error, OSError):
        sys.exit("Check configuration, file permissions and pending operations locally.")
    print(json.dumps(result, sort_keys=True))
    if result.get("mode") == "apply" and result["summary"]["review"]:
        sys.exit(2)
