# Importare la ricerca soci

La ricerca soci è il file CSV che scarichi da BuonaStrada. Importandolo la piattaforma crea e
aggiorna i gruppi e i capi, rileva i trasferimenti e mette in archivio chi non c'è più. Possono
farlo **RdZ**, **Segreteria** e amministratori.

## Carica il file

1. Apri **Anagrafica → Importa** e premi **Importa anagrafica soci**.
2. In **CSV "Ricerca Soci" di BuonaStrada** scegli il file, così come l'hai scaricato.
3. Premi **Analizza file**.

![Pagina di caricamento della ricerca soci, con il campo per scegliere il file CSV e il pulsante Analizza file](img/ricerca-soci-carica.jpg)

L'anno associativo si legge dal file (per esempio **2027** vuol dire 2026/2027). Se non si può
determinare, la pagina lo dice e non va avanti.

## Controlla l'anteprima

In questa fase **non si scrive nulla**. L'anteprima mostra:

- i conteggi: gruppi e capi nel file, censimenti da scrivere, capi da disattivare;
- **Capi da disattivare**, con ciò che si chiude insieme (account, ruoli, nomine);
- **Anomalie**, riga per riga.

![Anteprima della ricerca soci: conteggi, un capo da disattivare, un'anomalia e il pulsante Conferma importazione](img/ricerca-soci-anteprima.jpg)

Il file non ha una data: se per quell'anno hai già importato qualcosa, controlla che questo sia più
recente. Poi premi **Conferma importazione**. Se intanto l'anteprima è scaduta, ricarica il file.

!!! warning "La conferma non si annulla"
    Guarda bene i **Capi da disattivare**: un file incompleto, per esempio con un gruppo scaricato a
    metà, manda in archivio le persone che mancano.

## Che cosa cambia

| Chi | Che cosa succede |
| --- | --- |
| **Capo nuovo** | Viene creato. |
| **Capo già presente** | Dati, email e cellulare sono sostituiti da quelli del file. |
| **Capo in attesa** | Se è nel file, il censimento diventa confermato. |
| **Trasferito** | Passa al nuovo gruppo, con le sue partecipazioni al contributo Fo.Ca. (tranne quelle di campagne già liquidate). Gli incarichi dell'anno nel vecchio gruppo si chiudono. |
| **Assente** | Se il suo gruppo è nel file e lui non compare da nessuna parte, va in [archivio](archivio.md). |
| **Tornato** | Chi era in archivio torna attivo. |

Anche i dati dei gruppi presenti nel file (nome, email istituzionale, indirizzo, codice fiscale)
sono sostituiti, pure se li avevi corretti a mano. IBAN ed email alternativa restano.

Se nello stesso anno un'[autorizzazione](autorizzazioni.md) mette una persona in un altro gruppo,
**vale l'autorizzazione**: l'anomalia te lo segnala.

## Il resoconto

Dopo la conferma vedi i **Conteggi** (per esempio **Capi nuovi**, **Trasferimenti rilevati**,
**Capi disattivati**), i nomi dei capi disattivati e riattivati, i trasferimenti e le **Anomalie**.

![Resoconto dell'importazione: conteggi, un capo disattivato, un trasferimento e un'anomalia](img/ricerca-soci-report.jpg)

Con **Visualizza anagrafica** passi all'elenco dei capi, con **Torna alle importazioni** alle altre
importazioni.

- **avviso**: la riga è stata importata, ma controlla il dato;
- **errore**: la riga, o il dato indicato, non è stato scritto. Correggi e reimporta il file: rifare
  l'importazione dello stesso file non crea doppioni.

**Scarica report CSV** salva conteggi e anomalie. Ritrovi tutte le importazioni in
**Anagrafica → Importa**.

![Elenco delle importazioni, con tipo, anno, data, autore e stato](img/importazioni.jpg)
