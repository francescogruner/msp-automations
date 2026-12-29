# Responsible use and reporting

Do not attach customer exports, ticket contents, state databases, credentials, tenant addresses or unredacted logs to public issues. For a private report, use [MSP In Cloud support](https://app.mspincloud.com/support/contact-us?lang=en) with a brief description, version and a synthetic reproduction. Ask for a private channel before sharing sensitive evidence.

Use separate accounts, tokens, local report directories and state for each customer. Limit read permissions to the intended scope. Protect backups. Run the MCP process without tenant credentials. An AI client may forward the returned counts to its model provider.

The outbound worker's write mode is a pilot. Keep it disabled until the target tenant, status mappings, data flow and notification behavior have passed a sandbox test. Stop scheduling after an uncertain change and reconcile pending records before resuming. See the [operator guide](zabbix_halo/README.md).
