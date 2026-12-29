# Atera inventory for one MSP customer

[Italiano](#italiano) · [Coverage checker](README.md)

**Pilot.** The offline path and mock HTTP responses have been tested. There has been no live Atera tenant test. The adapter returns a file for the coverage checker. It never writes to Atera or a PSA.

## Run the offline example

Use Python 3.10 or later and run these commands from the extracted folder in a private location. Choose a new output name for every run. The scripts use the Python standard library.

```sh
python -B atera_adapter.py --demo --out example-atera.csv
python -B coverage_check.py --atera example-atera.csv --org 42 --contract sample/contract.csv --out example-review
```

Customer 42 is fictional. Of seven agents, five are Windows workstations. One server and one Linux machine are excluded. The [sample contract](sample/contract.csv) produces three matching serials and five exceptions. Three contracted serials are absent, one extra serial appears in Atera, and one workstation lacks a usable serial. Review these exceptions before drawing conclusions.

## Prepare an export

Provide a complete UTF-8 CSV using commas or semicolons, a JSON array, or a single complete Atera page. Export one customer's agents. If the reporting UI uses translated headers, map them to the keys below after confirming their meaning. This is a mapping contract for this adapter. Header names can vary between export tools.

| Key | Expected data |
|---|---|
| `CustomerID` | Numeric customer ID matching `--org` on every row. |
| `AgentID` | Unique positive integer identifying the agent. |
| `OS` | For example, `Microsoft Windows 11 Pro`. |
| `OSType`, `DeviceType` | Optional classification hints, useful if `OS` says only Windows. |
| `VendorSerialNumber` | Hardware serial as text, preserving leading zeros. Missing serials stay empty. |

```csv
CustomerID,AgentID,OS,OSType,VendorSerialNumber
42,101,Microsoft Windows 11 Pro,Work Station,ABC-01
42,102,Windows 10 Pro,Work Station,ABC-07
```

```sh
python -B atera_adapter.py --input agents.csv --org 42 --out inventory.json
python -B coverage_check.py --atera inventory.json --org 42 --contract sample/contract.csv --out review
```

Only `id`, `organizationId` and `serialNumber` are written. No names, IP addresses, credentials or licence keys are needed. Do not substitute `WindowsSerialNumber` or `OfficeSerialNumber` for the hardware serial. Keep input and output in a restricted local directory and remove them when they are no longer required. Select the same reporting date for the inventory and contract. The adapter cannot determine contract scope or identify retired devices from a count.

## Optional read-only API

Only use this mode for an authorized customer after confirming the applicable API terms and permissions. An Atera administrator can provide an API token restricted to read access to Agents. Use a private secret manager to supply it as the process environment variable `MSP_ATERA_TOKEN`. Keep secrets out of command arguments, configuration files, chats and reports. The adapter never asks for a password.

```sh
python -B atera_adapter.py --api --org 42 --out current-atera.csv
```

Replace 42 with the authorized customer ID. The only request is HTTPS GET to `api.atera.com/api/v3/agents/customer/{customerId}` with a Bearer token and page parameters. The adapter uses numbered pages, checks each customer identifier, ignores redirect targets and does not fall back to an account-wide request. It stops at 100 pages of 50 entries, 4 MiB per response, 64 MiB total, or a 60-second request budget. Offline input is limited to 16 MiB and 50,000 rows. File creation uses a hard link in the destination directory to prevent overwrites. Use a local filesystem with hard-link support.

### When a run stops

- `CHECK_READ_PERMISSION`, `MSP_ATERA_TOKEN` or `RATE_LIMIT` — verify read permission, token validity or vendor limits. Do not increase permissions as a workaround.
- `CUSTOMER_MISMATCH`, `DUPLICATE_AGENT_ID` or `UNKNOWN_PLATFORM_OR_CLASS` — check the export filters, duplicates and device classification. One ambiguous row stops the export.
- `PAGE_TOTALS`, `PARTIAL_EXPORT`, `CHANGING_TOTALS` or `TOTAL_MISMATCH` — use a complete, stable snapshot. The API path assumes an envelope with `page`, `totalPages`, `totalItemCount` and `items`. A different response format requires verification.
- `NO_USABLE_HARDWARE_SERIAL` — obtain hardware identifiers before comparing. If only some serials are missing or duplicated, review the corresponding exceptions in the checker.
- `OUTPUT_PATH` or `FILE_OR_NETWORK_ERROR` — check the local folder, existing files and connection. Failure returns exit code 2. A successful export returns 0 and prints aggregate counts only.

## Italiano

**Pilota per un cliente alla volta.** Puoi confrontare i dispositivi Windows di Atera con la lista dei PC a contratto. Il collaudo ha usato dati inventati e risposte API simulate. Nessuna prova su un account Atera reale.

Con Python 3.10 o successivo, da una cartella privata, prova prima il caso del cliente fittizio 42.

```sh
python -B atera_adapter.py --demo --out prova-atera.csv
python -B coverage_check.py --atera prova-atera.csv --org 42 --contract sample/contract.csv --lang it --out prova-confronto
```

Il risultato atteso è di tre corrispondenze e cinque eccezioni. Tre seriali a contratto mancano dall’inventario, un seriale compare solo in Atera e per un PC manca il dato. Un dispositivo assente può essere stato sostituito o ritirato. Il tecnico verifica il caso prima di prendere decisioni.

Per usare un’esportazione autorizzata, filtra un solo cliente e allinea le date dei due elenchi. Prepara un CSV UTF-8 o JSON completo con le colonne dell’esempio. Usa il seriale hardware `VendorSerialNumber`. Escludi nomi, utenti, chiavi di licenza e dati estranei. Le sole quantità fatturate non permettono di sapere quale PC sia coperto.

```sh
python -B atera_adapter.py --input agenti.csv --org 42 --out inventario.json
python -B coverage_check.py --atera inventario.json --org 42 --contract contratto.csv --lang it --out verifica
```

Il primo comando scrive soltanto ID agente, ID cliente e seriale. Il secondo confronta i PC con il file di contratto preparato secondo la [guida](README.md#italiano). Usa percorsi nuovi e privati a ogni esecuzione. Il volume di destinazione deve consentire collegamenti fisici tra file. In caso di clienti diversi, ID ripetuti, dispositivo ambiguo o dati parziali, la procedura si ferma.

Per la lettura API facoltativa, verifica autorizzazione, condizioni d’uso e accesso in sola lettura agli agenti. Sostituisci 42 con il codice autorizzato. Fornisci `MSP_ATERA_TOKEN` al processo tramite un gestore di segreti. Non scrivere il token nel comando o nella documentazione. L’opzione `--api` abilita la lettura paginata del solo cliente richiesto. Se i campi della risposta differiscono, verifica un export completo in locale. Nessuna scrittura su Atera o sul gestionale.

## Atera references

- [Using the Atera API](https://support.atera.com/hc/en-us/articles/219083397-Using-the-Atera-API) covers access, permissions and data domains.
- [API token migration](https://support.atera.com/hc/en-us/articles/31872993314844-Migrate-from-a-legacy-API-key-to-an-API-token) documents the Bearer token and API host.
- [Atera release notes, issue 56710](https://support.atera.com/hc/en-us/articles/6817935123996-Release-Notes-December-2022) identifies the per-customer agents route. Check the current response schema in your authorized [API documentation](https://app.atera.com/apidocs) before a live pilot.
- [Agent hardware report](https://support.atera.com/hc/en-us/articles/14957794198940-Analytical-reports-Agent-HW-info) describes the inventory fields. Exact headers and the populated values must be confirmed for each export.
