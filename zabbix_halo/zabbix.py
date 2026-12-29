"""Read-only, single-group Zabbix source for the local HaloPSA bridge."""

import http.client
import json
import re
import ssl
from urllib.parse import urlsplit


_LIMIT = 500
_MAX_BYTES = 2 * 1024 * 1024
_TIMEOUT = 15
_READ_METHODS = ("hostgroup.get", "host.get", "problem.get", "event.get")


class ZabbixError(RuntimeError):
    """Safe to display. No server text, event names or credentials."""


def _id(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{0,18}", value):
        raise ZabbixError("Expected a positive decimal Zabbix ID.")
    if int(value) > 2**63 - 1:
        raise ZabbixError("Zabbix ID out of range.")
    return value


def _index(rows: object, key: str, limit: int) -> dict[str, dict]:
    if not isinstance(rows, list) or len(rows) > limit:
        raise ZabbixError("Invalid or oversized Zabbix result.")
    result = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ZabbixError("Malformed Zabbix result.")
        ident = _id(row.get(key))
        if ident in result:
            raise ZabbixError("Duplicate Zabbix ID.")
        result[ident] = row
    return result


def _unique_object(pairs: list) -> dict:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ZabbixError("Duplicate JSON field in Zabbix reply.")
    return obj


def _number(value: object) -> int:
    if type(value) not in (str, int) or str(value) not in ("0", "1", "2", "3", "4", "5"):
        raise ZabbixError("Unexpected Zabbix event field.")
    return int(value)


class Zabbix:
    """Poll one Zabbix host group. Use a separate instance per source."""

    def __init__(self, url: str, token: str, group_id: str):
        self._group = _id(group_id)
        if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9._~-]{1,512}", token):
            raise ZabbixError("Invalid Zabbix API token format.")
        try:
            if not isinstance(url, str) or not re.fullmatch(r"[!-~]{1,2048}", url):
                raise ValueError
            endpoint = urlsplit(url)
            if (endpoint.scheme != "https" or not endpoint.hostname
                    or not re.fullmatch(r"(?:[A-Za-z0-9.-]+|\[[0-9a-fA-F:.]+\])(?::[0-9]{1,5})?",
                                        endpoint.netloc)
                    or endpoint.port == 0
                    or any(char in url for char in "?#\\")
                    or not re.fullmatch(r"/(?:[A-Za-z0-9_~.-]+/)*api_jsonrpc\.php", endpoint.path)
                    or {"..", "."}.intersection(endpoint.path.split("/"))):
                raise ValueError
            self._host = endpoint.hostname
            self._port = endpoint.port or 443
            self._path = endpoint.path
        except ValueError:
            raise ZabbixError("Expected the full HTTPS Zabbix api_jsonrpc.php URL.") from None
        self._token = token
        self._request_id = 0

    def _rpc(self, method: str, **params):
        if method not in _READ_METHODS:
            raise ZabbixError("Unsupported Zabbix API method.")
        self._request_id += 1
        rpc_id = self._request_id
        body = json.dumps({"jsonrpc": "2.0", "id": rpc_id, "method": method, "params": params})
        headers = {"Authorization": "Bearer " + self._token, "Content-Type": "application/json"}
        try:
            # Direct connection. Never follow a redirect with the bearer header.
            conn = http.client.HTTPSConnection(self._host, self._port, timeout=_TIMEOUT,
                                               context=ssl.create_default_context())
            try:
                conn.request("POST", self._path, body=body, headers=headers)
                response = conn.getresponse()
                if response.status != 200:
                    raise ZabbixError("Zabbix did not return HTTP 200.")
                length = response.getheader("Content-Length")
                if length is not None and (not re.fullmatch(r"[0-9]{1,10}", length)
                                           or int(length) > _MAX_BYTES or response.chunked):
                    raise ZabbixError("Invalid or oversized Zabbix response length.")
                raw = response.read(_MAX_BYTES + 1)
                if len(raw) > _MAX_BYTES or (length is not None and len(raw) != int(length)):
                    raise ZabbixError("Oversized or incomplete Zabbix reply.")
            finally:
                conn.close()
            reply = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object)
        except (OSError, http.client.HTTPException, ValueError, RecursionError):
            raise ZabbixError("Zabbix transport or JSON decoding failed.") from None
        if (not isinstance(reply, dict) or reply.get("jsonrpc") != "2.0"
                or type(reply.get("id")) is not int or reply["id"] != rpc_id
                or "error" in reply or "result" not in reply):
            raise ZabbixError("Zabbix returned a JSON-RPC error or an invalid envelope.")
        return reply["result"]

    def _check_group(self) -> None:
        # Only the preflight reads beyond the requested group, and only two IDs.
        groups = self._rpc("hostgroup.get", output=["groupid"], limit=2)
        if groups != [{"groupid": self._group}]:
            raise ZabbixError("The token must see only the configured Zabbix host group.")

    def _snapshot(self, method: str, key: str, **filters) -> set[str]:
        rows = self._rpc(method, **filters, output=[key], limit=_LIMIT + 1)
        ids = set(_index(rows, key, _LIMIT))
        total = self._rpc(method, **filters, countOutput=True)
        if type(total) not in (str, int) or str(total) != str(len(ids)):
            raise ZabbixError("Zabbix count changed or the list is incomplete.")
        return ids

    def host_ids(self) -> list[str]:
        """Return all visible host IDs in the configured group, sorted numerically."""
        self._check_group()
        return sorted(self._snapshot("host.get", "hostid", groupids=[self._group]), key=int)

    def events(self, tracked: list[str]) -> list[dict]:
        """Return verified opens and recoveries. Missing IDs have unknown state."""
        if not isinstance(tracked, list) or len(tracked) > _LIMIT:
            raise ZabbixError("Expected at most 500 tracked Zabbix event IDs.")
        known = {_id(item) for item in tracked}
        self._check_group()
        scope = {"groupids": [self._group], "source": 0, "object": 0}
        opened = self._snapshot("problem.get", "eventid", **scope, recent=False)
        requested = opened | known
        if not requested:
            return []
        rows = self._rpc("event.get", **scope, eventids=sorted(requested), value=1,
                         output=["eventid", "source", "object", "value", "r_eventid", "severity", "name"],
                         selectHosts=["hostid"], limit=len(requested) + 1)
        events = _index(rows, "eventid", len(requested))
        if not opened <= events.keys() <= requested:
            raise ZabbixError("Missing open or unexpected Zabbix event.")

        results = []
        hosts = set()
        for ident, row in events.items():
            if (_number(row.get("source")), _number(row.get("object")), _number(row.get("value"))) != (0, 0, 1):
                raise ZabbixError("Expected an original trigger problem event.")
            recovery = row.get("r_eventid")
            if recovery == "0":
                if ident not in opened:
                    continue
                state = "open"
            else:
                if _id(recovery) in requested:
                    raise ZabbixError("Ambiguous recovery event ID.")
                # Recovery between problem.get and event.get supersedes the earlier snapshot.
                if ident not in known:
                    continue
                state = "resolved"

            event_hosts = _index(row.get("hosts"), "hostid", 1)
            if len(event_hosts) != 1:
                raise ZabbixError("Expected one host per Zabbix event.")
            hosts.update(event_hosts)
            name = row.get("name")
            if (not isinstance(name, str) or len(name) > 2048 or not name.strip()
                    or re.search(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff]", name)):
                raise ZabbixError("Invalid Zabbix event title.")
            results.append({"id": ident, "state": state,
                            "severity": _number(row.get("severity")), "title": name.strip()})

        if hosts:
            members = self._rpc("host.get", groupids=[self._group], hostids=sorted(hosts),
                                output=["hostid"], limit=len(hosts) + 1)
            if _index(members, "hostid", len(hosts)).keys() != hosts:
                raise ZabbixError("Zabbix host membership could not be verified.")
        return sorted(results, key=lambda event: int(event["id"]))
