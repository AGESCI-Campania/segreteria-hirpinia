# Impostazioni della piattaforma

In **Amministrazione** → **Impostazioni** trovi le scelte che valgono per tutti. La pagina è
per amministratori, Segreteria e Responsabili di Zona, non per chi opera su delega. Dopo le
modifiche premi **Salva**. Ogni cambiamento resta registrato.

![Pagina «Impostazioni di piattaforma» con tutte le sezioni compilate](img/impostazioni.jpg)

## Bonifici ed email

- **Causale bonifico default**: la causale proposta per i bonifici del contributo Fo.Ca.
  Vedi [Chiudere e pagare](../contributo/chiudere-e-pagare.md).
- **Prefisso oggetto email**: compare davanti all'oggetto di ogni email, seguito da un
  trattino.
- **Firma (HTML)** e **Firma (testo)**: aggiunte in fondo alle email. **Genera dalla firma
  HTML** prepara la versione in solo testo.

I testi delle email si cambiano con **Template email**: vedi [Email](email.md).

## Email di prova

**Invia le email su Mailpit invece del provider configurato** manda tutta la posta a una
casella di prova. Si può attivare solo se quella casella è configurata.

!!! warning "Attenzione"
    Finché è attivo nessuna email arriva ai destinatari, compresi inviti e recupero della
    password. Spegnilo appena finite le prove.

## Aspetto e sessioni

- **Schema colori di sistema**: i colori per chi non ne ha scelti di propri. Vuoto, restano
  quelli predefiniti.
- **Durata inattività prima della scadenza sessione (minuti)**: dopo questo tempo senza
  attività si viene disconnessi. Da 5 a 480, di norma 60.

## Modulo Pattuglie e Consiglio di Zona

La casella **Modulo Pattuglie e Consiglio di Zona attivo** accende organigramma, pattuglie,
Consiglio, riunioni, verbali e calendario.

Quando lo spegni:

- nessuno vede più il modulo e non partono le sue email né i promemoria;
- non funzionano i link al calendario e la registrazione con codice socio;
- chi aveva un ruolo grazie a una nomina lo perde, con le deleghe che ne aveva fatto;
- i dati restano.

!!! warning "Attenzione"
    Riaccendendo il modulo tornano i ruoli, non le deleghe: vanno rifatte.

Non puoi spegnerlo se l'unico tuo accesso viene da una nomina, né mentre impersoni qualcuno.
Per usarlo vedi il [manuale di Pattuglie e Consiglio](https://segreteria-hirpinia.readthedocs.io/it/stable/pattuglie/organigramma/).

## Mailing list

Questi campi compaiono solo con il modulo già acceso: accendilo, salva e riapri la pagina.

- **Dominio delle mailing list**: non si cambia finché c'è una lista accesa.
- **Proprietario delle mailing list**: la casella della Segreteria su quel dominio,
  obbligatoria con una lista accesa. Può approvare i messaggi ma non ne riceve copia.
- **Caselle della Zona in tutte le mailing list**: scrivono a tutte le liste e ne ricevono i
  messaggi.
- **Caselle della Zona che scrivono soltanto**: scrivono a tutte le liste ma non ricevono,
  per esempio una casella condivisa.

Scrivi un indirizzo per riga. Per accendere e controllare le liste vedi la pagina
[Mailing list](https://segreteria-hirpinia.readthedocs.io/it/stable/pattuglie/mailing-list/).

## Altre impostazioni

Le regole delle note spese hanno una pagina a parte: vedi
[Gestire le note spese](../note-spese/gestire.md).
