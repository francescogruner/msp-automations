# Zabbix in sede e HaloPSA Cloud

[Guida tecnica completa](README.md) · [Simula quattro eventi](https://mspincloud.com/?lang=it#zabbix-halo)

Ho già realizzato questo tipo di collegamento. Il codice pubblicato qui è un progetto indipendente, verificato con dati simulati.

**Francesco Gruner · [MSP In Cloud](https://mspincloud.com/?lang=it#zabbix-halo)**

Se ti basta ricevere gli allarmi, valuta prima i [webhook nativi di Halo](https://www.usehalo.com/integrations/zabbix-integration). Per gli inventari chiedi da dove partono le chiamate API. Un processo pianificato in sede può comunque delegare le richieste al cloud.

## Prova in locale

Dalla cartella principale con Python 3.11 o successivo esegui le due demo.

```sh
python -B -m zabbix_halo --demo
python -B -m zabbix_halo.assets --demo
```

Il primo comando simula quattro casi. Il 701 apre un ticket. Il 702 è già associato e non genera duplicati. Il 703 ha un ripristino confermato. Il 704 è assente, quindi resta da verificare. La seconda demo confronta gli ID degli host con un export di asset. Rileva anche associazioni duplicate. L’import automatico degli asset e il collegamento al gestionale restano fuori da questa versione.

## Prima di collegare un ambiente

1. Prepara un gruppo di laboratorio e un cliente di prova. Disattiva notifiche, fatturazione e automazioni del cliente di prova. Il processo locale apre entrambe le connessioni HTTPS. Zabbix resta in rete privata. Ad Halo arrivano un alias, ID evento, severità, testo fisso e campi del ticket. Il nome dell’host e la descrizione originale restano fuori dal ticket.
2. Configura le [variabili d’ambiente](README.md#configure-a-sandbox) e un utente Zabbix in sola lettura che veda esclusivamente il gruppo scelto. Usa un’app Halo dedicata con permessi minimi. Conserva i segreti in un gestore locale. Controlla gli stati del flusso e i campi obbligatori. L’adattatore presuppone che autenticazione e API Halo condividano lo stesso indirizzo di base.
3. Prepara una cartella privata, separata per ogni cliente. Usa un percorso assoluto sul disco locale. Inizializza il registro SQLite una sola volta e conserva i backup a processo fermo. Esegui una sola istanza per cliente. Il registro conserva le associazioni anche dopo il ripristino.
4. Avvia la verifica in lettura. `--preview` restituisce i conteggi, `--inspect` include gli ID locali delle operazioni da controllare. Entrambe leggono Zabbix. I permessi Halo vanno provati separatamente.

```powershell
python -B -m zabbix_halo --init --state C:/private/pilot.sqlite
python -B -m zabbix_halo --preview --state C:/private/pilot.sqlite
python -B -m zabbix_halo --inspect --state C:/private/pilot.sqlite
```

**Solo dopo i controlli in un ambiente di prova**, `--apply` con lo stesso `--state` effettua una nuova lettura e può creare o aggiornare ticket. Il processo termina dopo ogni esecuzione. Verifica ripetizione, ripristino e intervento manuale prima di pianificarlo. Controlla la cronologia in Halo e il traffico in uscita. I problemi di breve durata tra due letture possono sfuggire. Anche gli allarmi soppressi visibili possono rientrare nella selezione. Il limite è di 500 collegamenti attivi e 10 modifiche per esecuzione.

Una risposta incerta lascia un’operazione in sospeso. Ferma la pianificazione, salva una copia del registro e controlla `--pending` con lo stesso percorso. Dopo aver identificato un singolo ticket corretto, `--confirm EVENTO TICKET` verifica i campi in Halo e aggiorna solo il registro locale. In caso di dubbi coinvolgi l’amministratore Halo. Cancellare il registro potrebbe creare duplicati.

Per gli inventari usa `python -B -m zabbix_halo.assets --halo-csv C:/private/assets.csv` con le tre variabili Zabbix e `HALO_CLIENT_ID`. Il [formato CSV](README.md#optional-asset-coverage-check) richiede un solo cliente e la colonna `zabbix_host_id`. Il programma legge fino a 500 host, inclusi quelli disabilitati, e 5.000 asset. Conserva i dettagli dell’esito localmente.
