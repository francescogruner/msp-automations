"""Narrow, outbound Halo ticket adapter. No generic API surface."""

import http.client
import json
import re
import ssl
from urllib.parse import urlencode, urlsplit


class Stop(RuntimeError):
    """Fixed diagnostic message, safe for the operator."""


def number(value):
    if type(value) is not int or not 1 <= value <= 2**63 - 1:
        raise Stop("Expected a positive numeric ID.")
    return value


def unique(pairs):
    out = dict(pairs)
    if len(out) != len(pairs):
        raise Stop("Duplicate response key.")
    return out


class Halo:
    def __init__(self, base, app_id, secret, scope, client, kind, initial, recovered, source):
        if not isinstance(base, str) or not re.fullmatch(
                r"https://[A-Za-z0-9][A-Za-z0-9.-]*[A-Za-z0-9]/?", base):
            raise Stop("HALO_URL must be an HTTPS tenant origin without a path.")
        self.host = urlsplit(base).hostname
        if not re.fullmatch(r"[a-z0-9-]{1,24}", source):
            raise Stop("Use an opaque, lowercase source label with at most 24 characters.")
        self.source = source
        self.client = number(client)
        self.kind = number(kind)
        self.initial = number(initial)
        self.recovered = number(recovered)
        if self.initial == self.recovered:
            raise Stop("Set two different ticket status IDs.")
        self.credentials = (app_id, secret, scope)
        self.token = None

    def request(self, method, path, body=None):
        headers = {"Accept": "application/json"}
        if path == "/auth/token":
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        else:
            if not self.token:
                raise Stop("A Halo session is required.")
            headers["Authorization"] = "Bearer " + self.token
            headers["Content-Type"] = "application/json"
        try:
            conn = http.client.HTTPSConnection(self.host, timeout=15, context=ssl.create_default_context())
            try:
                conn.request(method, path, body=body, headers=headers)
                response = conn.getresponse()
                if response.status not in (200, 201):
                    raise Stop("Halo rejected the request. Check the tenant log locally.")
                limit = 2 * 1024 * 1024
                raw = response.read(limit + 1)
                if len(raw) > limit:
                    raise Stop("Halo response too large.")
                return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique)
            finally:
                conn.close()
        except (ValueError, RecursionError, OSError, http.client.HTTPException):
            raise Stop("Could not verify the Halo response.") from None

    def authenticate(self):
        app, secret, scope = self.credentials
        if not all((app, secret, scope)):
            raise Stop("Set the Halo application credentials and explicit scope.")
        body = urlencode(dict(grant_type="client_credentials", client_id=app,
                              client_secret=secret, scope=scope)).encode()
        response = self.request("POST", "/auth/token", body)
        token = response.get("access_token") if isinstance(response, dict) else None
        if not isinstance(token, str) or not re.fullmatch(r"[!-~]{1,16384}", token):
            raise Stop("No valid Halo access token.")
        self.token = token

    def label(self, event):
        return f"[ZBX {self.source} #{event}] Monitoring alert"

    def check(self, event, ticket):
        record = self.request("GET", "/api/Tickets/" + str(number(ticket)))
        if (not isinstance(record, dict) or number(record.get("id")) != ticket
                or number(record.get("client_id")) != self.client
                or number(record.get("tickettype_id")) != self.kind
                or record.get("summary") != self.label(event)):
            raise Stop("Check ticket ownership, type and correlation label manually.")
        status = number(record.get("status_id"))
        if status not in (self.initial, self.recovered):
            raise Stop("Ticket has moved to another workflow step. Review it manually.")
        return status

    def post(self, payload):
        record = self.request("POST", "/api/Tickets", json.dumps([payload]).encode())
        if isinstance(record, list) and len(record) == 1:
            record = record[0]
        if not isinstance(record, dict):
            raise Stop("Unconfirmed ticket response.")
        return number(record.get("id"))

    def create(self, event, severity):
        ticket = self.post(dict(client_id=self.client, tickettype_id=self.kind,
                                summary=self.label(event), status_id=self.initial,
                                details=f"Zabbix severity {severity}/5. Check event {event} locally."))
        if self.check(event, ticket) != self.initial:
            raise Stop("Review the initial ticket status.")
        return ticket

    def resolve(self, event, ticket):
        if self.check(event, ticket) == self.recovered:
            return
        if (self.post(dict(id=ticket, status_id=self.recovered)) != ticket
                or self.check(event, ticket) != self.recovered):
            raise Stop("Could not verify the recovery status.")
