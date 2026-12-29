"""Persist intent before a write. Never replay a write with an unknown outcome."""

import json
import os
import re
import sqlite3

from .halo import Stop, number


def event_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{0,18}", value):
        raise Stop("Invalid event ID.")
    number(int(value))
    return value


def database(path, binding, init=False, readonly=False):
    origin = json.dumps(binding, sort_keys=True)
    if path is None:
        db = sqlite3.connect(":memory:")
        init = True
    else:
        if not path.is_absolute() or path.is_symlink():
            raise Stop("Use an absolute local path for the state file.")
        if init:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        if not path.is_file() or (not init and not path.stat().st_size):
            raise Stop("State not found. Restore it before resuming.")
        mode = "ro" if readonly else "rw"
        db = sqlite3.connect(path.as_uri() + "?mode=" + mode, uri=True, timeout=1)
    db.execute("PRAGMA trusted_schema=OFF")
    if init:
        db.execute("CREATE TABLE scope(binding TEXT NOT NULL)")
        db.execute("""CREATE TABLE links(
            event TEXT PRIMARY KEY NOT NULL, ticket INTEGER UNIQUE, phase TEXT NOT NULL
            CHECK (phase IN ('creating','open','recovering','resolved')),
            CHECK ((ticket IS NULL) = (phase='creating')))""")
        db.execute("INSERT INTO scope VALUES (?)", (origin,))
        db.commit()
    if db.execute("SELECT binding FROM scope").fetchall() != [(origin,)]:
        db.close()
        raise Stop("State belongs to a different source, client or workflow.")
    return db


def plan(db, source, floor):
    # A resolved link stays in the ledger to prevent a late replay.
    known = {event_id(e): (ticket, phase) for e, ticket, phase in db.execute(
        "SELECT event,ticket,phase FROM links WHERE phase!='resolved' LIMIT 501")}
    if len(known) > 500:
        raise Stop("Review active links. Scope is too large.")
    active = [e for e, (_, state) in known.items() if state == "open"]
    rows = source.events(active)
    incoming = {}
    for row in rows:
        event = event_id(row["id"])
        severity = row["severity"]
        if (event in incoming or row["state"] not in ("open", "resolved")
                or type(severity) is not int or severity not in range(6)):
            raise Stop("Invalid event batch.")
        incoming[event] = row
    changes = []
    for event in sorted(incoming.keys() | known.keys(), key=int):
        row = incoming.get(event)
        ticket, phase = known.get(event, (None, None))
        action = "unchanged"
        if phase in ("creating", "recovering") or not row:
            action = "review"
        elif phase == "open":
            if row["state"] == "resolved":
                action = "resolve"
        elif db.execute("SELECT 1 FROM links WHERE event=?", (event,)).fetchone():
            action = "review"
        elif row["state"] == "open" and row["severity"] >= floor:
            action = "create"
        changes.append((action, event, ticket, row["severity"] if row else 0))
    if len(known) + sum(a == "create" for a, *_ in changes) > 500:
        raise Stop("Too many active links. Narrow the group.")
    return changes


def execute(db, destination, changes, mode):
    counts = dict(create=0, resolve=0, unchanged=0, review=0)
    for action, *_ in changes:
        counts[action] += 1
    if mode == "preview" or counts["create"] + counts["resolve"] == 0:
        return dict(mode=mode, summary=counts)
    if mode not in ("demo", "apply") or counts["create"] + counts["resolve"] > 10:
        raise Stop("Pilot allows at most 10 changes. Inspect the preview.")
    destination.authenticate()
    for action, event, ticket, severity in changes:
        if action not in ("create", "resolve"):
            continue
        with db:
            if action == "create":
                db.execute("INSERT INTO links VALUES (?,NULL,'creating')", (event,))
            else:
                changed = db.execute("""UPDATE links SET phase='recovering'
                    WHERE event=? AND ticket=? AND phase='open'""", (event, ticket))
                if changed.rowcount != 1:
                    raise Stop("Concurrent state change.")
        # Leave this in-flight record untouched on network, process or validation failure.
        if action == "create":
            ticket, phase = number(destination.create(event, severity)), "open"
        else:
            destination.resolve(event, ticket)
            phase = "resolved"
        with db:
            done = db.execute("""UPDATE links SET ticket=?,phase=?
                WHERE event=? AND phase=?""", (ticket, phase, event,
                                                "creating" if action == "create" else "recovering"))
            if done.rowcount != 1:
                raise Stop("Concurrent state change. Check the target.")
    return dict(mode=mode, summary=counts)


def confirm(db, destination, event, ticket):
    """Manually reconcile an ambiguous operation using a verified Halo GET only."""
    row = db.execute("SELECT ticket,phase FROM links WHERE event=?", (event_id(event),)).fetchone()
    if row not in [(None, "creating"), (number(ticket), "recovering")]:
        raise Stop("No matching pending write.")
    destination.authenticate()
    status = destination.check(event, ticket)
    phase = "resolved" if status == destination.recovered else "open"
    with db:
        changed = db.execute("UPDATE links SET phase=?,ticket=? WHERE event=? AND phase=?",
                             (phase, ticket, event, row[1]))
        if changed.rowcount != 1:
            raise Stop("Ledger has changed. Check manually.")


def demo():
    class Monitor:
        def events(self, tracked):
            return [dict(id="701", state="open", severity=4),
                    dict(id="702", state="open", severity=5),
                    dict(id="703", state="resolved", severity=1)]

    class Desk:
        def authenticate(self):
            pass

        def create(self, event, severity):
            return 4201

        def resolve(self, event, ticket):
            pass

    db = database(None, {})
    try:
        with db:
            db.executemany("INSERT INTO links VALUES (?,?,'open')",
                           [("702", 4202), ("703", 4203), ("704", 4204)])
        return execute(db, Desk(), plan(db, Monitor(), 3), "demo")
    finally:
        db.close()
