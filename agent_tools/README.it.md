# Fai controllare tre report locali a un agente

[English](README.md)

Serve Python 3.11 o successivo. Basta la libreria standard. Il server legge i file JSON approvati all’avvio e restituisce conteggi e controlli da fare. Non richiede credenziali, non chiama modelli o API e non modifica i sistemi.

## Prova con dati di esempio

Dalla cartella principale del progetto, esegui questi due comandi per stampare l’anteprima e provare il server in un processo separato.

```sh
python -B -m agent_tools --preview
python -B -m unittest -v agent_tools.test_server
```

La demo mostra sette eccezioni nell’inventario, due licenze abilitate in più rispetto al contratto per i prodotti confrontabili e un caso per ciascuna azione del collegamento Zabbix–HaloPSA. Una singola eccezione può avere più cause.

## Collega il client MCP

Se il client usa `mcpServers`, sostituisci i due percorsi assoluti con quelli del tuo computer.

```json
{
  "mcpServers": {
    "msp-review": {
      "command": "C:/Python312/python.exe",
      "args": ["-B", "C:/Tools/msp-automations/agent_tools/__main__.py", "--demo"]
    }
  }
}
```

Se il client parte dalla cartella principale del progetto, puoi usare `python -B -m agent_tools --demo`. Il server resta in attesa di richieste JSON-RPC su stdin. Il client può elencare i tre strumenti e chiamarli con `{}`. Quando il client chiude stdin, il processo termina. Con `--demo` o `--preview` il server ignora i percorsi dei report.

## Usa i report approvati

Togli `--demo` e aggiungi un oggetto `env` accanto ad `args` nella configurazione del client. Inserisci solo le variabili che ti servono.

```json
{
  "MSP_INVENTORY_REPORT": "C:/Report/inventario/summary.json",
  "MSP_SEATS_REPORT": "C:/Report/licenze.json",
  "MSP_BRIDGE_REPORT": "C:/Report/ticket.json"
}
```

| Strumento | File | Primo controllo |
| --- | --- | --- |
| `summarize_inventory` | `summary.json` generato da `inventory/halo_check.py` | Verifica quali campi erano richiesti e quante coppie sono state confrontate. |
| `summarize_seats` | Risultato JSON completo di `python -B -m seats` | Distingui il numero di prodotti dalle quantità di licenze. Un dato assente resta sconosciuto. |
| `summarize_bridge` | Piano JSON di `python -B -m zabbix_halo` | Esamina i casi ambigui prima delle aperture e chiusure proposte. |

Usa un processo per cliente e periodo. Controlla prima date e provenienza dei file. Tienili fuori dal progetto in una cartella privata che l’agente non possa modificare. Usa percorsi assoluti a file locali `.json` in UTF-8 fino a 8 MiB ciascuno. Evita le unità di rete. Il server rifiuta percorsi UNC o relativi, collegamenti simbolici e punti di reparse Windows. Riavvialo dopo ogni aggiornamento.

Il server verifica i campi usati nel riepilogo, scarta i testi liberi e restituisce solo conteggi, indicatori, codici ammessi e istruzioni predefinite. `source` distingue gli esempi interni (`synthetic_example`), i file dimostrativi (`local_demo`) e i report locali (`local_snapshot`). Le modalità `live` e `apply` descrivono il file. Il server non verifica se i dati siano aggiornati o se un ticket sia stato modificato davvero. Un file mancante o non valido produce un errore. Verifica quali risultati il client invia al fornitore del modello e per quanto li conserva.

## Tre richieste da provare

- «Chiama `summarize_inventory`. Indica la fonte, conta le eccezioni una sola volta e separa le verifiche sui dispositivi dai problemi dei dati. Segnala i campi esclusi.»
- «Chiama `summarize_seats`. Prepara una tabella per gli acquisti. Tieni separate le licenze in eccesso, quelle mancanti e le righe senza confronto. Indica quali prove servono prima di intervenire sulla fatturazione.»
- «Chiama `summarize_bridge`. Prepara una nota per il cambio turno. Parti dai casi da verificare, poi elenca i controlli per i ticket da aprire o chiudere. Non inviare nulla.»

## Limiti

Il server gestisce una richiesta alla volta tramite [stdio](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/stdio). Accetta [metadati per richiesta](https://modelcontextprotocol.io/specification/2026-07-28/basic/versioning) oppure [inizializzazione della sessione](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle). Il limite è di 64 KiB per riga e 60 chiamate agli strumenti al minuto per processo. I test coprono entrambi i flussi senza collegarsi a clienti reali.
