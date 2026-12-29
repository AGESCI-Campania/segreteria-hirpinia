# Chiudere e pagare

Qui calcoli gli importi, li fissi e registri il pagamento. Lo possono fare Responsabili di Zona,
Segreteria e amministratori, anche per delega.

## Come si calcola

Ogni partecipazione approvata riceve **il più piccolo** fra questi tre valori:

- il budget diviso per il numero di partecipazioni approvate;
- il tetto per partecipazione;
- la quota che il capo ha versato.

Il risultato si **taglia** ai centesimi, senza arrotondare per eccesso. Conta la partecipazione,
non il capo: chi ha fatto due campi conta due volte.

Esempio: budget 200 euro, tetto 50, sei partecipazioni approvate. 200 ÷ 6 fa 33,333...

| Partecipazioni | Quota versata | Contributo di ciascuna |
| --- | --- | --- |
| Cinque | da 45 a 60 euro | 33,33 euro |
| Una | 20 euro | 20,00 euro |

Si erogano 5 × 33,33 + 20 = **186,65 euro**. I restanti **13,35 euro** sono il residuo: rimangono
alla Zona e non si ridistribuiscono.

Con un budget di 600 euro la divisione darebbe 100 euro: deciderebbero gli altri due limiti. Quattro
partecipazioni prenderebbero 50 euro (il tetto), quella con 45 euro versati ne prenderebbe 45 e
quella con 20 euro ne prenderebbe 20. Il residuo sarebbe di 335 euro.

## Simulare

Con la campagna **In valutazione** premi **Simula calcolo**. Il messaggio riporta partecipazioni
approvate, quota proporzionale e residuo; nella colonna **Importo** compaiono le cifre segnate
**(simulato)**. Le vede anche ogni gruppo, per le proprie righe. Puoi ripetere quante volte vuoi:
dopo una nuova decisione, simula di nuovo.

![Importi simulati accanto alle partecipazioni approvate](img/simulazione.jpg)

## Chiudere

Premi **Chiudi campagna** e conferma. La chiusura si ferma se:

- restano partecipazioni **Inserite** o con **Documenti richiesti**;
- un gruppo con partecipazioni approvate non ha un IBAN valido. Il messaggio elenca i codici: fai
  [inserire l'IBAN](../capogruppo/iban-gruppo.md).

![Messaggio che elenca i gruppi senza IBAN](img/chiusura-bloccata.jpg)

!!! warning "La chiusura non si annulla"
    Dopo la conferma gli importi sono fissati: una campagna chiusa non si riapre. Fai prima una
    simulazione e controllala.

Dopo la chiusura compare il **Riepilogo** con il **Residuo fondo Fo.Ca.** Ogni gruppo vede le
proprie partecipazioni in dettaglio e solo il totale degli altri. **Scarica riepilogo PDF** dà il
documento con i totali per gruppo.

![Campagna chiusa con riepilogo, importi e pulsanti per il pagamento](img/campagna-chiusa.jpg)

## Fare i bonifici

1. Premi **Genera bonifici**.
2. Controlla la **Causale**, scegli il **Formato** (CSV o XLSX) e premi **Scarica**.

Se un gruppo da pagare ha l'IBAN mancante o non valido, il file non si genera: il messaggio elenca
i codici dei gruppi. La causale proposta si cambia nelle
[Impostazioni](../amministrazione/impostazioni.md#contributo-foca).

![Pagina Genera bonifici con causale e formato](img/bonifici.jpg)

Il file ha una riga per gruppo: codice, denominazione, intestazione del conto, IBAN, importo e
causale. Contiene dati bancari: conservalo con cura. I bonifici si fanno in banca, fuori dalla
piattaforma.

## Liquidare

A bonifici eseguiti premi **Liquida campagna**, indica **Data del bonifico** e **Riferimento**,
poi premi **Liquida**.

![Modulo di liquidazione con data e riferimento](img/liquida.jpg)

!!! warning "La liquidazione è definitiva"
    Non si annulla. Chiusura e liquidazione non si possono fare mentre si
    impersona un altro utente.

## Capi trasferiti e gruppi disattivati

- **Capo trasferito** prima della liquidazione: quando l'importazione dell'anagrafica lo rileva, la
  partecipazione passa al nuovo gruppo con lo stesso importo. Scarica di nuovo il file: serve un
  IBAN valido anche per il nuovo gruppo.
- **[Gruppo disattivato](../anagrafica/gruppi.md)** prima della liquidazione: nella campagna di quell'anno le sue
  partecipazioni ancora attribuite vengono respinte («Gruppo non più attivo») e non si pagano. Gli
  altri importi non cambiano: la somma va nel residuo. Importa prima gli eventuali trasferimenti.
- Dopo la liquidazione non cambia più nulla.
