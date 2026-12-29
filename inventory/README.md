# Windows inventory checks for one MSP customer

[Italiano](#italiano) · [NinjaOne and HaloPSA](HALO.md) · [Atera input](ATERA.md)

This command compares NinjaOne or a normalized Atera export with Intune, an agreed list of covered assets, or both. Its purpose is to explain exceptions to a technician. It performs no deployment, remediation, billing or changes to customer records. A shared serial alone does not establish compliance, ownership, warranty or recent activity.

NinjaOne already [discovers Intune devices](https://www.ninjaone.com/docs/integrations/getting-started-microsoft-intune-integration/), including deduplication between selected groups. This separate comparison keeps both sides of the inventory, flags ambiguous serials and can include a third list supplied by the customer. [Intune cleanup rules](https://learn.microsoft.com/en-us/intune/governance/configure-cleanup-rules) can hide inactive records. Confirm the scope and snapshot date before drawing conclusions.

## Run locally

Use Python 3.10+ and the standard library. Run in this folder. All examples below use synthetic files without contacting a network service. Use a new output directory for each run.

```powershell
python -B -X utf8 coverage_check.py --demo --out demo-en
python -B -X utf8 coverage_check.py --ninja sample/ninja.json --org 42 --contract sample/contract.csv --out example-contract
python -B -X utf8 coverage_check.py --ninja sample/ninja.json --org 42 --intune sample/intune.csv --tenant 11111111-2222-4333-8444-555555555555 --out example-intune
python -B -X utf8 -m unittest test_coverage_check
```

With a normalized Atera export use `--atera path.csv` in place of `--ninja path.json`. Where an organization has multiple customer scopes, split it before running. Never concatenate multiple customers.

The bundled demo includes 9 NinjaOne rows, 6 Intune rows and 6 assets in the example agreement. Two serials have exactly one record in each source. Six exceptions need review, including a placeholder serial, a duplicate, a device in the agreement only and one seen in both inventories but absent from the agreement.

## Files and matching

Use a complete UTF-8 CSV with a header (comma or semicolon, optional BOM) or a JSON array of records. A Microsoft Graph object with a complete `value` array is accepted. An unfinished Graph page is refused. When converting spreadsheet data, preserve leading zeroes as text.

| File | Required fields | What counts |
|---|---|---|
| NinjaOne | `id`, `organizationId`, `nodeClass`, `approvalStatus`, `system.serialNumber` or `serialNumber` | `WINDOWS_WORKSTATION` and `APPROVED`. A BIOS serial is a fallback. Conflicting serials are set aside. |
| Atera | `id`, `organizationId`, `serialNumber` | Windows workstations preselected by the Atera adapter. Use its customer ID as `--org`. |
| Intune | `id`, `operatingSystem`, `serialNumber`, `tenantId` when available | Windows only. Check customer and enrollment scope, including any non-workstations. |
| Agreed customer list | `assetId`, `organizationId`, `serialNumber` | One row per Windows PC confirmed in scope. Use the same organization identifier as the RMM. A count on an invoice cannot replace this list. |

An export without the organization or tenant column requires `--attest-exports` after a human has verified the customer. The flag never overrides conflicting or empty scope fields. A native Graph dump generally has no tenant ID column. The operator must verify that the supplied RMM organization corresponds to the authorized Entra tenant. The program cannot infer that mapping.

Identifier comparison ignores case and surrounding spaces, preserving punctuation and zeroes. It never uses IP addresses, names or users as identity keys. An unrecognized manufacturer placeholder can still produce a false match. Check serial quality manually, especially for virtual machines.

## Results

- `summary.txt` provides the English or Italian interpretation. `summary.json` contains aggregate counts, stable keys, mode and the UTC run time. It does not record snapshot dates.
- `exceptions.csv` contains serials and source IDs. The issue codes `unseen_*` indicate absence among usable records. `duplicate_*` indicates more than one ID in a source. `missing_serial_*` and `conflicting_serials_*` identify rows that could not be matched. Multiple issues can occur in one row. The total is a count of exceptions, not a device count.
- An empty or unusable source, inconsistent scope, repeated ID, incomplete paging or existing output directory stops the run. Exit 0 means the comparison ran, including any exceptions. Exit 2 means no result should be used. Schedulers must check exit status and read `summary.json` only after successful completion. Manually check the file totals against each vendor before use.
- Files and API pages are capped at 16 MiB per object. A source may have at most 50,000 rows and an API connection may return at most 1,000 pages. There are no automatic retries.
- Keep inputs and results in private folders with appropriate filesystem access controls. CSV formula-like values are prefixed with a single quote. Avoid sharing the exceptions file outside the authorized team. No raw API responses, credentials or user details are saved.

## Optional read-only API mode

**Status** · Live authentication and customer inventories have not been tested. The API path has been tested with simulated requests only. File mode does not read credentials. Use the optional API mode only with administrator authorization. Verify vendor region, license and permissions before connecting.

1. For a dedicated NinjaOne application use the [client credentials flow](https://app.ninjaone.com/apidocs-beta/authorization/flows/client-credentials-flow) and [Monitoring only](https://www.ninjaone.com/docs/application-programming-interface-api/oauth-token-configuration/). Inject `MSP_NINJA_CLIENT_ID` and `MSP_NINJA_CLIENT_SECRET` from the process environment. Check the [NinjaOne instance](https://www.ninjaone.com/docs/getting-started/users-and-permissions/ninjaone-platform-connecting-to-endpoints-as-an-end-user/) first. The fixed host options are `eu`, `app`, `us2`, `oc` on ninjarmm.com. The app can potentially read multiple organizations. Limit its authorized scope where possible. The [device filter](https://app.ninjaone.com/apidocs-beta/core-resources/articles/devices/device-filters) is applied in the request and every organization ID is checked before use.
2. For optional Intune access use a dedicated single-tenant app, the [Microsoft OAuth application flow](https://learn.microsoft.com/en-us/graph/auth-v2-service) and only the [DeviceManagementManagedDevices.Read.All application permission](https://learn.microsoft.com/en-us/graph/api/intune-devices-manageddevice-list?view=graph-rest-1.0), with admin consent and a licensed Intune tenant. Supply `MSP_GRAPH_CLIENT_ID` and `MSP_GRAPH_CLIENT_SECRET` in the process environment. The Graph `.default` scope uses permissions already granted, so review them carefully. Only Microsoft public cloud is supported.
3. For NinjaOne plus the local list use `--api --region eu --org ORG_ID --contract FILE.csv --out NEW_DIR`. For NinjaOne plus Intune replace `--contract FILE.csv` with `--tenant TENANT_UUID` or supply both. Replace the region, IDs and paths with authorized values. Never put secrets in command arguments, files under version control or support requests.
4. Only OAuth token exchanges use POST. Inventory access uses GET on [NinjaOne devices-detailed](https://app.ninjaone.com/apidocs-beta/core-resources/operations/getDevicesDetailed) with the last node ID as the next cursor and on Microsoft Graph managedDevices using [nextLink pagination](https://learn.microsoft.com/en-us/graph/paging). Continuations are restricted to the same Graph host and resource. Redirects are rejected. A failure stops the comparison. No credential cache, outbound report, tracking or AI API is used.

## Italiano

Il confronto riguarda un solo cliente e i PC Windows. Serve a trovare differenze tra gli elenchi e a ricontrollare il lavoro di sincronizzazione. Le funzioni native di discovery e installazione in NinjaOne restano separate. La prova locale usa dati inventati e Python 3.10 o successivo, senza librerie da installare.

```powershell
python -B -X utf8 coverage_check.py --demo --lang it --out demo-it
python -B -X utf8 coverage_check.py --ninja sample/ninja.json --org 42 --contract sample/contract.csv --lang it --out contratto-it
python -B -X utf8 coverage_check.py --ninja sample/ninja.json --org 42 --intune sample/intune.csv --tenant 11111111-2222-4333-8444-555555555555 --lang it --out intune-it
python -B -X utf8 -m unittest test_coverage_check
```

- Per Atera sostituisci `--ninja sample/ninja.json` con `--atera export.csv` preparato dall’adattatore. Per il confronto con HaloPSA segui [la guida specifica](HALO.md). Ogni esecuzione richiede una nuova cartella privata.
- Usa file CSV UTF-8 con intestazioni identiche agli esempi nella cartella `sample`, separati da virgola o punto e virgola. Puoi usare anche array JSON. L’elenco contrattuale deve contenere i singoli PC che il cliente ha confermato, con un identificativo per ciascun bene.
- Verifica che il codice organizzazione e il tenant si riferiscano allo stesso cliente e che le date degli export siano confrontabili. Solo se l’export non include queste colonne puoi usare `--attest-exports` dopo aver controllato manualmente il perimetro. I codici in conflitto bloccano sempre il confronto.
- Per NinjaOne il controllo include solo le workstation Windows approvate. Per Intune include i record Windows. Un PC ritirato o una voce che Intune ha nascosto possono spiegare una differenza. L’identità è basata sul seriale, senza rimuovere zeri o trattini. Controlla i valori generici dei produttori.
- La demo completa produce due gruppi con una corrispondenza univoca in ogni fonte e sei eccezioni. In `exceptions.csv` trovi gli ID e i seriali. `unseen` indica una voce assente fra quelle utilizzabili in una fonte. `duplicate` indica più ID per lo stesso seriale. `missing_serial` e `conflicting_serials` richiedono un controllo dei dati anagrafici. Il file è riservato. Il riepilogo aggregato è in `summary.txt` e `summary.json`.
- Codice di uscita 0 se il confronto è terminato, anche in presenza di eccezioni. Con codice 2 scarta il risultato. Dati assenti, ID ripetuti, clienti diversi o paginazione incompleta bloccano l’esecuzione. Ogni file o pagina API ha un limite di 16 MiB, ogni fonte di 50.000 righe e ogni API di 1.000 pagine.
- L’accesso API è facoltativo e testato solo con simulazioni. I passaggi e le variabili sono nella sezione precedente. Solo dopo l’autorizzazione dell’amministratore usa un’app dedicata NinjaOne con permesso Monitoring e, per Intune, un’app a singolo tenant con il solo permesso applicativo DeviceManagementManagedDevices.Read.All. I segreti vanno forniti tramite l’ambiente del processo. Gli unici POST servono per ottenere token OAuth. Gli inventari sono richiesti in lettura. Nessuna modifica remota, spedizione di report o chiamata a modelli AI.
