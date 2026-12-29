# MSP Automations

[Italiano](README.it.md) · [Interactive demo](https://mspincloud.com/?lang=en#zabbix-halo) · [Download ZIP](https://github.com/francescogruner/msp-automations/releases/latest/download/msp-automations.zip) · [Set up MCP](agent_tools/README.md)

**Keep the Zabbix API on your private network.** A local worker polls one host group and sends selected ticket changes to HaloPSA Cloud over outbound HTTPS. Credentials stay with the operator. Incident details stay out of the AI tools.

I’m Francesco Gruner. I’ve built this type of integration for MSP operations. This is an independent, open-source pilot tested with synthetic data. You can try it without an account, API key, Python package install or AI subscription.

[![Simulated Zabbix alert and HaloPSA ticket, with a choice of four events](docs/zabbix-halo.png)](https://mspincloud.com/?lang=en#zabbix-halo)

## Try it in a minute

Download and extract the ZIP. Open `demo.html` in a browser and choose **Missing**. A missing event cannot prove recovery, so the ticket stays open. For a second example, open `inventory/coverage.html` to compare sample inventories locally.

For the actual processing logic, run these offline commands from the repository root with Python 3.11 or newer. The inventory demo uses a new output directory.

```sh
python -B -m zabbix_halo --demo
python -B -m zabbix_halo.assets --demo
python -B inventory/halo_check.py --demo --out review-demo
python -B -m seats --demo
python -B -m agent_tools --preview
```

| Workflow | What the example shows | Scope |
| --- | --- | --- |
| [Zabbix → HaloPSA](zabbix_halo/README.md) | One new ticket, one existing link, one confirmed recovery, one event to check | Optional write mode with a persistent SQLite ledger. Start in a sandbox. |
| [Host mapping](zabbix_halo/README.md#optional-asset-coverage-check) | Which hosts have missing or duplicate asset links | Zabbix host IDs compared locally with a Halo CSV. No asset writes. |
| [NinjaOne × HaloPSA](inventory/HALO.md) | 9 devices, 7 assets, 5 unique pairs, 7 exceptions | Compare exports. One row can have multiple issues. |
| [Atera](inventory/ATERA.md), [NinjaOne and Intune](inventory/README.md) | Check coverage against managed devices or a contract list | Exports and optional read-only API adapters |
| [Microsoft 365](seats/README.md) | One SKU shows 12 enabled, 10 contracted and 9 assigned | Graph snapshot or optional read-only request, with a contract CSV. A discrepancy needs review. |
| [Local MCP](agent_tools/README.md) | Ask what needs a technician’s attention | Three read-only tools for aggregates from approved reports |

## Ask your AI assistant

Configure a compatible local stdio client using [the example settings](agent_tools/README.md). Try this prompt in demo mode.

> Prepare a shift handover using the three MSP report tools. Label the data source. Put unresolved monitoring issues first, then inventory exceptions and licence discrepancies. For each item give the next check and who should do it.

The optional [review skill](skills/msp-review/SKILL.md) provides the interpretation rules. The MCP server cannot connect to tenants or change tickets. Your AI provider can receive the summaries your client forwards.

## Pilot boundaries

- The browser is a simulation. The Python demos run real comparison and decision logic with fixtures. API behavior was tested using simulated responses. Live customer compatibility, authentication, rate limits and workflow side effects still need validation in your environment.
- Check [Halo’s native Zabbix option](https://www.usehalo.com/integrations/zabbix-integration) first. Use the bridge when local control of polling, correlation or data selection matters. No managed relay, ERP connector or two-way asset sync is included.
- Protect report files and the ledger. Read [the deployment checklist](zabbix_halo/README.md#configure-a-sandbox) before enabling writes. See [security and reporting](SECURITY.md) for safe issue handling.

## Test locally

```sh
python -B run_tests.py
```

## Need setup or ongoing support?

[Request an integration from Francesco Gruner at MSP In Cloud](https://mspincloud.com/?lang=en#zabbix-halo). Describe the two systems, the result you need and the approximate number of hosts. We can scope a sandbox test, client and field mapping, rollout and maintenance. Keep secrets and customer records out of the request.

[Apache 2.0](LICENSE) · Independent project by Francesco Gruner. Product names belong to their respective owners.
