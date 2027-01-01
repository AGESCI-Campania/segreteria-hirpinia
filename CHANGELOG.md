# Changelog

Tutte le modifiche rilevanti di Catello sono documentate in questo file.

Il formato segue [Keep a Changelog](https://keepachangelog.com/it/1.1.0/) e il
progetto aderisce a [Semantic Versioning](https://semver.org/lang/it/).

Le versioni precedenti alla 1.1.16 non sono documentate qui: la cronologia
completa resta disponibile con `git log`.

## [Non rilasciato]

## [2.6.0] - 2027-01-01

### Prima di aggiornare

- Una migrazione, applicata all'avvio. Niente da cambiare in `.env`.

### Aggiunto

- **Le pagine rimaste aperte si aggiornano da sole** dopo una nuova versione,
  quando ci si torna. Se ci sono dati non salvati compare un avviso con
  «Aggiorna» e «Più tardi».
- **«Da sapere»**: le novità che chiedono di fare qualcosa compaiono una volta
  sola dopo l'accesso, a chi riguardano, finché non si preme «Ho capito».
- `scripts/backup_db.sh`: backup di database e allegati ogni notte, da cron,
  con gli ultimi 14 conservati e un avviso per email se qualcosa non va.
- `scripts/backup_copia.sh`: copia i backup su un altro computer.

### Modificato

- Tema 3.0.0a11: grafica e caratteri arrivano dalla piattaforma e non più da
  jsDelivr e Google Fonts, anche nelle pagine del voto e nei proiettori.
  Aggiornata l'informativa privacy.
- Nelle pagine corte il piè di pagina sta in fondo alla finestra.

## [2.5.0] - 2026-12-30

### Prima di aggiornare

- Due migrazioni, applicate all'avvio. Niente da cambiare in `.env`. Dopo
  l'aggiornamento tutti i moduli che c'erano restano accesi.

### Aggiunto

- **Ogni modulo si può spegnere**: anche Assemblee, Nota Spese e Contributo
  Fo.Ca. hanno il loro interruttore in Impostazioni, che usano Segreteria, RdZ e
  amministratori. Da spento il modulo sparisce per tutti, pagine del voto
  comprese, e non partono promemoria; i dati restano. Non si spegne con qualcosa
  in sospeso (lavori o votazioni aperti, note spese da chiudere, campagne non
  liquidate): un messaggio dice che cosa.
- Il percorso in alto compare anche nelle pagine che mostravano solo «Home»:
  importazioni, incarichi, gruppi, allowlist, deleghe, preferenze.
- Dal resoconto di un'importazione si torna all'anagrafica o alle importazioni
  con un pulsante.

### Modificato

- «Pattuglie e Consiglio» si chiama **«Organi di Zona»**, anche negli indirizzi
  delle pagine. I vecchi indirizzi portano ai nuovi.
- **Menu**: la voce «Panoramica» non c'è più. La pagina iniziale di un modulo si
  apre dal suo nome; la freccia accanto apre e chiude le voci.
- «Mailing list» e «Modelli» si aprono da Impostazioni, sezione «Organi di
  Zona». Chi ha ricevuto una delega non le vede più.
- I conteggi delle importazioni sono scritti in italiano, nella pagina e nel
  report CSV.

## [2.4.1] - 2026-12-30

### Prima di aggiornare

- Una migrazione, applicata all'avvio. Niente da cambiare in `.env`.
- Dopo l'aggiornamento, una volta sola, `manage.py recupera_ingressi_coca`
  mostra quanti anni di ingresso in Comunità Capi mancano e si trovano nelle
  autorizzazioni già importate; con `--conferma` li salva.

### Aggiunto

- **Incarico esterno a zona o regione**: chi è censito in Zona e presta
  servizio in un gruppo di un'altra zona o regione si registra da «Senza
  incarichi», con gruppo, zona o regione, funzione e branca. Esce da quell'elenco
  e l'incarico compare in anagrafica e nelle esportazioni. Non dà accessi e non
  fa entrare in pattuglie o mailing list. Vale un anno: l'anno dopo si conferma
  con un pulsante.

### Modificato

- **Anno di ingresso in Comunità Capi**: per i capi nuovi si legge
  dall'autorizzazione. Chi è a livello «1 - Nulla» ed è entrato quest'anno passa
  da solo fra i Tirocinanti, senza conferma; il livello si può ancora
  correggere. Quando arriva la ricerca soci vale il suo dato.

### Corretto

- L'invito a installare l'app, nella Home, si legge meglio.
- Tema 3.0.0a9: avvisi colorati, pulsanti, etichette e testi di stato si leggono
  meglio. Il verde e il rosso pieni sono più scuri.
- Le partecipazioni e gli importi definitivi di una campagna chiusa non si
  cambiano né si eliminano più nemmeno dal pannello di amministrazione di Django.
- Server: i servizi periodici aspettano la fine delle migrazioni prima di
  iniziare, senza errori né riavvii a mano dopo un aggiornamento.

## [2.4.0] - 2026-12-30

### Prima di aggiornare

- Sei migrazioni, applicate all'avvio. Niente da cambiare in `.env`.
- Tutoraggi: un gruppo ha un solo tutor. Una migrazione adegua quelli già
  salvati: controllali in «Deleghe e tutoraggi».
- Mailing list: le caselle della Zona si indicano in Impostazioni dopo
  l'aggiornamento.

### Aggiunto

- **Segreteria Hirpinia si installa come app** su telefono, tablet e computer,
  dalla Home o dal menu dell'account. Funziona solo online. Su iPhone un file si
  apre con «Condividi o salva».
- **Home**: in alto «Da fare», ciò che aspetta chi è entrato, e i prossimi
  appuntamenti.
- Contributo Fo.Ca.: **email al gruppo** quando si chiede un documento o si
  respinge una partecipazione. Il motivo dei documenti richiesti resta visibile
  al gruppo. Due migrazioni.
- Contributo Fo.Ca.: anno, budget, tetto e date di una campagna si **correggono**
  finché non è chiusa (l'anno solo se è vuota); gli allegati si aprono dalla pagina della campagna.
- Le azioni pesanti o irreversibili chiedono **conferma** e dicono che cosa succede.
- Mailing list: in Impostazioni si indicano le **caselle della Zona** che
  scrivono a tutte le liste. Alcune ne ricevono anche i messaggi, altre
  scrivono soltanto (per esempio una casella condivisa). Due migrazioni.
- Organigramma: **Nuova delega**, con un modulo più semplice e la scelta
  preferenziale nel Comitato. Una migrazione, che la attiva per le deleghe della
  Formazione Capi.
- Organigramma: **Cambia la scadenza** prolunga un incarico già assegnato.
- **Guida della piattaforma**: la guida su Read the Docs copre tutte le funzioni,
  con un profilo per ogni tipo di utente e le schermate aggiornate.
- I campi di testo mostrano il **limite** e quanti caratteri si sono scritti. Un
  testo troppo lungo resta intero, con l'indicazione di quanto supera, invece di
  essere tagliato senza avviso.
- Incarichi del gruppo: **Cessa** chiude in ogni momento un incarico assegnato a
  mano, non solo subito dopo l'assegnazione.

### Modificato

- **Impostazioni in un'unica pagina**, una sezione per modulo, ognuna con il suo
  «Salva». Comprende i testi delle email e la Nota Spese; i vecchi indirizzi
  portano alla sezione giusta.
- **Telefono**: ogni riga di tabella è una scheda e nessuna pagina scorre più di
  lato; un solo menu, dal pulsante in alto; il percorso riporta alla pagina
  precedente.
- Pulsanti, etichette di stato, date e intestazioni sono uguali in tutti i
  moduli. Le liste lunghe sono divise in pagine.
- Tema 3.0.0a6: testi, link e pulsanti colorati si **leggono meglio** in tutte le
  branche. Con il giallo L/C il testo dei pulsanti è nero.
- Un capogruppo vede solo le importazioni di partecipazioni che ha fatto.
- CAP, provincia, codice fiscale, date e anni sono controllati quando si
  scrivono, con il messaggio accanto al campo. I dati già salvati non bloccano.
- Menu: **ogni modulo è una voce principale**, senza più «Moduli». Contributo
  Fo.Ca. e Tirocinanti stanno insieme in «Formazione Capi».
- I **tutor dei gruppi** si assegnano in un'unica tabella con un solo «Salva»,
  per l'anno in corso o il prossimo. Un gruppo ha un solo tutor, fino alla fine
  dell'anno associativo o del mandato in Comitato se finisce prima. Una
  migrazione adegua i tutoraggi già salvati.
- Una delega può finire dopo il mandato in Comitato: si propongono entrambe le
  date. Chiudendo un mandato si sceglie quali deleghe chiudere.

### Corretto

- Due clic sulla stessa operazione di una nota spese o di una campagna non danno
  più errore e non la ripetono.
- Una campagna chiusa non si modifica né si elimina più nemmeno dal pannello di
  amministrazione di Django.
- Il file dei bonifici non si genera se un gruppo ha l'IBAN mancante o non valido.
- Scheda del gruppo: un vecchio IBAN non valido non impedisce più di salvare gli
  altri dati.
- Note spese: con la nota **Da integrare** si può caricare il giustificativo
  richiesto e rimandarla in verifica. Prima restava bloccata.
- Gli incarichi di una persona si vedono solo per i capi del proprio perimetro:
  prima un capogruppo poteva aprire quelli di un altro gruppo scrivendo il codice
  socio nell'indirizzo.
- Valori impossibili in moduli, indirizzi e file danno un messaggio invece di una
  pagina di errore.
- Il messaggio per un IBAN non valido nelle note spese non riporta più l'IBAN.
- Tolti da alcune pagine sigle interne e un commento tecnico.
- Il filtro sopra le tabelle guarda la voce scelta nei menu a tendina, e Invio
  nel filtro non spedisce più il modulo che contiene la tabella.

## [2.3.0] - 2026-12-29

### Prima di aggiornare

- Una migrazione, applicata all'avvio. L'elenco dei gruppi in tutoraggio passa
  dall'incarico alla persona: quelli già inseriti su un incarico **non** vengono
  riportati e vanno assegnati di nuovo in «Deleghe e tutoraggi».
- Niente da cambiare in `.env`.
- Le mailing list con indirizzi esterni al dominio, ferme per errore, si
  completano da sole al primo aggiornamento se sono accese.

### Aggiunto

- Organigramma: **scheda di chi è in Comitato**, con mandati, deleghe e gruppi
  di cui è tutor. Le deleghe si aggiungono da lì.
- Organigramma: pagina **«Deleghe e tutoraggi»** per la revisione annuale, con i
  gruppi senza tutor e il passaggio di una delega da una persona all'altra.
- Nomine: la **fine dell'incarico è proposta** in base al primo giorno e agli
  anni già fatti in continuità. Per Responsabili di Zona e membri eletti gli
  anni si sommano, con un avviso oltre i 6.
- Mandati in Comitato finiti prima della piattaforma, solo per contare gli anni.
- Mailing list: una persona può essere **esclusa su richiesta** da una lista e
  riammessa.

### Modificato

- **Nuovo incarico**: la pagina mostra solo i campi utili all'area scelta, con
  una sola domanda su quante persone lo ricoprono.
- Chiudendo un mandato in Comitato finiscono anche deleghe e tutoraggi: la
  pagina li elenca prima della conferma.
- Le voci di «Account» sono nel menu dell'avatar, insieme a «Cambia password».
- Nelle importazioni si vedono solo i file del tipo giusto.
- Informativa privacy: mailing list su Google Gruppi, servizi esterni usati e
  dati di note spese, assemblee, voto e pattuglie.

### Corretto

- Organigramma: un mandato di più anni occupa il suo posto anche negli anni
  successivi, e non si può più assegnare due volte.
- Mailing list: con indirizzi esterni al dominio l'aggiornamento si fermava dopo
  una persona sola.
- Scheda di un incarico di Zona: la cessazione è separata dal pulsante
  dell'account, con un titolo proprio e «Ultimo giorno dell'incarico».

## [2.2.0] - 2026-12-29

### Prima di aggiornare

- Nessuna migrazione e niente da cambiare in `.env`.
- Dopo l'aggiornamento vanno ricaricati una volta gli stessi PDF delle
  autorizzazioni dell'anno: l'anteprima mostra chi cambia gruppo.

### Modificato

- **A parità di anno, per il gruppo di un capo vale l'autorizzazione e non la
  ricerca soci.** Chi non è più nell'autorizzazione del suo gruppo ed è in
  quella di un altro viene spostato, con il contributo. L'anteprima lo elenca.
  Per i dati già importati basta ricaricare gli stessi PDF.
- Visualizza anagrafica: una riga per capo, con gli incarichi insieme. I file
  esportati restano con una riga per incarico.
- La ricerca soci è indicata come proveniente da BuonaStrada.
- Avvisi ed errori mostrano il nome del gruppo al posto del codice. Nei report
  delle importazioni anche il nome del capo, e il livello Fo.Ca. per esteso.
  I report già salvati restano come sono.

### Corretto

- Un doppio clic su «Conferma importazione» importava due volte: la seconda
  dava errori e toglieva gli incarichi ai capi appena creati. Chi è rimasto
  senza li riprende ricaricando gli stessi PDF.

## [2.1.0] - 2026-12-29

### Prima di aggiornare

- **Serve un backup del database**: tre migrazioni aggiungono campi e una
  tabella. Nessun dato viene eliminato.
- Le autorizzazioni del nuovo anno vanno importate dopo l'aggiornamento. Se lo
  sono già state, vanno ricaricati gli stessi PDF per creare i capi nuovi.

### Aggiunto

- I capi presenti in un'autorizzazione ma non ancora nella ricerca soci vengono
  creati subito con il loro incarico, senza email né telefono. La ricerca soci
  completa la scheda appena li contiene; fino ad allora non possono avere
  contributi Fo.Ca.
- «Senza incarichi»: i capi che l'ultima autorizzazione del gruppo non elenca.
  La vedono il capogruppo, RdZ e Segreteria, solo se c'è qualcuno.
- «Archivio capi», per RdZ e Segreteria, con i capi disattivati.
- Le anteprime degli import mostrano per nome chi verrà creato, chi rientra, chi
  resta senza incarichi, chi verrà disattivato e che cosa gli si chiude.
- «Tirocinanti»: chi è in tirocinio, chi potrebbe esserlo, chi va verificato e chi
  ha completato, con esportazione in PDF ed Excel. Decidono Segreteria, RdZ e
  incaricati della Formazione Capi; il capogruppo vede i propri censiti e
  conferma o corregge il livello Fo.Ca. dei capi nuovi.
- Nell'organigramma, la casella «Gestisce la Formazione Capi» per gli incarichi di
  Deleghe, Settori e Supporto tecnico.

### Modificato

- Un capo che non è più nella ricerca soci perde anche account, ruoli, deleghe e
  nomine, e sparisce da elenchi, ricerche ed esportazioni. Il nome resta nei dati
  passati. Dall'esportazione è stato tolto il filtro «Stato».
- La ricerca soci di un anno precedente non fa rientrare chi è uscito dopo.
- Per una nomina in Comitato non vale un livello Fo.Ca. indicato a mano: serve
  quello della ricerca soci.

### Corretto

- Il ruolo di capogruppo si chiude anche quando la persona non compare più come
  capogruppo nell'autorizzazione di un nuovo anno.

## [2.0.0] - 2026-12-28

### Prima di aggiornare

- **Chi ha più ruoli ne usa uno alla volta**: si entra con il più ampio e si
  cambia dal menu con il proprio nome. Chi ha un ruolo solo non nota nulla.
- **Serve un backup del database.** Una migrazione elimina due vecchie tabelle
  (`Pattuglia` e `MembroPattuglia`), ricavate dalle autorizzazioni e sostituite
  dal nuovo modulo. Per tornare alla 1.20.0 va ripristinato il backup.
- Pattuglie e Consiglio parte spento: si accende in Impostazioni. Google
  Calendar e mailing list restano inattivi finché non si configurano.

### Aggiunto

- Il modulo Pattuglie e Consiglio di Zona parte spento e si accende in
  Impostazioni. Da spento non è visibile a nessuno, non invia email e i ruoli
  da nomina sono sospesi; i dati restano.
- Nuova funzione «Servizio di formatore», presente nelle autorizzazioni 2027,
  trattata come gli altri servizi di supporto.
- Organigramma di Zona per anno associativo: incarichi di Comitato, branche,
  settori e supporto tecnico, con diarchia, livello Fo.Ca. minimo, delega
  tematica e gruppi in tutoraggio. La nomina assegna da sola il Ruolo in Zona,
  che scade con l'incarico e si chiude alla cessazione, deleghe comprese. Una
  nomina si può preparare per una data futura: il ruolo si apre quel giorno.
- Incarichi sempre presenti ogni anno, anche vacanti: Responsabili di Zona,
  Assistente Ecclesiastico, Membri eletti del Comitato, Consigliere Generale e
  Incaricati L/C, E/G e R/S. Membri eletti e Consigliere Generale accettano più
  persone, e così ogni incarico per cui lo si sceglie.
- Deleghe come area a parte dell'organigramma: si danno a qualunque capo, anche
  fuori dal Comitato, e possono guidare una pattuglia.
- Ruolo di Consigliere Generale: in Comitato senza diritto di voto, con il
  livello 5 sempre obbligatorio.
- Comitato di Zona Allargato, con riunioni, presenze, verbali e convocazioni
  propri. Gli incaricati di Branche e Settori sono invitati senza diritto di
  voto; per deleghe e supporto tecnico si sceglie creando l'incarico.
- Membri eletti del Comitato e Consigliere Generale vedono le campagne e le
  richieste di contributo Fo.Ca. Il Consigliere Generale non le valuta.
- L'account di un capo si collega da solo alla sua anagrafica quando viene
  attivato, se codice socio o email lo identificano senza dubbi. Se il capo è
  capogruppo e l'email è su un dominio ammesso, riceve anche il ruolo.
- Pattuglie di branca composte da sole dalle autorizzazioni: chi serve in due
  branche è in entrambe, resta traccia di quando si entra e si esce, e a inizio
  anno vale l'anno prima finché il gruppo non importa la nuova autorizzazione.
  Segreteria e RdZ possono anticipare gli spostamenti già noti.
- Pattuglie di incarico (Formatori, settori) con componenti scelti a mano;
  Consiglio e Comitato di Zona ricavati da organigramma e autorizzazioni, con
  l'indicazione di chi ha diritto di voto; segretari nominati dagli incaricati.
- Riunioni ed eventi di pattuglie, Consiglio e Comitato nel Calendario di Zona,
  con ordine del giorno, avviso di sovrapposizione e presenze. Un IABZ presente
  alla propria pattuglia risulta presente anche a quella in cui fa servizio, se
  si riuniscono in contemporanea. Ognuno vede solo le presenze che gli spettano.
- Verbali di pattuglie, Consiglio e Comitato: bozza, allegati, pubblicazione,
  documento Word e PDF sui modelli della Zona. Convocazione di Consiglio e
  Comitato. La Segreteria sostituisce i modelli dall'interfaccia. I PDF usano
  la carta intestata comune, come i verbali dell'Assemblea.
- Email facoltative di convocazione, promemoria e verbale pubblicato, con testi
  modificabili. Nuovo servizio `pattuglie-periodico` in produzione.
- I capi della Zona si registrano da soli con email e codice socio.
- Link personali per vedere gli appuntamenti nel calendario del telefono, uno
  ciascuno per Zona, Comitato e Comitato Allargato, con pulsanti per iPhone e
  Google Calendar. Copia facoltativa del calendario di Zona su Google
  (`docs/calendar/`).
- Cruscotto delle presenze per capigruppo, Comitato e Segreteria, con confronto
  con la Zona, grafici, PDF ed Excel. Statistiche della pattuglia per gli
  incaricati e pagina «Le mie presenze» per ogni capo.
- Manuale di Pattuglie e Consiglio di Zona e pagina dedicata nella guida dei
  capigruppo.
- «Cambia ruolo» nel menu del profilo, per chi ha più ruoli o deleghe. Il ruolo
  in uso è scritto sotto il nome. Dove ne serve un altro che si possiede,
  un avviso ha il pulsante per passarci.
- Il registro delle operazioni riporta anche il ruolo con cui l'azione è stata
  fatta.
- Mailing list su Google Workspace per pattuglie, Consiglio, Comitato, Comitato
  Allargato e capigruppo, con gli iscritti sempre allineati a nomine,
  autorizzazioni e indirizzi. Partono spente: si accendono una per una, dopo aver
  visto chi entra. Se un aggiornamento svuotasse una lista, si ferma e avvisa la
  Segreteria. Richiede la configurazione di `docs/mailing-list/`.

### Modificato

- Chi ha più ruoli opera con uno solo alla volta, non più con la somma. Si entra
  con il più ampio. Un capogruppo che è anche in Comitato inserisce le richieste
  Fo.Ca. solo da capogruppo e solo per il suo gruppo. Secondo fattore, email
  ricevute e link al calendario non dipendono dal ruolo scelto.
- La piattaforma si presenta ovunque come «Segreteria Hirpinia»: pagine, PDF,
  messaggi ed email, compresi i modelli email già salvati, di cui cambia solo
  il nome.
- Anche le email di accesso (conferma dell'indirizzo, recupero della password)
  dicono «Segreteria Hirpinia» in saluto, chiusura e oggetto, non più il nome
  del server.

### Corretto

- Il ruolo di capogruppo sul Comitato di Zona, legato al Responsabile di Zona,
  ora scade insieme a quello. Prima restava attivo.
- L'import dell'anagrafica, quando rileva un trasferimento, chiude gli incarichi
  dell'anno nel gruppo lasciato, con il ruolo di capogruppo. L'anteprima li
  elenca prima della conferma.
- Reimportare l'anagrafica non riporta più tutti i capi «a disposizione» e non
  cancella branca e segno di capogruppo di chi ha un incarico.
- L'import dell'anagrafica riconosce lo stato «PRECENSITO» dei file 2027 e non
  segnala più un avviso per ogni socio. Un'email o un cellulare ripetuti nella
  stessa cella non danno più errore.

## [1.20.0] - 2026-11-25

### Aggiunto

- Avviso nei browser troppo vecchi per Bootstrap 6, anche nelle pagine del
  voto (dove rimanda al comitato elettorale). È solo un avviso: non blocca
  nessuna operazione.

### Modificato

- Tema aggiornato alla 3.0.0a5 (Bootstrap 6.0.0-alpha.2), comprese le pagine
  autonome: voto, proiettore e pagina di errore. I browser minimi ufficiali
  diventano Chrome/Edge 138, Firefox 147 e Safari 26.

### Corretto

- Su mobile il menu laterale e quello dell'intestazione, da chiusi, non
  restano più attivi e non superano la larghezza dello schermo.
- Ordine del giorno dell'assemblea e allowlist dei gruppi: niente più
  scorrimento orizzontale della pagina su mobile.
- Menu a tendina: la voce vuota è in italiano («- Seleziona -»).

## [1.19.0] - 2026-11-23

### Aggiunto

- Assemblee: statistiche di partecipazione dei gruppi, solo per i gestori.
  Per un'assemblea conclusa: aventi diritto, presenti (di cui per delega),
  percentuale, presenti per sesso e gruppo rappresentato, con grafico e
  report PDF che contiene anche l'elenco dei presenti per gruppo. Serie
  storica delle assemblee concluse (escluse quelle di prova) con tabella per
  gruppo, grafico dell'andamento della Zona e report PDF.
- Assemblee: i gestori concludono l'assemblea dalla sua pagina, a lavori
  chiusi e senza votazioni aperte, e la riaprono se conclusa per errore; la
  pagina mostra lo stato (in preparazione, in corso, lavori chiusi,
  conclusa).
- Assemblee: il tipo di una deliberazione scelto per errore (mozione,
  raccomandazione, bilancio, modifica del regolamento, altra deliberazione)
  si corregge dalla pagina della votazione, anche a votazione chiusa.
- Email: i template non si salvano senza i dati indispensabili (codice di
  voto, codice e link di attivazione, causale, link…), e invito, recupero,
  codici di voto, rilievo e respingimento non procedono finché mancano.

### Corretto

- Email: un corpo HTML che mostra solo la firma non si invia più (i
  programmi di posta lo mostravano al posto del testo con il codice di voto).
- Voto: la scheda e i risultati al proiettore scorrono anche su Chrome ed
  Edge da desktop.
- Verbali: con due presidenti la firma del segretario va su una riga sua.

## [1.18.0] - 2026-11-16

### Aggiunto

- Assemblee: pagina «Registro operazioni», solo per amministratori e
  Responsabili di Zona, con chi ha fatto cosa e quando sull'assemblea
  (indirizzo IP e valori cambiati), anche per le operazioni passate.
- Assemblee: si registrano nel log anche posizioni al voto, candidature e
  righe del programma dei lavori.

### Modificato

- Assemblee: la seduta di un'assemblea vera si apre solo dal giorno della
  convocazione; prima la pagina indica la data. Le assemblee di prova si
  aprono in qualunque momento.

### Corretto

- Le operazioni fatte in impersonificazione registrano di nuovo anche
  l'identità reale di chi impersona.

## [1.17.0] - 2026-11-15

### Aggiunto

- Assemblee: email di nomina con i link ai manuali, a ogni nomina nel
  comitato elettorale, come presidente, segretario o scrutatore, anche per
  chi ha già un account; il testo si cambia in Impostazioni › Template email
  («Assemblea — nomina»).
- Manuali dell'assemblea (gestione, banco e seggi, voto in app, voto al
  seggio) pubblicati con i loro PDF su Read the Docs, nella sezione
  «Assemblea di Zona» della guida.
- L'email del codice di voto compare in Impostazioni › Template email e si
  può modificare.

### Modificato

- Le release allegano i PDF dei soli manuali cambiati dalla release
  precedente.

## [1.16.0] - 2026-11-15

### Aggiunto

- Assemblee: programma dei lavori di ogni convocazione, con ora di inizio,
  ora di fine facoltativa, attività e punti dell'ordine del giorno (anche più
  di uno per riga). Lo preparano i gestori, anche durante i lavori, con la
  copia dalla convocazione precedente; presidenti e segretario lo vedono
  dalla seduta e dal cruscotto, con la riga in corso evidenziata, e lo
  scaricano in PDF su carta intestata.
- Assemblee: sottopunti dei punti dell'ordine del giorno (a, b, …), nella
  pagina dell'ordine del giorno, nel verbale e nella duplicazione
  dell'assemblea.

## [1.15.4] - 2026-11-11

### Modificato

- Voto: i soci leggono «segreteria» al posto di «banco», nella pagina di
  accesso all'urna, nell'email con il codice e nei messaggi di errore
  dell'urna, come nei manuali di voto in app e al seggio.
- Manuali di voto in app e al seggio: nuovo riquadro «Un'urna chiusa non si
  riapre».

## [1.15.3] - 2026-11-11

### Corretto

- Aventi diritto: anche dopo l'inserimento di un nuovo capo (e con «Annulla» o
  «Aggiungi e inseriscine un altro») si torna all'elenco con gli stessi filtri
  di prima.

## [1.15.2] - 2026-11-11

### Modificato

- Foglio presenze: accanto al nome degli AE di gruppo compare «(AE)», accanto
  a quello dell'AE di Zona «(AEZ)».

### Corretto

- Aventi diritto: dopo aver modificato dati, qualifiche o gruppo di un capo si
  torna all'elenco con gli stessi filtri di prima, non più filtrato sul gruppo
  del capo.

## [1.15.1] - 2026-11-11

### Modificato

- Foglio presenze: la colonna «Firma» è sostituita dall'email di ogni avente
  diritto; ogni gruppo inizia un foglio nuovo, e titolo e nome del gruppo si
  ripetono in cima a ogni pagina.

## [1.15.0] - 2026-11-11

### Aggiunto

- Bacheca del voto: l'elenco si scarica come testo, con le indicazioni per
  ricalcolarne l'impronta SHA-256 e confrontarla con quella fissata alla
  registrazione dei risultati.
- Verbale: le note finali si scrivono con un editor (grassetto, corsivo,
  sottolineato, elenchi), senza immagini.

### Modificato

- Variazione del rappresentante legale: il Responsabile di Zona si sceglie fra
  tutti gli aventi diritto, con prima gli eletti della seduta e poi i
  Responsabili di Zona in carica.
- Verbale: «Responsabile di Zona femminile» e «Responsabile di Zona maschile»,
  suggeriti fra tutti gli aventi diritto e precompilati con gli RdZ in carica
  nell'elenco (richiede una migrazione del database, applicata all'avvio).
- Verbale: l'impronta della bacheca non compare più; resta in bacheca.

## [1.14.0] - 2026-11-11

### Aggiunto

- Proiettore dei risultati: oltre a elezioni e ballottaggi si proiettano tutte
  le votazioni chiuse, revoca di un mandato compresa, con favorevoli, contrari,
  astenuti, maggioranza richiesta ed esito («Approvata» o «Respinta»; con
  l'esito palese solo «Approvata a voto palese», senza numeri).

### Modificato

- Revoca di un mandato: su carta si registrano anche le schede nulle e le
  schede bianche contano come astenuti («Astenuti e schede bianche»). Le schede
  nulle compaiono nell'esito, nel verbale e sul proiettore.

## [1.13.0] - 2026-11-11

### Aggiunto

- Votazioni per alzata di mano: esito «Palese». Se alla richiesta non ci sono
  contrari né astenuti, la votazione si chiude approvata senza contare; nella
  pagina, nell'elenco e nel verbale l'esito è «Approvata a voto palese»
  (richiede una migrazione del database, applicata all'avvio).

## [1.12.1] - 2026-11-11

### Modificato

- Votazione: il punto dell'ordine del giorno si collega (o si toglie) dalla
  pagina della votazione in qualsiasi momento, anche a votazione chiusa e ad
  assemblea conclusa.

## [1.12.0] - 2026-11-11

### Aggiunto

- Proiettore dei risultati: dall'elenco delle votazioni si scelgono fino a tre
  elezioni o ballottaggi chiusi e si proiettano affiancati, con i voti di ogni
  candidato, una corona accanto agli eletti, schede bianche e nulle,
  maggioranza richiesta ed eventuale ballottaggio o posto vacante.

## [1.11.1] - 2026-11-11

### Modificato

- Votazioni: nell'elenco il nome della votazione apre la sua pagina; a urna
  aperta il pulsante è «Segui il voto» e l'avviso delle urne aperte collega le
  votazioni e ricorda dove si vede chi ha votato e chi manca.

## [1.11.0] - 2026-11-11

### Aggiunto

- Urne aperte: la pagina della votazione, il cruscotto e il proiettore mostrano,
  aggiornati da soli, quanti hanno votato in app e quanti mancano; pagina della
  votazione e cruscotto anche chi deve ancora votare (il proiettore solo i
  numeri).

### Modificato

- Seggio: la ricevuta torna a restare a schermo 30 secondi; il pulsante di
  chiusura è in evidenza in cima e in fondo alla pagina, anche sul dispositivo
  personale.

## [1.10.1] - 2026-11-11

### Modificato

- Seggio: la ricevuta del voto resta a schermo 10 secondi invece di 30, poi la
  pagina si azzera per il prossimo votante.

## [1.10.0] - 2026-11-11

### Modificato

- Presenze durante le votazioni: chi arriva (o è presente per delega) mentre
  una votazione è aperta vota e si aggiunge ai presenti di quella votazione;
  finché ci sono votazioni aperte non si può annullare una presenza né revocare
  una delega.

## [1.9.0] - 2026-11-11

### Aggiunto

- Votazioni: le elezioni preparate si creano insieme dall'elenco delle
  votazioni e, con il voto in app, se ne aprono subito le urne tutte insieme.

### Modificato

- «Nuova votazione»: il pulsante è «Crea la votazione» e la pagina spiega che
  con il voto in app si vota dopo aver aperto l'urna.

## [1.8.0] - 2026-11-11

### Aggiunto

- Cruscotto come punto centrale della seduta: per chi ne ha il permesso,
  presenze, deleghe, votazioni, seggi, elenco degli aventi diritto, apertura,
  costituzione, chiusura dei lavori e verifica del quorum, senza passare dalla
  pagina della seduta; dopo ogni azione si torna al cruscotto. Il verbale resta
  nella pagina della seduta.

## [1.7.0] - 2026-11-11

### Aggiunto

- Voto in app: più elezioni con l'urna aperta insieme, aperte in un colpo solo
  dall'elenco delle votazioni; chi vota compila tutte le schede nella stessa
  pagina e le conferma una volta sola; le urne si chiudono tutte insieme.
- Cruscotto: «Dichiara validamente costituita» appena il quorum è raggiunto.
- Pagina dell'assemblea ed elenco delle assemblee: collegamento alla seduta
  aperta; dalla seduta e dalle presenze i gestori raggiungono l'elenco degli
  aventi diritto.
- Vista proiettore: logo della Zona e sfondo rosso tenue finché manca il
  quorum, verde tenue quando è raggiunto.

### Modificato

- Presenze: l'AE che ha delegato compare come «Presente per delega» appena il
  delegato è registrato.
- Con la modalità «solo seggi» l'email del codice di voto non contiene il link
  per votare dal telefono.
- Manuali in PDF: icona dei riquadri a sinistra del titolo.

## [1.6.1] - 2026-11-11

### Aggiunto

- Assemblee: titolo facoltativo, scelto alla creazione o alla duplicazione e
  modificabile dalla pagina dell'assemblea.
- Manuali in PDF: manuale di voto in app, manuale di voto al seggio e manuale
  per il banco e i seggi al posto del manuale di voto unico, con il logo della
  Zona in copertina e la palette verde della Zona.

### Corretto

- Autocompletamento di presidenti, segretario, comitato mozioni, scrutatori e
  candidature: la ricerca non restituiva risultati.

## [1.6.0] - 2026-11-11

### Aggiunto

- Voto in app per le elezioni dell'Assemblea di Zona: codice di voto per
  email o al banco, urna da telefono o ai seggi in sala, scrutinio con
  interpretazione dei nomi scritti da parte della commissione elettorale,
  bacheca pubblica con impronta nel verbale e verifica della ricevuta.
- Etichetta 50×80 mm del codice di voto per l'etichettatrice, in PNG e PDF.
- Email degli aventi diritto, con Excel per gruppo da far verificare ai
  capigruppo.
- Preparazione dell'assemblea in anticipo:
  - comitato elettorale scelto fra gli aventi diritto, con account e invito
    di attivazione;
  - presidenti, segretario, comitato mozioni e scrutatori, che precompilano
    il verbale; presidenti e segretario possono vedere i risultati, scrivere
    la discussione dei punti e compilare il verbale;
  - posizioni al voto con posti maschili, femminili e indifferenti, e
    candidature con controllo del sesso;
  - elezioni con quote per sesso nel voto in app, nello scrutinio e nel
    calcolo degli eletti, con ballottaggio fra candidati dello stesso sesso.
- Elenco degli aventi diritto: sesso, sesso ed email mancanti evidenziati,
  riallineamento con l'anagrafica, «Aggiungi dall'anagrafica» per capo o per
  gruppo, selezione di tutti i capi visibili.
- Assemblee con elenco vuoto, assemblee di prova eliminabili con email solo
  su Mailpit, duplicazione di un'assemblea.
- Manuale di voto e manuale di gestione dell'assemblea in PDF, allegati alla
  release.

### Modificato

- Il voto elettronico di Catello si chiama «Voto in app»: votano tutti in
  app, la carta resta per chi ha problemi.
- PDF sulla carta intestata ufficiale della Zona, anche il riepilogo dei
  contributi.
- Email: migrazione alle impostazioni MAILERS di Django 6.1.

## [1.5.0] - 2026-11-10

### Aggiunto

- Assemblee, votazioni e verbali:
  - votazioni con le maggioranze del regolamento dell'Assemblea: deliberazioni
    ed elezioni sui presenti, mozioni d'ordine e nuovi punti all'ordine del
    giorno sui votanti, revoca sugli aventi diritto; voto palese per alzata di
    mano, scrutinio segreto in app e su carta per elezioni e revoca;
  - elezioni per incarico con più posti, ballottaggio fra i due più votati
    (solo su carta) e posti vacanti come da regolamento;
  - maggioranze richieste in tempo reale nel cruscotto e nella vista proiettore;
  - ordine del giorno con i punti tipici del modello nazionale;
  - verbale dell'assemblea in PDF sul modello nazionale, con presidenza,
    numeri del quorum, verifiche, discussione ed esito delle votazioni;
  - verbale di variazione del rappresentante legale (ed eventualmente della
    sede legale) in PDF, con i dati precompilati dall'anagrafica.

### Modificato

- Assemblee: se una verifica non conferma il quorum costitutivo l'Assemblea
  viene dichiarata chiusa; le votazioni precedenti restano valide.

## [1.4.0] - 2026-11-10

### Aggiunto

- Assemblee, il giorno dell'assemblea:
  - apertura della seduta e registrazione delle presenze all'ingresso, anche da
    smartphone, con calcolo del quorum costitutivo; dichiarazione di seduta
    costituita o non costituita e, se serve, seconda e terza convocazione;
  - deleghe degli Assistenti Ecclesiastici con le regole del regolamento
    dell'Assemblea;
  - verifica del quorum durante i lavori con un nuovo appello;
  - cruscotto che si aggiorna da solo con presenti, quorum e votanti in app e su
    carta, vista da proiettare in sala ed elenco dei presenti da abilitare
    nell'app di voto;
  - nel tracciato per l'app di voto, presenza e codice del delegato compilati.

## [1.3.0] - 2026-11-10

### Aggiunto

- Nuovo modulo **Assemblee** (Moduli › Assemblee), per amministratori, segreteria e
  Responsabili di Zona:
  - creazione di un'assemblea autunnale o primaverile con la prima convocazione;
    l'elenco degli aventi diritto si riempie subito dai censiti già in Catello (in
    autunno, per ogni gruppo, i dati dell'anno in corso se già disponibili, altrimenti
    quelli dell'anno precedente);
  - gestione dell'elenco: filtro per gruppo, eliminazione anche di più capi insieme e
    ripristino, trasferimento di gruppo, inserimento dei capi mancanti con provenienza
    (passaggio dal clan, nuovo ingresso, rientro, non nota) ed eventuali incarichi;
  - "Aggiorna gruppo" per allineare un gruppo quando arrivano i suoi dati dell'anno in
    corso, con anteprima delle modifiche;
  - per ogni capo, voto nell'app nazionale o su carta, con la possibilità di passare a
    carta chi era previsto in app e l'elenco di chi va tolto dall'app;
  - tracciato da importare nell'app di voto del Nazionale e foglio presenze in PDF da
    stampare;
  - nomina degli operatori di voto dell'assemblea.

## [1.2.1] - 2026-11-10

### Modificato

- Nel menu laterale le sezioni (Anagrafica, Moduli, Account, Amministrazione) sono
  ora richiudibili e partono chiuse, così il menu occupa meno spazio: si apre da sola
  la sezione della pagina in cui ci si trova, e aprirne un'altra chiude la precedente.
- Con il menu laterale ridotto alle sole icone, sono ora visibili anche le icone delle
  funzioni di Nota Spese.

## [1.2.0] - 2026-11-10

### Modificato

- Nuova veste grafica basata sulla serie 3 del tema AGESCI Campania (Bootstrap 6):
  menu laterale richiudibile, pulsanti, avvisi e moduli aggiornati in tutte le
  pagine. Nel menu laterale le funzioni di un modulo (es. Nota Spese) si aprono
  automaticamente quando si è su una di esse.
- Il piè di pagina mostra ora anche il nome della Zona e dell'associazione.
- Per usare la piattaforma servono browser recenti: Chrome/Edge 130, Firefox 132 o
  Safari 18 (o versioni successive).
- Aggiornati i componenti software della piattaforma.

## [1.1.22] - 2026-09-27

### Corretto

- Nel riepilogo di una campagna Fo.Ca. chiusa/liquidata, il testo non mostra
  più riferimenti alle variabili interne della formula ("(N)", "(B/N)").
- Tutti gli importi delle pagine di campagna Fo.Ca. mostrano ora il simbolo
  €, incluso il campo "Quota versata" durante l'inserimento di una
  partecipazione.

### Aggiunto

- Nel riepilogo di campagna, la "Quota proporzionale per partecipante" è
  ora accompagnata dalla "Quota erogata per partecipante" quando il tetto
  per partecipazione riduce l'importo effettivo.

## [1.1.21] - 2026-09-27

### Modificato

- Rinnovata la veste grafica della piattaforma: nuovo layout con menu
  laterale, intestazione e componenti nativi, più chiaro e coerente su
  desktop e mobile.
- Nell'elenco campagne Fo.Ca., la campagna in evidenza ha ora un riquadro più
  sobrio (bordo colorato) invece del blocco a tinta unita.

### Aggiunto

- In "Nuova nota spese", chi gestisce le note ora può cercare il beneficiario
  digitando nome, cognome o gruppo, invece di dover conoscere a memoria il
  codice socio.

### Corretto

- Le tabelle troppo larghe per lo schermo (su mobile o a bassa risoluzione)
  ora si possono scorrere invece di risultare tagliate.
- Nell'export "Visualizza anagrafica", le colonne Gruppo censimento/Gruppo
  servizio mostrano il nome del gruppo invece del codice.
- Il banner "stai operando per conto di" durante un'impersonificazione è ora
  visibile subito, non solo scorrendo la pagina fino in fondo.

## [1.1.20] - 2026-09-25

### Modificato

- Nel menu "Moduli", "Nota Spese" è ora un'unica voce (prima erano 4 voci
  separate: Note spese, Verifica note spese, Eventi, Esporta note spese),
  con una pagina di accesso dedicata e le singole funzioni raggiungibili da
  lì o come sottovoci della barra laterale. Il percorso mostrato in cima
  alla pagina (breadcrumb) segue la stessa struttura.

## [1.1.19] - 2026-09-24

### Aggiunto

- Nuovo modulo "Nota Spese": i capi possono compilare e inviare note spese
  digitali per il rimborso di spese sostenute per conto del gruppo/zona,
  documentali o chilometriche (calcolo automatico su tariffa e distanza, con
  segnalazione di eventuali doppioni). Le note passano da bozza a verifica e
  approvazione dei gestori, fino alla liquidazione; ogni nota può avere fino a
  10 giustificativi allegati per riga. Notifiche puntuali e promemoria al
  capo, report periodico ai gestori, esportazione PDF della nota e replica
  automatica dei documenti su Google Drive.
- Possibilità di riaprire una campagna Contributo Fo.Ca. già in valutazione,
  per correggere un errore scoperto durante la valutazione senza dover
  ricreare la campagna.
- Breadcrumb di navigazione su tutte le pagine del modulo Contributo Fo.Ca.
- Nell'elenco campagne Fo.Ca., l'ultima campagna è ora messa in evidenza in
  cima alla pagina.
- Nella tabella di valutazione delle partecipazioni Fo.Ca., ora sono visibili
  anche la descrizione libera per la tipologia "Altro" e il motivo di un
  eventuale respingimento.

### Corretto

- I pulsanti "Impostazioni" e "Nuova campagna" nell'elenco campagne Fo.Ca. non
  compaiono più a chi non ha il permesso per usarli.
- Lo stato "semaforo" del riepilogo gruppi per campagna ora segue
  correttamente le regole previste: l'attivazione dell'account non incide più
  sullo stato, e la dichiarazione "nessun rimborso richiesto" da parte di un
  gruppo prevale sempre, anche senza IBAN caricato.

## [1.1.18] - 2026-09-13

### Aggiunto

- Riepilogo gruppi per campagna: una tabella, per Amministratore/Segreteria/
  RdZ e capigruppo, con lo stato di invio del contributo Fo.Ca. di ogni
  gruppo (account attivato, IBAN caricato, capi inseriti, stato complessivo
  con semaforo). Un gruppo senza capi da rimborsare può dichiararlo
  esplicitamente ("nessun rimborso richiesto").
- Pulizia periodica delle sessioni scadute in produzione: le sessioni ormai
  inutilizzabili non restavano più visibili a tempo indeterminato
  nell'elenco "Sessioni utente".

## [1.1.17] - 2026-09-11

### Aggiunto

- Login con passkey (WebAuthn) per i ruoli Amministratore e Segreteria: la
  passkey sostituisce il secondo fattore TOTP, restano i codici di recupero
  come ripiego in caso di perdita del dispositivo. Il ruolo RDZ resta
  vincolato al solo TOTP.

### Sicurezza

- Il codice di attivazione account non compare più nell'URL del link inviato
  via email: restava altrimenti nei log del server/proxy e nella cronologia
  del browser. Il codice resta comunque leggibile in chiaro nel corpo
  dell'email.

## [1.1.16] - 2026-09-09

### Aggiunto

- Timeout di sessione per inattività: un utente autenticato viene
  disconnesso automaticamente dopo un periodo di inattività configurabile
  da interfaccia (Impostazioni di piattaforma), di default 60 minuti.
