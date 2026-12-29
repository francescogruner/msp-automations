"""Optional, narrowly scoped Graph reader. No OAuth flow or persistent storage."""

import http.client
import os
import re
from datetime import datetime, timezone

from .reconcile import MAX_BYTES, SeatError, collection, guid

HOST = "graph.microsoft.com"
ORGANIZATION = "/v1.0/organization?$select=id"
SKUS = "/v1.0/subscribedSkus?$select=skuId,skuPartNumber,appliesTo,prepaidUnits,consumedUnits"


def _get(path, token):
    if path not in (ORGANIZATION, SKUS):
        raise SeatError("Endpoint outside the Graph allowlist.")
    client = http.client.HTTPSConnection(HOST, timeout=15)
    try:
        client.request("GET", path, headers={"Authorization": "Bearer " + token, "Accept": "application/json"})
        response = client.getresponse()
        if response.status != 200:  # Includes redirects. Never trust a Location header.
            raise SeatError(f"Graph returned HTTP {response.status}. No report generated.")
        data = response.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise SeatError("Graph response exceeds the 8 MiB limit.")
        return data
    except (OSError, http.client.HTTPException):
        raise SeatError("Graph HTTPS request failed. Check connectivity and TLS.") from None
    finally:
        client.close()


def current_period():
    return datetime.now(timezone.utc).strftime("%Y-%m")


def live_snapshot(organization_id, period):
    if period != current_period():
        raise SeatError("Live reads require the current UTC month. Use exports for another period.")
    token = os.environ.get("M365_GRAPH_TOKEN", "")
    if not re.fullmatch(r"[a-zA-Z0-9._~+/-]+=*", token):
        raise SeatError("Live reads require a pre-issued bearer token in M365_GRAPH_TOKEN.")
    organizations = collection(_get(ORGANIZATION, token), "organization")["value"]
    if len(organizations) != 1 or guid(organizations[0].get("id"), "Graph organization") != organization_id:
        raise SeatError("Graph tenant check failed. No SKU data requested.")
    data = _get(SKUS, token)
    if period != current_period():
        raise SeatError("UTC month changed during the read. Check the reporting period.")
    return data
