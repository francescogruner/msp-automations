# On-premises Zabbix → HaloPSA Cloud

[Italiano](README.it.md) · [Reader details](ZABBIX.md) · [Try four cases](https://mspincloud.com/?lang=en#zabbix-halo)

I’ve implemented this kind of outbound integration before. This independent pilot uses new code and simulated responses. Verify it against your own sandbox before letting it change tickets. No inbound port, external relay or AI model is involved.

**Francesco Gruner · [MSP In Cloud](https://mspincloud.com/?lang=en#zabbix-halo)**

## Decide whether you need a bridge

Start with [Halo’s Zabbix integration](https://www.usehalo.com/integrations/zabbix-integration) if webhooks already handle your alert workflow. For an asset import or ERP connector, confirm where the API requests originate. Running a schedule locally does not establish where its network traffic originates.

Use this pilot for a single source, one host group and one Halo client when outbound control and local correlation matter. It polls unresolved problems. A short incident that begins and ends between polls can be missed. Do not run a second ticket integration for the same events.

```text
Private network                        Public cloud
Zabbix HTTPS API  ← local worker  →    HaloPSA tenant over HTTPS
                         ↕
                   SQLite ledger
```

The worker initiates both connections. Halo receives a short source alias, event ID, severity, fixed text, client ID, ticket type and status. Ticket changes send only the target ticket ID and configured recovery status. No hostnames, raw event titles, logs, internal URLs or Zabbix tokens are included in ticket fields. Halo credentials travel only to your configured Halo origin. Local SQLite stores scope, event and ticket IDs and phase. Protect state and backups like customer data.

## Try it offline

From the repository root with Python 3.11+ run the following.

```sh
python -B -m zabbix_halo --demo
python -B -m zabbix_halo.assets --demo
python -B -m unittest zabbix_halo.test_bridge zabbix_halo.test_zabbix
```

| Event | Decision | Evidence |
| --- | --- | --- |
| 701 | create | New event at or above the configured severity |
| 702 | unchanged | Existing link to ticket 4202 |
| 703 | resolve | Original event has a confirmed recovery |
| 704 | review | Disappearance alone cannot prove recovery |

The synthetic destination runs in memory. In a real preview, `resolve` proposes a ticket status, not proof of closure. The selected status can route the ticket to a recovery queue for human review.

## Configure a sandbox

1. Assign an operator and a dedicated private state directory on the worker. Use local disk, restrictive permissions and one scheduler with overlapping runs disabled. Back up the entire ledger with the worker stopped. Never share credentials, a process or state across customers.
2. Follow [the source requirements](ZABBIX.md). Use a dedicated read-only Zabbix account with visibility restricted to the configured group. Check maintenance and suppression policies. This version sees all visible trigger problems, including suppressed ones. Use a dedicated group or keep it in preview if that is unsuitable.
3. Check your tenant documentation for the [Halo client credentials flow](https://api.usehalo.com/reference/get_new-endpoint), ticket fields, workflow and mandatory fields. Use a separate restricted application and agent with read, create and status-change rights only where necessary. Test in an isolated client with email, paging and billing automations disabled. The adapter assumes authentication and API share an HTTPS origin. It uses `POST /auth/token`, `POST /api/Tickets` with a single-item array and `GET /api/Tickets/{id}` for verification. A separate authentication host, additional mandatory fields or action-only status transitions require adaptation. See [ticket request examples](https://github.com/WYRE-AI/msp-claude-plugins/blob/main/msp-claude-plugins/halopsa/halopsa/skills/api-patterns/references/api.md).
4. Supply settings through a trusted process environment. Inject secrets from your own secret store. Keep them out of source, logs, chat, shell history and MCP. Leave TLS verification enabled and trust your internal CA in the worker's OS. Restrict outbound access to the intended hosts.

| Variable | Meaning |
| --- | --- |
| `ZABBIX_URL` | Full internal HTTPS endpoint ending in `/api_jsonrpc.php` |
| `ZABBIX_GROUP_ID` | Dedicated host group ID |
| `ZABBIX_TOKEN` | Read-only token for preview, inspect, apply or asset comparison |
| `HALO_URL` | Tenant origin only, e.g. `https://desk.example` |
| `HALO_CLIENT_ID` | Numeric Halo customer ID, separate from the OAuth application ID |
| `HALO_TICKET_TYPE_ID` | Dedicated monitoring ticket type |
| `HALO_INITIAL_STATUS_ID` | Status of a newly created automated ticket |
| `HALO_RECOVERED_STATUS_ID` | Different status for a confirmed recovery |
| `BRIDGE_SOURCE` | Unique neutral alias, 1–24 lowercase letters, digits or hyphens |
| `BRIDGE_MIN_SEVERITY` | 0–5, default 4. A lower-severity recovery still counts. |
| `HALO_APP_ID`, `HALO_APP_SECRET`, `HALO_SCOPE` | Application credentials and explicit allowed scope for apply and confirm only |

Choose the right mapping before initialization. All settings except secrets and Halo OAuth application details are bound to the ledger. A mistyped client ID cannot be detected from Zabbix. Validate the first ticket in the sandbox.

## Pilot procedure

Substitute an absolute local path for the sample below. Initialize once per new scope. Preserve the same file across restarts.

```sh
python -B -m zabbix_halo --init    --state /private/sandbox.sqlite
python -B -m zabbix_halo --preview --state /private/sandbox.sqlite
python -B -m zabbix_halo --inspect --state /private/sandbox.sqlite
```

Preview and inspect read Zabbix and local state without authenticating to Halo. Preview prints counts. Inspect includes local IDs for exceptions and planned writes. Preview does not validate Halo permissions. A fresh poll runs on apply, so its counts can differ. The pilot refuses a batch over 10 changes or more than 500 active links. It never silently splits a batch.

**Only after a sandbox review**, run the explicit write operation once. This can create tickets and trigger your Halo workflows.

```sh
python -B -m zabbix_halo --apply --state /private/sandbox.sqlite
```

Verify one synthetic incident, a repeated poll, a recovery and a manually reassigned ticket. Confirm the client, type, status, label, notification policy and egress logs. Capture results before enabling scheduling. Each invocation runs once. Exit 0 means the run completed, 2 can indicate a completed apply with review items or a CLI usage error. On any nonzero exit check the local output. Failure can occur after earlier writes succeeded. An API read followed by a write is not an atomic server transaction. Keep a person in charge of conflicts.

## Interrupted requests

A committed local intent precedes each write. An uncertain outcome stays pending and will not be posted again automatically. The adapter checks ticket ID, client, type, exact correlation label and status before a recovery. Changes by an operator can stop automation.

Stop the scheduler, keep a backup and list pending operations locally. Verify the event in Halo using the label, for example `[ZBX a1 #701] Monitoring alert`. Confirm a unique matching ticket only after inspecting its history.

```sh
python -B -m zabbix_halo --pending --state /private/sandbox.sqlite
python -B -m zabbix_halo --confirm 701 4201 --state /private/sandbox.sqlite
```

Confirm authenticates, reads the ticket and updates only the ledger. After confirming an initial status, a subsequent apply can still process the recovery. If no ticket can be proven, pause and reconcile the record manually with your Halo administrator. Do not clear the state to force a retry. Restore missing state from a verified backup and reconcile later writes first. Keep resolved IDs for as long as replay is possible and retire the ledger under your retention policy.

## Optional asset coverage check

For a single Halo client, prepare a complete UTF-8 CSV using one stable Zabbix host ID custom field. Use exactly these headers in order. Only the third column can be empty.

```csv
client_id,asset_id,zabbix_host_id
17,101,1
17,102,3
17,103,3
17,104,4
17,105,
```

```sh
python -B -m zabbix_halo.assets --halo-csv /private/assets.csv
```

Requires the three Zabbix settings and `HALO_CLIENT_ID`. Compares up to 500 host IDs (including disabled hosts) and 5,000 exported assets, 2 MiB maximum. Review missing hosts, duplicate links, unknown hosts and unmapped assets locally. Some categories can overlap. A missing ID can be a permissions issue. No asset sync, ERP writes or automatic deletions are implemented.
