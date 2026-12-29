# Read Zabbix problems for one HaloPSA client

The bridge polls a Zabbix 7.0 or later JSON-RPC endpoint over HTTPS. This adapter uses Python 3.11+ and the standard library. It makes outbound read requests only. No incoming webhook or Zabbix action is required.

## Set up the source

1. Choose one dedicated Zabbix host group for one client. Record its numeric ID. Keep hosts, triggers and event names specific to that client. Use single-host triggers. A host shared across clients can expose information even if the group filter matches.
2. Create a dedicated non-administrator account. Grant it read access to that group alone. Enable API access for its role and allow only `hostgroup.get`, `host.get`, `problem.get` and `event.get`. Review inherited group permissions.
3. In **Users → API tokens**, create an expiring token for that account. Store it in the bridge's secret configuration and rotate it before expiry. The token inherits the user's permissions. Keep it out of source control, command lines and logs. See [Zabbix API tokens](https://www.zabbix.com/documentation/7.0/en/manual/web_interface/frontend_sections/users/api_tokens).
4. Set `ZABBIX_URL` to the full endpoint, for example `https://monitor.example/zabbix/api_jsonrpc.php`. Set `ZABBIX_TOKEN` to the secret and `ZABBIX_GROUP_ID` to the decimal group ID. Use the final URL directly. Install your CA in the Python trust store if needed. The web server must forward the [Authorization header](https://www.zabbix.com/documentation/7.0/en/manual/api). The adapter connects directly, checks the certificate and hostname, and rejects redirects, URL credentials, queries and fragments.
5. Test against a dedicated lab group before enabling HaloPSA writes. Open a test problem, poll, save the original event ID, resolve it and poll again with that ID. Verify that only the original ID changes state. Confirm that the token cannot see unrelated groups. Check event names for sensitive data before letting them reach tickets.

## Polling contract

Call `Zabbix(url, token, group_id).events(tracked)`. Pass the list of original problem event IDs with active mappings for that source. Each returned dictionary contains `id` (decimal string), `state` (`open` or `resolved`), `severity` (integer from 0 to 5) and `title` (event name). Treat the title as untrusted text and escape it where rendered. Acknowledged, suppressed and symptom events are eligible. Apply any further routing rules in the bridge.

- [hostgroup.get](https://www.zabbix.com/documentation/7.0/en/manual/api/reference/hostgroup/get) reads at most two visible group IDs for the preflight. The only visible group must match the configuration. Every subsequent query includes that group ID. The adapter checks each returned event's single visible host against [host.get](https://www.zabbix.com/documentation/7.0/en/manual/api/reference/host/get). These checks cannot detect hidden group memberships, past host ownership or other clients mentioned in a title.
- [problem.get](https://www.zabbix.com/documentation/7.0/en/manual/api/reference/problem/get) supplies unresolved trigger event IDs. A second count query checks the snapshot for truncation or changes. [event.get](https://www.zabbix.com/documentation/7.0/en/manual/api/reference/event/get) then checks those IDs and the tracked IDs together. Only an original trigger problem with `value=1` and `r_eventid="0"` in the open snapshot can produce an opening.
- A positive [recovery event ID](https://www.zabbix.com/documentation/7.0/en/manual/api/reference/event/object) on a tracked original confirms resolution, including a recovery during the poll. A new problem that has already recovered by this check is skipped. A tracked event absent from both queries, or absent from the open list without a verified recovery, remains unknown. Preserve its mapping and investigate retention, permissions or host moves. Never infer recovery from absence.
- Polls are separate reads. A problem that starts and ends between polls can be missed. Keep a single poller and durable state per source and client. Retain resolved IDs across restarts, ignore stale openings for those IDs and never reuse a state store with a different endpoint, group or client. The adapter itself is stateless between polls apart from request numbering.

## Compare host IDs with local asset mappings

`Zabbix(url, token, group_id).host_ids()` performs the same group preflight and requests only `hostid` from [host.get](https://www.zabbix.com/documentation/7.0/en/manual/api/reference/host/get). It includes disabled hosts. The result is a numerically sorted list of unique decimal strings. The method checks the group count independently and rejects duplicates, inconsistent counts and inventories above 500 hosts. An empty list means no visible hosts at poll time. Review missing IDs before changing asset mappings because permission changes and group moves can affect visibility.

## Operational limits and checks

Each poll accepts up to 500 tracked IDs and 500 open problems, with a 2 MiB response limit per request and a 15-second socket timeout per blocking operation. IDs must be positive decimal strings within the signed 64-bit range. Event names must contain visible text, fit within 2,048 characters and exclude control characters. A size violation, changed count, missing open event, duplicate row, ambiguous host or malformed response raises `ZabbixError` without returning a partial list. Preserve state, retry a fresh poll and investigate repeated failures. Do not truncate the tracked list.

Run the offline checks from the repository root with `python -B -m unittest zabbix_halo.test_zabbix`. The tests use synthetic responses. They do not establish compatibility with any particular installed Zabbix version or HaloPSA tenant.
