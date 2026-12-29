# Impostazioni della piattaforma

In **Amministrazione** → **Impostazioni** trovi le scelte che valgono per tutti. È una pagina
sola, divisa in sezioni: tocca il titolo di una sezione per aprirla. Accanto al titolo leggi in
breve com'è impostata.

![La pagina «Impostazioni» con le cinque sezioni chiuse](img/impostazioni.jpg)

Ogni sezione ha il suo **Salva**, che non tocca le altre. Ogni cambiamento resta registrato.

| Sezione | Chi la vede |
| --- | --- |
| Generale, Email, Contributo Fo.Ca., Pattuglie e Consiglio | Amministratori, Segreteria e Responsabili di Zona, non chi opera su delega |
| Nota Spese | Amministratori e Responsabili di Zona |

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

## Pattuglie e Consiglio

La casella **Modulo Pattuglie e Consiglio di Zona attivo** accende organigramma, pattuglie,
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
Per usarlo vedi il [manuale di Pattuglie e Consiglio](https://segreteria-hirpinia.readthedocs.io/it/stable/pattuglie/organigramma/).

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
