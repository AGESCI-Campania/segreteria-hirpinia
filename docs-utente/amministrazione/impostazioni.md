# Impostazioni della piattaforma

In **Amministrazione** → **Impostazioni** trovi le scelte che valgono per tutti. È una pagina
sola, divisa in sezioni: tocca il titolo di una sezione per aprirla. Accanto al titolo leggi in
breve com'è impostata.

![La pagina «Impostazioni» con le sei sezioni chiuse](img/impostazioni.jpg)

Ogni sezione ha il suo **Salva**, che non tocca le altre. Ogni cambiamento resta registrato.

| Sezione | Chi la vede |
| --- | --- |
| Generale, Email, Contributo Fo.Ca., Assemblee, Organi di Zona | Amministratori, Segreteria e Responsabili di Zona, non chi opera su delega |
| Nota Spese | Amministratori e Responsabili di Zona, anche su delega. La Segreteria vede solo l'interruttore del modulo, chi opera su delega tutto il resto |

## Accendere e spegnere un modulo

**Contributo Fo.Ca.**, **Nota Spese**, **Assemblee** e **Organi di Zona** hanno in cima alla
sezione una casella **Modulo … attivo**. Spegni quelli che non servono, per esempio le assemblee fra
una e l'altra, e premi **Salva**: ti viene chiesta conferma.

Con un modulo spento:

- nessuno lo vede, nel menu e nella Home, e le sue pagine non si aprono. Con **Assemblee** si
  spengono anche le pagine del voto;
- non partono i suoi promemoria;
- i dati restano: li ritrovi riaccendendolo.

Non si può spegnere finché c'è qualcosa in sospeso. Un messaggio nella sezione dice che cosa:

| Modulo | Che cosa impedisce di spegnerlo |
| --- | --- |
| **Assemblee** | Una seduta con i lavori aperti o una votazione aperta |
| **Nota Spese** | Note inviate e non ancora liquidate, respinte, annullate o decadute. Le bozze non contano: aspettano la riaccensione |
| **Contributo Fo.Ca.** | Una campagna non ancora liquidata |

Per **Organi di Zona** ci sono altre conseguenze: vedi [più sotto](#organi-di-zona).

## Generale

- **Colori predefiniti**: i colori per chi non ne ha scelti di propri. Se non scegli nulla,
  restano quelli di partenza.
- **Disconnessione per inattività (minuti)**: chi non usa la piattaforma per questo tempo viene
  disconnesso. Da 5 a 480, di norma 60.

## Email

![La sezione Email aperta, con in fondo «Testi delle email»](img/email-elenco.jpg)

- **Prefisso dell'oggetto**: compare davanti all'oggetto di ogni email, seguito da un trattino.
- **Firma (HTML)** e **Firma (solo testo)**: aggiunte in fondo alle email. **Genera dalla firma
  HTML** prepara la versione in solo testo.
- **Manda tutte le email su Mailpit invece che ai destinatari**: serve solo per le prove. Mailpit
  è una casella di prova e si può scegliere solo se è configurata.

!!! warning "Attenzione"
    Con Mailpit acceso nessuna email arriva ai destinatari, compresi inviti e recupero della
    password. Spegnilo appena finite le prove.

In fondo alla sezione, **Testi delle email** elenca le email che la piattaforma manda da sola:
vedi [I testi delle email](email.md).

## Contributo Fo.Ca.

**Causale predefinita del bonifico**: la causale proposta quando prepari i bonifici del
contributo. Se è vuota ne viene proposta una con l'anno della campagna. Vedi
[Chiudere e pagare](../contributo/chiudere-e-pagare.md).

## Nota Spese

![La sezione Nota Spese aperta](img/impostazioni-nota-spese.jpg)

- **Autorizzazione degli RdZ**: quante firme dei Responsabili di Zona servono per una nota.
  **Nessuna**, **Singola** o **Doppia** (un Responsabile e una Responsabile).
- **Giorni di invio** e **Orario di invio**: quando mandare il riepilogo delle note non ancora
  liquidate. Senza giorni non parte.
- **Destinatari**: **Segreteria**, **Responsabili di Zona**, **Amministratori**. Senza
  destinatari il riepilogo non parte.

Categorie, centri di costo, budget e tariffe al chilometro si configurano nell'amministrazione
tecnica.

## Organi di Zona

![La sezione Organi di Zona aperta](img/impostazioni-organi-di-zona.jpg)

La casella **Modulo Organi di Zona attivo** accende organigramma, pattuglie,
Consiglio, riunioni, verbali e calendario. Quando la spegni, al salvataggio ti viene chiesta
conferma.

Con il modulo spento:

- nessuno lo vede e non partono le sue email né i promemoria;
- non funzionano i link al calendario e la registrazione con codice socio;
- chi aveva un ruolo grazie a una nomina lo perde, con le deleghe che ne aveva fatto;
- i dati restano.

!!! warning "Attenzione"
    Riaccendendo il modulo tornano i ruoli, non le deleghe: vanno rifatte.

Non puoi spegnerlo se l'unico tuo accesso viene da una nomina, né mentre impersoni qualcuno.
Per usarlo vedi il [manuale di Organi di Zona](https://segreteria-hirpinia.readthedocs.io/it/stable/pattuglie/organigramma/).

Sotto la casella, **Mailing list** e **Modelli dei documenti** aprono le due pagine. Accanto alla
prima leggi quante liste sono attive e se qualcuna ha un problema.

### Mailing list

Questi campi compaiono solo con il modulo già acceso: accendilo e salva.

- **Dominio delle mailing list**: non si cambia finché c'è una lista accesa.
- **Proprietario delle mailing list**: la casella della Segreteria su quel dominio,
  obbligatoria con una lista accesa. Può approvare i messaggi ma non ne riceve copia.
- **Caselle della Zona in tutte le mailing list**: scrivono a tutte le liste e ne ricevono i
  messaggi.
- **Caselle della Zona che scrivono soltanto**: scrivono a tutte le liste ma non ricevono,
  per esempio una casella condivisa.

Scrivi un indirizzo per riga. Per accendere e controllare le liste vedi la pagina
[Mailing list](https://segreteria-hirpinia.readthedocs.io/it/stable/pattuglie/mailing-list/).
