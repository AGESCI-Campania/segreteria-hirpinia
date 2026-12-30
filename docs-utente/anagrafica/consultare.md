# Consultare ed esportare l'anagrafica

Da **Anagrafica → Visualizza anagrafica** cerchi i capi e scarichi l'elenco. **RdZ**, **Segreteria**
e amministratori vedono tutta la Zona; un capogruppo vede i capi censiti o in servizio nel suo
gruppo.

## Cercare

1. Nella scheda **Esporta** controlla l'**Anno scout** (2027 vuol dire 2026/2027).
2. Se vuoi, filtra per **Gruppo**, **Unità**, **Branca**, **Funzione** e **Livello Fo.Ca.** Puoi
   scegliere più valori; senza scelta valgono tutti.
3. Premi **Cerca**.

![Ricerca nell'anagrafica con i filtri e la tabella dei capi di un gruppo, ciascuno con i suoi incarichi](img/visualizza.jpg)

La tabella ha una riga per persona, con tutti i suoi incarichi. Chi non ne ha risulta **A
disposizione**. La colonna **Censimento** dice se è confermato o **In attesa di ricerca soci**.
Compaiono i capi censiti nell'anno scelto, non quelli in [archivio](archivio.md). Non ci sono i
capi censiti in un gruppo disattivato, se non prestano servizio altrove.

## Esportare

Dopo una ricerca con risultati compaiono **Esporta CSV** ed **Esporta XLSX**: usano gli stessi
filtri che hai davanti. Nei file c'è **una riga per ogni incarico**. Per un
[incarico esterno](../capogruppo/senza-incarichi.md#incarico-esterno-a-zona-o-regione) il gruppo di
servizio è quello dell'altra zona o regione e l'unità è «Incarico esterno».

**Raggruppamento** (per unità, branca, funzione o livello) ordina il CSV e, nell'XLSX, crea un
foglio per ciascun valore.

**Profilo colonne** decide quanti dati escono:

| Profilo | Colonne |
| --- | --- |
| **Minimo** (predefinito) | Codice socio, cognome, nome, gruppo di censimento e di servizio, unità, branca, funzione, livello Fo.Ca., censimento. |
| **Esteso** | Le precedenti, più sesso, data e comune di nascita, codice fiscale, nazionalità, indirizzo e residenza, email, cellulare, professione. |

!!! warning "Sono dati personali"
    Scegli **Esteso** solo se ti servono davvero quei dati, non inoltrare il file e cancellalo
    quando hai finito.

## Che cosa resta registrato

Ogni esportazione registra chi l'ha fatta, quando, per quale anno, con quale profilo e filtri, e
quante persone e righe conteneva. La semplice ricerca non lascia traccia. Il **Registro
esportazioni** è visibile solo agli amministratori.

![Scheda Registro esportazioni, con data, autore, profilo, numero di capi e filtri](img/registro.jpg)

## Cercare un capo di un altro gruppo

La scheda **Cerca capo in servizio esterno al gruppo** (RdZ, Segreteria, amministratori) serve ad
assegnare un incarico a chi è censito altrove.

1. Scrivi il **Codice socio**, esatto e per intero.
2. Premi **Cerca**: vedi nome, cognome e gruppo di censimento, mai i recapiti.
3. Premi **Assegna incarico**: vedi [come si assegna](autorizzazioni.md#assegnare-un-incarico-a-mano).

![Ricerca per codice socio con il risultato e il pulsante Assegna incarico](img/cerca-capo.jpg)
