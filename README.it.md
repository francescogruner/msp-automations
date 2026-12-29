# MSP Automations

[English](README.md) · [Prova online](https://mspincloud.com/?lang=it#zabbix-halo) · [Scarica lo ZIP](https://github.com/francescogruner/msp-automations/releases/latest/download/msp-automations.zip) · [Configura MCP](agent_tools/README.it.md)

**Collega Zabbix in sede a HaloPSA Cloud senza esporre le API interne.** Il processo locale legge gli eventi di un gruppo e invia le informazioni necessarie al ticket tramite HTTPS in uscita.

Sono Francesco Gruner. Ho già realizzato questo tipo di integrazione. Questa versione pubblica è indipendente ed è stata verificata con dati simulati.

## Prova senza credenziali

Estrai lo ZIP e apri `demo.html`. Scegli **Assente**. Il ticket resta aperto perché la scomparsa di un allarme da una lettura non prova il ripristino. Apri `inventory/coverage.html` per confrontare due inventari nel browser.

Per eseguire le regole del programma usa Python 3.11 o successivo dalla cartella principale. Tutte le demo funzionano senza rete. Usa una cartella di destinazione nuova per il confronto degli inventari.

```sh
python -B -m zabbix_halo --demo
python -B -m zabbix_halo.assets --demo
python -B inventory/halo_check.py --demo --out review-demo
python -B -m seats --demo
python -B -m agent_tools --preview
```

| Procedura | Risultato |
| --- | --- |
| [Zabbix e HaloPSA](zabbix_halo/README.it.md) | Un ticket nuovo, un duplicato evitato, un ripristino e un caso da controllare. La modalità di scrittura richiede un collaudo separato. |
| [Verifica host](zabbix_halo/README.it.md) | Confronta gli ID di Zabbix con un CSV Halo e trova collegamenti mancanti o duplicati. Nessuna modifica agli asset. |
| [NinjaOne e HaloPSA](inventory/HALO.md#italiano) | Confronta due export. Con 9 PC e 7 schede emergono 5 corrispondenze univoche e 7 eccezioni. |
| [Atera](inventory/ATERA.md), [NinjaOne e Intune](inventory/README.md#italiano) | Confronta inventario, dispositivi gestiti e copertura contrattuale. |
| [Microsoft 365](seats/README.md) | Confronta contratto e licenze per prodotto. Un esempio ha 12 unità abilitate, 10 a contratto e 9 assegnate. |
| [MCP in locale](agent_tools/README.it.md) | Tre strumenti di sola lettura forniscono conteggi e indicazioni al tuo assistente. |

## Prova con la tua AI

Configura [un client MCP locale](agent_tools/README.it.md) in modalità demo. Puoi usare la [skill facoltativa](skills/msp-review/SKILL.md) e chiedere al tuo assistente di preparare il passaggio di consegne.

> Leggi i tre riepiloghi MSP. Indica la provenienza dei dati. Parti dagli eventi da verificare, poi passa agli inventari e alle licenze. Per ogni anomalia indica quale controllo fare e chi dovrebbe occuparsene.

Il server MCP legge i report approvati all’avvio. Il client può condividere i riepiloghi con il fornitore AI. Le credenziali dei sistemi restano separate.

## Prima di usarlo in produzione

Valuta i [webhook nativi](https://www.usehalo.com/integrations/zabbix-integration). Per provare il processo locale consulta la [guida al collaudo](zabbix_halo/README.it.md). Le risposte delle API sono simulate nei test. Verifica permessi, versioni, dati, notifiche e flussi del tuo ambiente. La raccolta non sincronizza automaticamente gli asset e non include un connettore ERP.

Per ripetere le due serie di test esegui `python -B run_tests.py`.

**[Richiedi l’integrazione a Francesco Gruner · MSP In Cloud](https://mspincloud.com/?lang=it#zabbix-halo)** per configurazione, mappature, collaudo e manutenzione. Indica sistemi, risultato e dimensioni indicative. Lascia fuori dati dei clienti e segreti.

[Apache 2.0](LICENSE) · [Sicurezza](SECURITY.md) · Progetto indipendente. I marchi appartengono ai rispettivi titolari.
