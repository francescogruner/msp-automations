# NinjaOne and HaloPSA asset review

[Italiano](#italiano) · [Inventory and contract checks](README.md)

Halo already provides a [native NinjaOne integration](https://www.usehalo.com/guides/1222) with configurable field mappings. A [community example](https://www.reddit.com/r/halopsa/comments/1q8dgvs/) describes a duplicate after a serialized asset and a discovery record converged. This offline tool shows which records deserve a review after an import. It never writes to the vendors, reads credentials or calls an API. No real tenant was tested.

## English

Use Python 3.10+ and the standard library from this folder. These commands use the same synthetic customer.

```powershell
python -B -X utf8 halo_check.py --demo --out review-en
python -B -X utf8 halo_check.py --ninja sample/ninja-halo.csv --org 42 --halo sample/halo.csv --halo-client 17 --map sample/halo-map.json --show-labels --out review-fields-en
python -B -X utf8 -m unittest test_halo_check
```

1. Confirm the organization ID in NinjaOne and the corresponding numeric client ID in HaloPSA. They can differ. The tool checks both IDs on every record. It cannot verify that you selected the right pair. Use complete exports for the same date and just one customer.
2. Select the relevant assets in Halo before export. The tool includes every Halo row supplied. On the NinjaOne side it includes only approved Windows workstations. Compare equivalent sets, including devices whose Halo classification might be wrong. Check record totals and applied filters in both consoles. Do not treat either list as evidence of a contract.
3. For NinjaOne, use `id`, `organizationId`, `nodeClass`, `approvalStatus`, `systemName` and `serialNumber` or the nested `system.serialNumber` from the detailed inventory. The BIOS serial is a fallback. Disagreements between serial fields require manual verification.
4. Copy [the sample map](sample/halo-map.json) and change its column names to match your export. It is an example, not a universal Halo schema. `id`, `client` and `serial` are mandatory. Use the actual hardware serial field, not the inventory label, client name or an asset counter. Map `name` only if it represents the system hostname. Use `type` with an explicit `classes` dictionary translating local Halo types to NinjaOne node classes. Omit both keys to skip type checks. Types must match the map exactly, including case.
5. The CSV reader accepts UTF-8 with comma or semicolon delimiters and the exact headers. For a JSON array, the same keys work. A string identifies a literal key. A list of keys selects a nested value in a JSON object. A `rows` path may select an array within a document. Flatten lists of custom fields into scalar columns yourself. Never use a single page from a larger, paginated export.

Example for a nested JSON document with an array under `data.assets` and no type comparison:

```json
{
  "rows": ["data", "assets"],
  "id": "asset_id",
  "client": ["customer", "id"],
  "serial": ["custom", "hardware_serial"],
  "name": "hostname"
}
```

Serial matching ignores surrounding spaces and case. A record with a missing or ambiguous serial is excluded from pairing and reported. Matching by hostname is disabled. A shared serial with multiple IDs on either side is flagged. Name and type comparisons run only on pairs with one record on each side. An unknown type has its own issue code.

The sample has nine NinjaOne records and seven HaloPSA records. Five serials occur once on both sides, two with matching names and types. There are seven exception rows, including a single row with both name and type differences. Counts by reason can therefore exceed the number of rows.

Keep the new output folder private. `exceptions.csv` contains IDs and serials. The optional `--show-labels` adds hostname and type columns for unique pairs with exceptions. `summary.txt` and `summary.json` contain aggregate data. A successful comparison exits with code 0 even if exceptions exist. On exit code 2 discard any partial results. The script refuses to overwrite a directory. Each input must fit in 16 MiB and 50,000 rows. The mapping limit is 64 KiB.

## Italiano

Il collegamento nativo tra NinjaOne e HaloPSA consente di mappare i campi degli asset. Questo controllo aiuta il tecnico a capire perché le anagrafiche possono divergere dopo l’importazione. Usa soltanto file locali. Non modifica i sistemi e non accede ad alcun tenant.

Apri questa cartella con Python 3.10 o successivo. I due esempi usano lo stesso cliente fittizio.

```powershell
python -B -X utf8 halo_check.py --demo --lang it --out verifica-it
python -B -X utf8 halo_check.py --ninja sample/ninja-halo.csv --org 42 --halo sample/halo.csv --halo-client 17 --map sample/halo-map.json --show-labels --lang it --out verifica-campi-it
python -B -X utf8 -m unittest test_halo_check
```

1. Verifica che il codice dell’organizzazione NinjaOne e quello del cliente HaloPSA appartengano alla stessa azienda. Nell’esempio sono 42 e 17. Il programma controlla entrambi gli ID numerici su ogni riga e si ferma se trova un’altra azienda. La scelta della coppia spetta al tecnico.
2. Esporta i dati completi dello stesso periodo e di un solo cliente. Il controllo include le workstation Windows approvate di NinjaOne e tutte le righe fornite da Halo. Seleziona un perimetro paragonabile e controlla i totali nei due sistemi. Un bene presente in Halo può essere fuori contratto. Per verificare la copertura contrattuale serve l’elenco concordato dei singoli PC.
3. Per NinjaOne usa le colonne di [ninja-halo.csv](sample/ninja-halo.csv). Il JSON supporta anche `system.serialNumber` e, come alternativa, il seriale BIOS. Se i due valori differiscono la riga richiede verifica.
4. Copia [halo-map.json](sample/halo-map.json) e indica le intestazioni effettive dell’export Halo. Sono obbligatori l’ID del bene `id`, l’ID numerico del cliente `client` e la colonna del seriale fisico `serial`. Un numero inventariale interno non equivale al seriale del produttore. Inserisci `name` soltanto se corrisponde al nome di sistema del PC. Inserisci `type` e `classes` insieme per tradurre le categorie locali nelle classi NinjaOne. Rispetta maiuscole e minuscole della categoria. Rimuovi le due chiavi per escludere questo controllo.
5. Usa CSV UTF-8 con virgola o punto e virgola, oppure array JSON. Una stringa nella mappa indica il nome esatto della colonna. Un elenco di nomi indica un percorso dentro l’oggetto JSON. Se le righe sono sotto una proprietà usa `rows`, come nell’esempio JSON sopra. Prima di iniziare trasforma eventuali liste di campi personalizzati in singole colonne. Ogni file può contenere fino a 50.000 righe e 16 MiB. La mappa può occupare al massimo 64 KiB.

Il seriale viene confrontato senza distinguere maiuscole e minuscole né gli spazi esterni. Gli zeri e i trattini rimangono significativi. Le coppie con un solo riferimento per sistema consentono il confronto del nome e del tipo. I nomi uguali da soli non autorizzano l’abbinamento.

| Codice | Controllo da fare |
|---|---|
| `unseen_halo`, `unseen_ninja` | Cerca il bene nel sistema indicato. Controlla se l’export lo ha escluso oppure se il seriale differisce. |
| `missing_serial_*`, `conflicting_serials_*` | Verifica il seriale assente, generico o discordante sulla singola scheda. |
| `duplicate_*` | Più schede hanno lo stesso seriale. Verifica gli ID prima di unirle o correggerle. |
| `name_mismatch`, `type_mismatch` | I campi divergono su una coppia univoca. Verifica la fonte autorevole. |
| `missing_name_*`, `missing_type_halo`, `unmapped_type_halo` | Completa le informazioni o controlla la tabella di corrispondenza dei tipi. |

Nell’esempio ci sono nove righe NinjaOne e sette HaloPSA. Cinque coppie hanno un seriale univoco su entrambi i lati. Solo due coincidono anche per nome e tipo. Trovi sette righe di eccezione, una delle quali contiene due anomalie. La somma dei singoli motivi può quindi superare il numero di righe.

Conserva i risultati in una cartella privata nuova per ogni prova. In `exceptions.csv` trovi ID e seriali. L’opzione `--show-labels` aggiunge nome e tipo delle coppie univoche da ricontrollare. I riepiloghi `summary.txt` e `summary.json` contengono i conteggi. Il codice di uscita 0 indica che il confronto è terminato. Il codice 2 segnala un errore e gli eventuali risultati parziali vanno scartati.
