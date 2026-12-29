# Microsoft 365 seat reconciliation

Compare one organization's contracted units with a Microsoft Graph snapshot for one month. The tool reports SKU-level differences for review. It never assigns licenses, creates invoices, calculates charges, or reads user records.

## Try the offline demo

Run from the repository root with Python 3.11 or newer. Only the standard library is needed.

```sh
python -B -m seats --demo
python -B -m unittest seats.test_seats -v
```

The demo has four fictional SKUs. One matches, one differs, and each input has one SKU absent from the other. On `DEMO_PLUS`, 12 enabled units minus 10 contracted gives **+2**. The 9 assignments are shown separately. Review the agreement, effective dates and subscription changes before acting on the difference.

## Compare a saved export

This example uses the same [contract CSV](fixtures/contracts.csv) and [Graph JSON](fixtures/subscribedSkus.json) as the demo.

```sh
python -B -m seats --graph seats/fixtures/subscribedSkus.json --contracts seats/fixtures/contracts.csv --organization-id 11111111-1111-4111-8111-111111111111 --period 2026-01
```

1. Prepare one UTF-8 CSV using the exact header below. Include at least one row and a single total per SKU. Use the same nonzero tenant GUID and calendar month on every line. Supply whole, nonnegative counts, including explicit zeros where appropriate.

   ```csv
   organization_id,period,sku_id,contracted
   11111111-1111-4111-8111-111111111111,2026-01,bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb,10
   ```

2. Save the complete JSON response from [Graph v1.0 list subscribedSkus](https://learn.microsoft.com/en-us/graph/api/subscribedsku-list?view=graph-rest-1.0). Use this projection to keep the export small.

   ```http
   GET https://graph.microsoft.com/v1.0/subscribedSkus?$select=skuId,skuPartNumber,appliesTo,prepaidUnits,consumedUnits
   ```

   The root object must contain `value`, an array. Each entry requires `skuId`, `prepaidUnits.enabled` and `consumedUnits`. The two counts accept nonnegative JSON integers through 2,147,483,647. Product labels are optional and limited to 128 ASCII letters, digits, dots, underscores or hyphens, beginning with a letter or digit. Only the listed reporting fields are emitted. Keep account names, personal data and secrets out of the input.

3. Replace the sample paths, tenant and period in the example. **Verify the source tenant and capture date yourself.** A raw SKU export lacks authoritative tenant and period fields. The flags declare its scope and are checked against every CSV row. Optional top-level exporter metadata `organization_id` and `period` are checked when present. The tool never infers the tenant from an account ID or splits a subscription identifier.

Each file or Graph response is limited to 8 MiB. Duplicate GUIDs, duplicate JSON keys, inconsistent counts and outstanding page links stop the comparison. For a [paginated export](https://learn.microsoft.com/en-us/graph/paging), use a trusted exporter to retrieve every page and combine all `value` arrays. A last page alone or an export with stripped continuation metadata can look complete. Verify coverage before running. A complete empty Graph array flags every CSV SKU for review.

## Read the result

Success returns exit code 0 and one JSON object on stdout, including when differences are found. Input or Graph errors return 2 with diagnostics on stderr and no partial report. No output file is created. Keep reports private because they contain tenant and contract information.

The `summary` counts **SKUs** by status. Rows are sorted by canonical SKU GUID. Missing quantities and unavailable deltas are `null`.

| Status | Meaning |
|---|---|
| `matched` | Enabled units equal contracted units. |
| `different` | `enabled_minus_contracted` is positive for a surplus or negative for a shortfall. |
| `missing_contract` | Graph contains the SKU and the supplied CSV has no row for it. |
| `missing_subscription` | Only the CSV lists this SKU. |

[Microsoft's SKU model](https://learn.microsoft.com/en-us/graph/api/resources/subscribedsku?view=graph-rest-1.0) distinguishes assigned units (`consumed`) from [enabled units](https://learn.microsoft.com/en-us/graph/api/resources/licenseunitsdetail?view=graph-rest-1.0). Warning, suspended and locked-out units remain separate. Only `applies_to: User` indicates an assignable SKU. Review company-wide units separately. These snapshots cannot establish product usage, payment, eligibility for cancellation, prorated quantities or historical billing.

## Optional live read

Use only with authorization. Replace `--graph FILE` with `--live`, keep the explicit tenant, and set `--period` to the current **UTC** month for the matching CSV. Provide an existing, short-lived Graph bearer token through the process environment variable `M365_GRAPH_TOKEN` using your secret manager. Supply only the token value. Never pass it on the command line or store it in this repository. Demo and export modes ignore this variable.

The tool only issues HTTPS GET requests to the global Graph host. It checks the [authenticated organization's ID](https://learn.microsoft.com/en-us/graph/api/resources/organization?view=graph-rest-1.0) through `/v1.0/organization?$select=id` before requesting the SKU projection above. A tenant mismatch stops the second request. No redirects, continuation URLs, token refresh, retries, or alternative hosts are supported. If pagination appears, switch to a complete offline export.

For delegated work or school access, Microsoft lists `User.Read` for the [organization ID lookup](https://learn.microsoft.com/en-us/graph/api/organization-list?view=graph-rest-1.0) and `LicenseAssignment.Read.All` for the [SKU lookup](https://learn.microsoft.com/en-us/graph/api/subscribedsku-list?view=graph-rest-1.0). Check supported directory roles for both requests. For application access, `Organization.Read.All` is listed for both. Use the narrowest approved access, or stay offline. Tests use synthetic data and mocked HTTPS. No live tenant has been tested.

## Uso rapido in italiano

Dalla radice del progetto esegui `python -B -m seats --demo`. Per i tuoi file usa il comando della sezione “Compare a saved export”, sostituendo i percorsi, il GUID del tenant e il mese. Verifica prima che l'esportazione sia completa e riferita a quel tenant e a quel mese.

Il riepilogo conta i prodotti. Per ogni SKU lo scarto è dato dalle licenze abilitate meno le licenze a contratto. Le licenze assegnate sono nella colonna `consumed`. Un valore assente resta `null`. Controlla gli scostamenti prima di decidere come intervenire. Il programma non modifica Microsoft 365 e non determina importi da fatturare.
