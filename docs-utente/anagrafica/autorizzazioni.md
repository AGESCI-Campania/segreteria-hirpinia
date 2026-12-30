# Importare le autorizzazioni e assegnare incarichi

L'autorizzazione è il PDF di un gruppo con unità e incarichi dell'anno. La importano **RdZ**,
**Segreteria** e amministratori.

## In quale ordine

1. Prima la [ricerca soci](ricerca-soci.md): crea i gruppi e porta email e cellulari.
2. Poi le autorizzazioni, che aggiungono gli incarichi.

A inizio anno le autorizzazioni possono arrivare prima: puoi importarle subito, purché il gruppo
esista già. Il censimento resta **In attesa di ricerca soci**.

## Importare i PDF

1. Apri **Anagrafica → Importa** e premi **Importa autorizzazioni**.
2. Scegli uno o più PDF, oppure un file ZIP.
3. Premi **Analizza file**.

![Pagina di caricamento delle autorizzazioni, con il campo per scegliere i file](img/autorizzazioni-carica.jpg)

L'anteprima, che non scrive nulla, elenca:

- **Capi nuovi**: creati senza email né telefono, in attesa della ricerca soci;
- **Capi che rientrano** dall'archivio;
- **Cambiano gruppo**: il loro gruppo non li elenca, un altro sì;
- **Senza incarichi**: capi del gruppo che il PDF non nomina;
- **Anomalie**, fra cui gli incarichi assegnati a mano che verranno sostituiti.

![Anteprima: un capo nuovo, due senza incarichi e un incarico manuale che verrà sostituito](img/autorizzazioni-anteprima.jpg)

Controlla e premi **Conferma importazione**.

!!! warning "Gli incarichi del gruppo vengono sostituiti"
    Per ogni gruppo e anno, **tutti** gli incarichi precedenti, anche quelli manuali, si chiudono e
    valgono quelli del PDF.

Un PDF più vecchio dell'ultimo registrato per il gruppo viene **scartato**; con la stessa data si
riapplica. Di due PDF dello stesso gruppo vale il più recente.

Dopo la conferma, per chi ha un account, il ruolo di capogruppo segue i nuovi incarichi. Nel
resoconto controlla gli avvisi su un solo capogruppo o sul livello diverso da Brevetto, e gli errori: due capogruppo dello
stesso sesso, o una funzione non riconosciuta, non vengono scritti.

![Resoconto dell'importazione delle autorizzazioni, con conteggi, PDF applicati e anomalie](img/autorizzazioni-report.jpg)

## Chi resta senza incarichi

Restano attivi e li trovi in **Anagrafica → Senza incarichi** (la voce compare solo se c'è
qualcuno). Il capogruppo vede i suoi: [la sua pagina](../capogruppo/senza-incarichi.md).

![Elenco Senza incarichi, con i pulsanti Assegna incarico e Incarico esterno, e sotto gli incarichi esterni registrati](img/senza-incarichi.jpg)

Chi presta servizio in un gruppo di un'altra zona o regione si registra con **Incarico esterno**:
[come si fa](../capogruppo/senza-incarichi.md#incarico-esterno-a-zona-o-regione).

## Assegnare un incarico a mano

Serve in attesa dell'autorizzazione. Parti da **Senza incarichi**, da **Incarichi del gruppo** nella
[scheda del gruppo](gruppi.md) o dalla ricerca di un capo di [un altro gruppo](consultare.md).

1. In **Cerca socio** scrivi almeno due caratteri (un cognome, un gruppo, un codice) e scegli.
2. Compila **Gruppo servizio**, **Codice unita**, **Funzione** e, se serve, il resto. La **Branca**
   è obbligatoria per Capo unità e Aiuto capo unità.
3. Premi **Assegna**.

![Modulo Assegna incarico manuale compilato](img/assegna-incarico.jpg)

Il capo deve essere censito nell'anno in corso. La piattaforma invia un'email al gruppo di
censimento e alla Segreteria. Nella pagina che si apre, e in ogni momento da **Incarichi del
gruppo**, **Cessa** chiude un incarico manuale (anche in questo caso parte l'email); gli incarichi
arrivati dal PDF cambiano solo con un nuovo PDF.

![Incarichi della persona dopo l'assegnazione, con il pulsante Cessa](img/incarichi-persona.jpg)
