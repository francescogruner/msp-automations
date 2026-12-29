"""Command-line entry point for the Microsoft 365 seat comparison."""

import argparse
import json
import sys
from pathlib import Path

from .reconcile import SeatError, check_period, guid, parse_contracts, parse_skus, read_file, reconcile

FIXTURES = Path(__file__).parent / "fixtures"
DEMO_ORG = "11111111-1111-4111-8111-111111111111"
DEMO_PERIOD = "2026-01"


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # Never echo arbitrary input such as a token mistakenly supplied as a flag.
        raise SeatError("Invalid arguments. See python -B -m seats --help.")


def run(argv=None):
    parser = Parser(description="Compare contracted and enabled Microsoft 365 units. JSON to stdout.",
                    allow_abbrev=False)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--demo", action="store_true", help="Run the synthetic offline example.")
    source.add_argument("--graph", type=Path, help="Complete subscribedSkus JSON export.")
    source.add_argument("--live", action="store_true", help="Read Graph with M365_GRAPH_TOKEN after tenant check.")
    parser.add_argument("--organization-id", help="Expected Microsoft Entra tenant GUID.")
    parser.add_argument("--period", help="Snapshot month YYYY-MM. Live reads require the current UTC month.")
    parser.add_argument("--contracts", type=Path, help="CSV for a single tenant and month.")
    args = parser.parse_args(argv)
    if args.demo:
        if any(value is not None for value in (args.contracts, args.organization_id, args.period)):
            raise SeatError("Use --demo on its own.")
        mode = "demo"
        args.organization_id, args.period = DEMO_ORG, DEMO_PERIOD
        args.contracts = FIXTURES / "contracts.csv"
        args.graph = FIXTURES / "subscribedSkus.json"
    else:
        if not (args.contracts and args.organization_id and args.period):
            raise SeatError("Supply --contracts, --organization-id and --period.")
        mode = "live" if args.live else "exports"
    tenant = guid(args.organization_id, "organization_id")
    check_period(args.period)
    contracts = parse_contracts(read_file(args.contracts), tenant, args.period)
    if args.live:
        from .graph import live_snapshot
        snapshot = live_snapshot(tenant, args.period)
    else:
        snapshot = read_file(args.graph)
    skus = parse_skus(snapshot, tenant, args.period)
    return reconcile(mode, tenant, args.period, contracts, skus)


def main(argv=None):
    try:
        report = run(argv)
    except SeatError as error:
        print(f"seats: {error}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
