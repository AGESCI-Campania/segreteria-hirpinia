# CLAUDE.md — Catello (AGESCI Zona Hirpinia)

Riferimento operativo per Claude Code su questo repository.
**Il documento di progettazione è `docs/Catello_Progettazione.md` ed è la fonte di
verità.** Questo file contiene i vincoli di lavoro, non le specifiche.

---

## Vincoli non negoziabili

### 1. Anti-confabulazione

- **Verifica prima di modificare.** Prima di toccare qualsiasi cosa, controlla lo stato
  reale del codice con `rg`/`grep`. Non assumere che un modello, un campo o una funzione
  esistano perché "dovrebbero".
- **Dichiara le inferenze.** Se stai deducendo qualcosa invece di leggerlo, scrivilo
  esplicitamente nella risposta. Non presentare una supposizione come un fatto.
- **Se i dati non bastano, dillo.** Meglio "non posso determinarlo dal codice
  disponibile" che una risposta plausibile e inventata.
- **Non inventare valori dai dati.** Se un valore importato non corrisponde a un
  vocabolario atteso, va nel report anomalie — mai normalizzato per somiglianza, mai
  "corretto" indovinando.

### 2. Lingua

- Interazione, commit message e documentazione: **italiano**.
- Codice di dominio (modelli, campi, label, testi utente): **italiano**
  (`Gruppo`, `Capo`, `quota_versata`, `Partecipazione`).
- Identificatori tecnici generici: inglese (`get_queryset`, `save`, `parse_pdf`).
- **Nessun riferimento a milestone (`M8`, `M15`) o a codici di decisione
  (`D-10`, `D-24/A-10`) in un testo mostrato all'utente**: template HTML, `help_text`/
  `label`/`choices` dei model e form field, messaggi `ValidationError`/
  `PermissionDenied`, messaggi di `AnomaliaRiga` nei report di import. Nei **docstring**
  e nei **commenti** `#` restano invece corretti (sono la traccia verso
  `docs/Catello_Progettazione.md` per chi legge il codice). I messaggi
  `ValidationError`/`PermissionDenied` del service layer passano da
  `apps/core/messaggi.py::messaggio_utente()`/`messaggi_per_campo()` prima di
  arrivare a una view (issue GitHub #4): ripuliscono i codici `D-NN`/`A-NN` in coda
  al messaggio, ma **non** i codici `M-NN` (di proposito: sono milestone, non
  decisioni) e **non** `help_text`/`choices` dei model field, mai instradati da lì —
  su questi ultimi il codice va tolto direttamente dalla stringa sorgente, e se il
  campo cambia va rigenerata la migrazione.

### 3. Licenza e attribuzione

MIT, copyright Andrea Bruno. Ogni nuovo file sostanziale non deve contraddire
`LICENSE`. Non aggiungere intestazioni di licenza per file.

### 4. Ambiente

- `uv` per le dipendenze — **mai** `pip install` diretto.
- `mise` per i task: `mise run dev`, `mise run test`, `mise run lint`.
- Python ≥ 3.14, Django ≥ 6.0, PostgreSQL ≥ 17.
- Docker: in sviluppo solo il database gira sempre (`compose.yaml`); Mailpit è nello
  stesso file ma va avviato esplicitamente con `mise run mailpit-up` (=
  `docker compose up -d mailpit`), mai con un `docker compose up -d`/`mise run db-up`
  qualunque — `mise run mailpit-down` per fermarlo. In produzione tutto tranne il
  reverse proxy (`compose.prod.yaml`), Mailpit compreso ma dietro il profilo Compose
  `mailpit`: si avvia solo con `docker compose -f compose.prod.yaml up -d mailpit`
  (mai con l'`up -d --build` del deploy normale, che lo salta). Guida completa in
  `docs/docker.md`, vincoli operativi in [Docker e deploy](#docker-e-deploy) più sotto.

---

## Regole di implementazione

### Service layer unico

Queste funzioni sono l'**unica** fonte di verità. View, export, comandi di gestione e
futura API devono chiamarle, mai reimplementarne la logica:

| Funzione | Responsabilità |
| --- | --- |
| `apps/contributi/calcolo.py` | Calcolo degli importi (D-10) |
| `apps/contributi/visibilita.py::partecipazioni_visibili()` | Chi vede cosa (D-13) |
| `apps/accounts/permessi.py::ruoli_effettivi()` | Ruoli + deleghe non scadute (D-04) |

Se ti accorgi di stare scrivendo una seconda volta la stessa regola, fermati: va estratta
nel service layer.

### Campi e valori in arrivo

- **Ogni campo di testo di un form dichiara `max_length`**: un test scorre tutti i form, le
  eccezioni motivate stanno in `test_limiti_campi.py`. Limite e contatore li mostra
  `static/js/limiti-campi.js`, caricato da `base.html`: non scriverli nei template. Le pagine
  pubbliche del voto non lo caricano (D-71).
- I formati brevi (CAP, provincia, codice fiscale) stanno in `apps/core/validatori.py`, nei form e
  mai nei modelli, con `FormatoSeCambiatoMixin`: un vecchio dato fuori formato non deve impedire di
  salvare. Nessuna correzione automatica.
- Un valore letto da `request.POST`/`GET` senza form passa da `apps/core/richiesta.py`
  (`id_o_404`, `codice_o_404`, `interi_validi`, `verifica_testo`), mai `int()` o `isdigit()`. I due
  `test_valori_ostili.py` (core e pattuglie) provano ogni pagina con valori impossibili.
- Verso un `next` già verificato si usa `HttpResponseRedirect`, non `redirect()`, che cerca una
  pagina con quel nome.

### Denaro

- **Sempre `Decimal`**, mai `float`, in nessun punto della catena.
- Arrotondamento: `ROUND_DOWN` a 2 decimali, solo nel punto finale indicato in D-10.
- Ogni funzione di calcolo deve avere test con: divisione non esatta (es. 1000/30),
  tetto per partecipazione raggiunto, quota versata inferiore al proporzionale,
  `N = 0`, budget nullo.

### Importazioni

- Sempre dentro `transaction.atomic`.
- Sempre idempotenti: rieseguire lo stesso file non deve cambiare lo stato.
- Sempre con report anomalie persistito e scaricabile.
- La logica di parsing sta in una **funzione pura**, chiamata dalla view. Non scrivere
  logica di importazione dentro una view: preclude il passaggio ad asincrono.

### Importazioni con perimetro e cancellazioni

- Il perimetro per ruolo del caricamento partecipazioni (D-21) è un **controllo di
  sicurezza**: una riga fuori perimetro è un errore bloccante segnalato, mai una riga
  scartata in silenzio. Il controllo si fa contro il `CensimentoCapo` dell'anno, non
  contro il gruppo indicato nel file.
- Ogni import massivo ha due fasi: anteprima e conferma. Nessuna scrittura prima della
  conferma esplicita.
- **Non cancellare mai capi automaticamente** (D-22). Assente dall'import = `attivo`
  a `False`, reversibile. `Partecipazione.capo` è `PROTECT`: se una cancellazione
  solleva `ProtectedError`, è il comportamento voluto, non un bug da aggirare.
- La disattivazione si applica solo ai gruppi presenti nel file importato, e solo ai capi
  assenti da **tutte** le righe: chi compare sotto un altro ordinale si è trasferito
  (D-29), non è uscito.
- **Censimento e servizio sono gruppi diversi (D-34).** `CensimentoCapo.gruppo` viene
  dal CSV anagrafico; `IncaricoUnita.gruppo_servizio` viene solo dall'autorizzazione.
  Di un censimento confermato l'import delle autorizzazioni cambia **solo il gruppo**, con la
  regola qui sotto; gli altri li crea `provvisorio=True` (D-75).
- **A parità di anno vince l'autorizzazione** (decisione di Andrea, corregge D-34): la regola è
  solo in `presenza.py::GruppiSecondoAutorizzazioni`, usata da **entrambi** gli import. Non
  toglierne le condizioni: senza l'autorizzazione del gruppo di censimento non si distingue un
  trasferimento da un servizio altrove.
- **Censimento provvisorio (D-75)**: capo e censimento nati dall'autorizzazione, in attesa della
  ricerca soci. Dove conta il censimento vero (contributi, assemblee, note spese) si usa sempre
  `CensimentoCapo.objects.confermati()`. `Capo.nome` può essere vuoto: con più di due parole il
  nome del PDF non si divide, mai indovinare.
- **Chi è attivo ma non è nell'autorizzazione resta attivo in «Senza incarichi»**
  (`presenza.senza_incarichi()`): disattiva solo la ricerca soci. Uscita e rientro solo da
  `apps/anagrafica/disattivazione.py`, mai un `update(attivo=...)`: chiude account, ruoli,
  deleghe e nomine. I capi disattivati si vedono solo in «Archivio capi»: ogni nuova ricerca o
  elenco filtra `capo__attivo=True`.
- **Incarichi esterni a zona o regione (D-78)**: solo da `apps/anagrafica/incarichi_esterni.py`,
  modello a parte (`IncaricoEsterno`) perché quel gruppo non esiste in piattaforma. Tolgono da
  «Senza incarichi» e si vedono in anagrafica: non danno ruoli, branca, pattuglie o mailing list.
  Valgono per l'anno: si legge sempre con `in_vigore(anno)`.
- **Tirocinanti Fo.Ca. (D-76)**: chi è in tirocinio, le decisioni e le correzioni del livello
  passano solo da `apps/anagrafica/tirocinio.py`; pagina ed esportazioni non ripetono la regola.
  Le decisioni si annullano, non si cancellano. `CensimentoCapo.livello_foca_manuale` segna un
  livello indicato a mano, anche da un capogruppo: **chi legge `livello_foca` per concedere
  qualcosa deve guardarlo** (per il Comitato vale come non noto, `pattuglie/nomine.py`).
  L'autorizzazione dello stesso anno non lo sovrascrive, la ricerca soci sempre. L'anno di ingresso
  (`ingresso_coca`) lo dà la ricerca soci; finché manca, l'autorizzazione. L'accesso degli
  incaricati Fo.Ca. passa solo da `pattuglie/permessi.py::gestisce_foca()`.
- Comparire nell'autorizzazione di un altro gruppo, da solo, significa prestarvi servizio, non
  essersi trasferiti.
- **La conferma di un'importazione passa da `views.py::_una_conferma_alla_volta()`**: senza, un
  doppio clic importa due volte e la seconda toglie gli incarichi ai capi appena creati.
- Un capo può avere incarichi attivi in più gruppi: nessuna query deve assumerne uno solo.
- **La competenza sul contributo segue il censimento, non il servizio** (D-34). Il gruppo
  di servizio gestisce gli incarichi, non inserisce partecipazioni.
- La ricerca di un capo censito altrove è **solo per codice socio esatto**: niente ricerca
  per cognome, niente elenco sfogliabile, niente autocompletamento. Restituisce nome,
  cognome e gruppo di censimento, mai recapiti.
- **`Capo` non ha il campo `gruppo`.** Il gruppo di un capo esiste solo relativamente a
  un anno, in `CensimentoCapo`. Se stai scrivendo `capo.gruppo`, il modello ti sta
  dicendo che manca l'anno.
- `Partecipazione.gruppo` **si aggiorna** quando il capo si trasferisce: il contributo
  segue il capo (D-29). Ogni ri-attribuzione va tracciata con il gruppo di provenienza.
- **Non congelare i totali per gruppo.** Alla chiusura si congelano gli importi per
  partecipazione; il totale di gruppo e il file bonifici si calcolano alla generazione.
  Un aggregato congelato impedirebbe di spostare il versamento (D-29).
- Un respingimento senza causale non deve essere possibile, in nessun percorso, nemmeno
  in quelli automatici (D-24).
- Disattivando un gruppo, l'ordine è sempre: **prima** ri-attribuire le partecipazioni dei
  capi trasferiti, **poi** respingere o non pagare il resto. Invertirlo penalizza capi che
  sono già in un gruppo attivo (D-24).
- Una disattivazione a campagna `CHIUSA` **non ricalcola** gli importi degli altri gruppi:
  la somma non erogata va nel residuo. A `LIQUIDATA` non si tocca nulla.
- L'import **sincronizza** il ruolo `CG`, che è derivato dall'incarico (D-30): apertura,
  chiusura sul gruppo di provenienza in caso di trasferimento, e revoca a cascata delle
  deleghe che ne discendono. Chiusura significa `data_fine` valorizzata, **mai** delete.
- L'import **non tocca** i ruoli amministrativi (`ADMIN`, `SEGRETERIA`, `RDZ`, `MCZ`,
  `CGZ`, `AEZ`, `IABZ`, `ISZ`): non dipendono dal gruppo di appartenenza.
- «A disposizione» (D-31) è un flag **derivato** su `CensimentoCapo`, ricalcolato da zero
  a ogni import, a ogni assegnazione manuale e a ogni trasferimento rilevato. Non creare
  record sintetici in `IncaricoUnita` con funzione `A_DISPOSIZIONE`. Nell'export anagrafica
  (D-23) i capi «a disposizione» mostrano comunque unità «COMUNITA' CAPI» e branca Co.Ca.
  (`BrancaUnita.ADULTI`): è un valore convenzionale calcolato in `esportazione.py`, non un
  `IncaricoUnita` reale.
- La mappatura unità → branca (`_branca()` in `parser/autorizzazioni.py`, D-08/§5.3) è:
  BRANCO/CERCHIO → L/C, REPARTO → E/G, CLAN/FUOCO → R/S, COMUNITA (CAPI) → Adulti/Co.Ca.
  Un capo può avere più incarichi in branche diverse contemporaneamente: Co.Ca. emerge
  solo quando non c'è **nessun altro** incarico attivo nell'anno (coincide con «a
  disposizione»), mai come branca assegnata "di default" in presenza di altri incarichi.
- Gli incarichi non si cancellano: si cessano (`cessato_il`). «Attivo» significa sempre
  `cessato_il__isnull=True` — filtro obbligatorio in ogni query su `IncaricoUnita`.
- L'autorizzazione importata **sostituisce** gli incarichi manuali di quel gruppo per
  quell'anno (D-32). Il manuale è un ponte, non una fonte concorrente: non scrivere
  logica che lo preservi. La sostituzione resta automatica, ma non silenziosa: l'anteprima
  segnala con un avviso (non bloccante) ogni incarico manuale che verrà sostituito, prima
  della conferma esplicita già prevista dal flusso a due fasi.
- **D-09, snapshot delle autorizzazioni**: un PDF con `data_aggiornamento` **strettamente
  precedente** a `Gruppo.data_autorizzazione` viene scartato; **uguale** viene applicato
  (reimport dello stesso snapshot, deve sovrascrivere senza errore). Solo l'anteriorità
  stretta è un errore bloccante.
- **Non assumere un solo account per gruppo**: il limite è `Gruppo.account_consentiti`,
  e la Comitato di Zona ne ha due (D-33).

### Ricerca soci: tre perimetri distinti, non unificare

Esistono tre endpoint/funzioni di ricerca soci, ciascuno con perimetro e finalità diversi
per decisione esplicita di prodotto. Non riusare l'uno al posto dell'altro, non fonderli
"per DRY": la differenza è la regola, non una duplicazione accidentale.

| | `cerca_capo_per_codice_socio` (D-34) | `RicercaSociAutocompleteView` (M7) | `PartecipazioniRicercaSociAutocompleteView` (M14) |
| --- | --- | --- | --- |
| File | `apps/anagrafica/incarichi.py` | `apps/anagrafica/views.py` | `apps/contributi/views.py` |
| Usato da | "Cerca capo censito altrove" (Gestione gruppo) | Assegnazione incarico manuale | Inserimento manuale partecipazione |
| Perimetro | Nessuno: cerca su tutta l'anagrafica | Tutti i gruppi (non `gruppi_visibili`), per decisione utente | `gruppi_visibili(utente, anno)`, **esclude E9001** (A-8) |
| Match | Solo codice socio **esatto** | Nome, cognome, gruppo, codice socio (parziale) | Nome, cognome, gruppo, codice socio (parziale) |
| Elenco sfogliabile | **No** | Sì | Sì |
| Campi restituiti | Nome, cognome, gruppo di censimento — mai recapiti | Nome, cognome, gruppo (+ `gruppo_codice` per precompilare) | Nome, cognome, gruppo |

Punti da non confondere:
- Il perimetro di D-34 e quello di M14 sembrano simili (entrambi legati al censimento) ma
  non coincidono: D-34 non ha perimetro di gruppo perché è pensato per capi già fuori dal
  perimetro dell'utente (per questo niente elenco, solo match esatto); M14 filtra invece su
  `gruppi_visibili()` perché l'inserimento partecipazioni deve restare dentro il perimetro
  di chi inserisce.
- M7 è l'unico dei tre a coprire esplicitamente **tutti** i gruppi indipendentemente dal
  ruolo di chi cerca: è una decisione di prodotto della milestone, non un'omissione del
  filtro di perimetro.
- Solo M14 esclude E9001 esplicitamente (i censiti in Comitato di Zona non generano
  contributo, A-8): non è un caso che gli altri due non lo facciano, dato che la ricerca
  capo/incarico non ha lo stesso vincolo.

Un **quinto perimetro**, anch'esso da non unificare: `apps/pattuglie/ricerca.py::cerca_capi()`
(nomina nell'organigramma), solo per chi gestisce l'organigramma, tutti i capi attivi della
Zona, Comitato compreso, con l'ultimo censimento disponibile; match parziale su nome,
cognome, gruppo e codice socio, mai recapiti.

Un **quarto perimetro**, anch'esso distinto e da non unificare:
`AggiungiDaAnagraficaCercaView` (`apps/assemblee/views.py`, «Aggiungi dall'anagrafica»
nell'elenco di un'assemblea): solo gestori, solo i censiti che
`elenco.censiti_aggiungibili()` ammette (anni dell'import, anno scelto gruppo per gruppo,
Comitato compreso, non ancora in elenco), match parziale su nome, cognome, gruppo e
codice socio, restituisce nome, cognome, gruppo e codice socio, mai recapiti.

### Ruoli, perimetro, impersonificazione

- **Un ruolo alla volta (D-73).** Un permesso si chiede sempre a `ruoli_effettivi()` (o a
  `tipi_ruolo_effettivi()`/`gruppi_visibili()`), che nelle pagine restituisce solo il ruolo in
  uso. `tutti_i_ruoli()` serve solo a ciò che non dipende dalla scelta: secondo fattore, elenco
  delle scelte, ruoli delegabili. Usarla per un permesso riapre la somma dei ruoli. Ordine,
  elenco e scelta stanno solo in `apps/accounts/ruolo_in_uso.py`; le viste non controllano mai il
  ruolo in uso da sole.
- **Mai leggere `is_superuser`** fuori da `permessi.vale_da_superutente()`: la scorciatoia vale
  solo senza un ruolo in uso o operando da `ADMIN` diretto (un test lo verifica). Django admin fa
  eccezione: dipende da `is_staff`, non dal ruolo in uso.
- Un accesso che nasce da una **nomina** passa da `pattuglie/permessi.py::
  _nomine_che_contano()`: conta se l'incarico non dà un ruolo, se è quello in uso, o se l'utente
  non lo possiede. Una query diretta su `NominaZona` per un permesso riaprirebbe il Comitato a
  chi opera da capogruppo.
- **Mai ricavare il perimetro da `utente.gruppo`.** Quel campo identifica l'account
  funzionale, non i gruppi su cui l'utente può operare: si usa sempre
  `gruppi_visibili(utente, anno)`. Un utente può avere più ruoli e più deleghe (D-28).
- **Mai leggere `Gruppo.attivo`**: non esiste. Lo stato è per anno associativo, si
  ottiene solo da `Gruppo.e_attivo(anno)` (D-24).
- La revoca o la scadenza di un ruolo deve revocare a cascata le sue deleghe (D-26).
  Se stai scrivendo un filtro sulle deleghe che non guarda il ruolo di origine, manca
  quel pezzo.
- **La revoca di un ruolo esplicito (RDZ/ADMIN/SEGRETERIA/ecc.) passa sempre da
  `apps/accounts/ruoli.py::revoca_ruolo_esplicito()`** (D-35), mai da una scrittura
  diretta di `Ruolo.attivo`/`data_fine` in una view o da Django admin: è l'unico punto
  che fa la cascata sulle deleghe e, per RDZ, sul `CG` derivato di E9001
  (`sincronizza_cg_comitato_zona`). Un `Ruolo(origine=DERIVATO)` non si revoca mai da
  qui: si chiude da solo quando cessa la condizione che lo genera
  (`sincronizza_ruoli_cg`/`sincronizza_cg_comitato_zona`/`sincronizza_ruoli_nomina`).
- **Un CG ha ruolo attivo su un solo gruppo reale** (D-35); l'unica eccezione è il `CG`
  derivato su `E9001` per chi ha ruolo `RDZ` diretto, che può coesistere col `CG` del
  proprio gruppo di censimento. Non scrivere codice che assuma un CG possa avere più di
  un gruppo reale contemporaneamente.
- Le azioni precluse in impersonificazione (D-27) si verificano nel service layer, non
  nel template: nascondere un pulsante non è un controllo di accesso.
- Ogni azione compiuta in impersonificazione registra **due** identità, quella
  impersonata e quella reale.

### Codici monouso

- L'OTP di attivazione (D-20) si salva **solo come hash**, mai in chiaro, nemmeno
  temporaneamente e nemmeno nei log.
- Monouso, con scadenza; un nuovo invito revoca il precedente; tentativi limitati.
- Il codice consente di impostare la password, non di autenticarsi: non concede alcun
  permesso prima che la password sia stata impostata.

### Dati sensibili

Anagrafiche, PDF di autorizzazione e CSV di BuonaStrada contengono dati personali di
minori e adulti: non vanno versionati, non vanno allegati a issue, non vanno inclusi
nelle fixture di test.

`Gruppo.iban` e `Gruppo.intestazione_conto`:

- mai in log applicativi, mai in messaggi di errore, mai in export non bancari;
- mai in viste di elenco;
- ogni modifica tracciata da `django-auditlog`.

### Email

- Il provider si sceglie **solo** con `EMAIL_PROVIDER`, che `base.py` traduce in `MAILERS`
  (Django 6.1) con `apps/core/email/__init__.py::configurazione_mailer()`. Non scrivere
  mai `MAILERS` a mano nei settings d'ambiente, non reintrodurre `EMAIL_BACKEND`/
  `EMAIL_HOST`/`EMAIL_TIMEOUT`… come impostazioni (con `MAILERS` Django rifiuta di
  avviarsi), non usare `get_connection()` né `send(fail_silently=...)` (deprecati: un
  errore d'invio si intercetta con try/except, come in `invia_email_template()`), e
  non introdurre `if provider == ...` nel codice applicativo: allauth e le view usano
  `django.core.mail` e basta. **Unica eccezione dichiarata**:
  `apps/core/email/override.py::MailpitOverridableBackend`, mailer `default` di
  `config/settings/prod.py` (mai di `base.py`/`dev.py`), che a ogni invio delega
  all'alias `provider` (`EMAIL_PROVIDER`) o all'alias `mailpit` in base al flag
  `ImpostazioniPiattaforma.email_su_mailpit`; quei due alias li usa solo lui. È
  confinata a quel solo modulo: nessun'altra view o service layer legge mai quel flag. Dettagli e rischi operativi in
  `docs/email/mailpit-override-produzione.md`. Estensione dichiarata per le **assemblee
  di prova «solo Mailpit»**: `invia_email_template(solo_mailpit=True, etichette=...)`
  mette sul messaggio solo un contrassegno (`override.HEADER_SOLO_MAILPIT`) e i tag di
  Mailpit; è sempre `override.py` a mandarlo all'alias `mailpit` (con errore, mai invio
  reale, se Mailpit non è configurato). I chiamanti passano gli argomenti di
  `apps/assemblee/prova.py::opzioni_invio()`, mai un `if` sul provider. La lettura dei
  messaggi dall'API di Mailpit (`EMAIL_MAILPIT_API_URL`) vive solo in
  `apps/core/email/mailpit_api.py`, per la pagina delle email delle assemblee di prova.
- I backend Gmail e Graph estendono `apps/core/email/base.py::ApiEmailBackend` e
  implementano solo `_richiedi_token()` e `_invia_mime()`. Se stai riscrivendo la
  conversione MIME o la gestione di `fail_silently`, sei nel posto sbagliato.
- **Mai loggare token, segreti client, chiavi JSON o il corpo dei messaggi.** In caso di
  errore si registrano provider, numero di destinatari ed eccezione, nient'altro.
- Le dipendenze dei provider sono extra opzionali (`--extra gmail`, `--extra microsoft`):
  non spostarle fra le dipendenze obbligatorie.
- I test usano il provider `locmem`. Nessun test deve inviare email reali.
- **Il contenuto delle 6 email applicative passa da `TemplateEmail` (M8), mai più
  `render_to_string` + `send_mail` diretti.** Unico punto di invio:
  `apps/core/invio_email.py::invia_email_template()`. Il corpo (`corpo_html`/
  `corpo_testo`) è renderizzato con il motore ridotto di `apps/core/template_email.py`
  (solo placeholder `{{ variabile }}`, **mai** tag Django `{% %}`, perché il contenuto
  arriva da un form via interfaccia): non usare mai il motore template completo di
  Django su `corpo_html`/`corpo_testo`. Il fallback quando il record manca/è vuoto legge
  la sorgente grezza dei file `.txt` esistenti (mai renderizzata con l'autoescape di
  Django, che romperebbe gli URL con `&` nella querystring) con lo stesso motore ridotto.
  `corpo_html` va sempre sanitizzato con `apps/core/invio_email.py::sanifica_html()`
  (bleach) prima dell'invio.
- **Placeholder obbligatori** (regola generale, dopo l'Assemblea di Zona del 22/11/2026):
  se un'email serve a un'azione solo grazie a un dato (il codice di voto, il link di
  attivazione…), quel placeholder va in `apps/core/template_email.py::
  PLACEHOLDER_OBBLIGATORI` (gruppi di alternative: `elenco` o `elenco_html`). La regola è
  una sola, `apps/core/invio_email.py::problemi_corpi()`: un placeholder per gruppo nel
  testo e, se c'è, nell'HTML. Il salvataggio del template (`TemplateEmailForm.clean()`) la
  applica sempre; **l'azione che invia l'email non procede** con
  `verifica_template()`, chiamata prima di scrivere, solo dove senza l'email resterebbe
  qualcosa di inutilizzabile: invito (`inviti.verifica_template_invito()`, anche nel
  recupero, prima di cercare l'invito per non rivelare gli indirizzi censiti, e nella
  delega a un nuovo account), codice di voto (`registra_presenza()`, `codici.invia()`),
  rilievo e respingimento delle note spese. Promemoria, report ai gestori e nomina si
  proteggono solo al salvataggio; le email solo informative non hanno obbligatori. Ogni
  nuovo template email deve dichiarare i suoi placeholder obbligatori, decisi con Andrea. Supera, solo per questi placeholder, la decisione
  precedente «un placeholder mancante non blocca mai»: resta vera per tutti gli altri, e
  `invia_email_template()`/`sostituisci_placeholder()` continuano a non bloccare mai
  l'invio (un placeholder sconosciuto diventa vuoto, il template vuoto usa il testo
  predefinito). Si blocca prima, l'azione o il salvataggio del template, mai l'invio a
  metà di un'azione già fatta. Quali placeholder sono indispensabili si decide email per
  email con Andrea, non per deduzione. Un HTML che non mostra nulla
  (`html_senza_contenuto()`) non si invia, nemmeno con la sola firma: i programmi di
  posta lo mostrerebbero al posto del testo.
- **`config/settings/prod.py` blocca l'avvio se `EMAIL_PROVIDER` è `console` o
  `locmem`** (`ImproperlyConfigured`, subito dopo `DEBUG = False`): non è codice morto
  né una ridondanza col controllo di `base.py` su `EMAIL_USE_TLS`/`EMAIL_USE_SSL` — è
  un vincolo distinto, non rimuoverlo né spostarlo in `base.py` (dev/test lo usano
  legittimamente). Test in `apps/core/tests/test_settings_prod.py`.

### Assemblee (D-70)

Regole complete in D-70 del documento di progettazione. Qui solo ciò che il codice non
deve violare:
- **L'elenco degli aventi diritto è separato dall'anagrafica**: il modulo non scrive mai
  `Capo`, `CensimentoCapo` o `IncaricoUnita`. Un capo dell'elenco può non avere codice
  socio. Le eliminazioni dall'elenco sono reversibili e tracciate, non sono uscite
  dall'associazione (D-22).
- **Le soglie di voto si applicano alla lettera dal regolamento** (tabella in D-70): non
  "migliorarle", non renderle configurabili. Base delle elezioni e delle deliberazioni
  sono i **presenti** (art. 14 e 18), non i votanti; solo le mozioni d'ordine usano i
  votanti (art. 13), solo la revoca gli aventi diritto (art. 19). Il ballottaggio è solo
  cartaceo con l'app del Nazionale, anche in app con il voto di Catello (D-71). Il calcolo vive in un'unica funzione di service layer: view, PDF e verbali la
  chiamano, non la reimplementano.
- **Voto in app o su carta** si decide in un solo punto (`elenco.calcola_vota_in_app()`;
  con il voto di Catello vale la regola di D-71), per codice socio contro i
  censiti della Zona dell'anno da cui è importato il gruppo (autunnale: anno scelto
  gruppo per gruppo), più il passaggio manuale a carta; nel tracciato il gruppo è quello
  di origine, anche dopo un trasferimento.
- **Dati dei capi nell'elenco** (`docs/plan_preparazione_assemblea.md`, D6–D21): sesso
  (`AventeDiritto.sesso`) ed email si prendono dall'anagrafica e si correggono nel modulo
  (`email_corretta`/`sesso_corretto`), che non scrive mai l'anagrafica; il riallineamento
  (`elenco.applica_riallinea()`, anche dentro `ripristina()`) non sovrascrive le
  correzioni né i trasferimenti fatti a mano. Il sesso dell'anagrafica vale solo se è
  `M`/`F` (`elenco.sesso_da_capo()`): un altro valore resta non noto, mai normalizzato.
- **Posizioni al voto e candidature** (R1–R2): solo da `apps/assemblee/candidature.py`.
  Posti maschili + femminili + indifferenti; il sesso di una candidatura di un avente è
  **sempre quello dell'elenco** (si corregge lì, mai sulla candidatura). I controlli sul
  sesso sono avvisi (`candidature.avvisi()`), con un'unica eccezione bloccante:
  un'elezione con quote non si apre senza il sesso di ogni candidato
  (`candidature.verifica_apribile()`, chiamata da `votazioni.apri_votazione(posizione=...)`,
  che resta l'unico punto di apertura). Le quote si copiano su `Votazione`/`Candidato`
  all'apertura: urna (`valida_scelte()`), scrutinio (`_scheda_interpretata()`) ed esito
  (`votazioni.esito()`) le leggono da lì, non dalla posizione; con le quote un nome scritto
  porta il sesso dichiarato (`Scelte.sessi_liberi`, nella `Scheda` come `sessi_liberi`) e
  non conta se la commissione lo attribuisce a una persona dell'altro sesso.
- **Assemblee di prova** (`Assemblea.di_prova`, D22): il flag si sceglie **solo alla
  creazione** (in admin è in sola lettura) ed è l'unica condizione per eliminare
  un'assemblea (`apps/assemblee/prova.py::elimina()`); non renderlo modificabile.
- **Comitato elettorale** (ex «operatori di voto», modello `OperatoreVoto`): si nomina
  solo da `apps/assemblee/comitato.py`, fra gli aventi diritto dell'elenco. L'account
  creato per un componente nasce **senza password** e passa dall'invito di D-20, mai una
  password generata o inviata in chiaro; `utente` vuoto = componente senza accesso, solo
  nel verbale. L'autocompletamento (`ComitatoAutocompleteView`, anche con
  `?per=incarichi` per presidenza e comitati) cerca solo nell'elenco dell'assemblea e non
  è una ricerca soci sull'anagrafica: non riusarlo fuori dalla pagina dell'assemblea.
- **Ufficio di presidenza e comitato mozioni** (R4): solo da
  `apps/assemblee/presidenza.py`, fra gli aventi diritto dell'elenco (`IncaricoAssemblea`).
  Al massimo due presidenti di sesso diverso, un segretario, tre membri del comitato
  mozioni, due scrutatori scelti fra il comitato elettorale. Solo presidenti e segretario
  hanno un accesso (stesso account e invito del comitato elettorale): vedono l'assemblea
  anche conclusa, compilano il verbale (`permessi.puo_compilare_verbale()`), vedono
  l'ordine del giorno senza cambiarne i punti e ne scrivono la discussione
  (`odg.scrivi_discussione()`), ma **non** fanno operazioni di voto
  (`puo_operare()` resta a gestori e comitato elettorale) né la variazione del
  rappresentante legale (dati anagrafici dell'RdZ, solo gestori).
- **Conclusione dell'assemblea**: solo da `sedute.concludi_assemblea()` (gestori, a
  lavori chiusi dell'ultima convocazione, senza votazioni aperte: regola in
  `motivo_non_concludibile()`) e `riapri_assemblea()` (tutti i gestori, per decisione di
  Andrea). Il resto del modulo legge solo `Assemblea.conclusa`: un controllo nuovo «ad
  assemblea conclusa» va nel service layer della funzione bloccata, non qui.
- **Il tipo di una votazione si corregge solo con `votazioni.correggi_tipo()`**, fra
  `TIPI_CORREGGIBILI` (le deliberazioni dell'art. 14: stesse voci, canale e soglia, un
  test lo verifica). Come `collega_punto()`, anche a votazione chiusa e ad assemblea
  conclusa. Non allargare il gruppo a tipi con regole diverse: cambierebbe l'esito.
- **Una seduta di un'assemblea vera si apre solo dal giorno della convocazione** (conta
  il giorno, non l'ora; quelle di prova sempre): la regola è solo in
  `sedute.puo_aprire_oggi()`, controllata da `apri_seduta()`. Nei test la data di
  riferimento è fissata dalla fixture autouse `apps/assemblee/tests/conftest.py::
  sedute_apribili`, riusata da `apps/voto/tests` e dalle schermate dei manuali.
- **Registro operazioni** (`apps/assemblee/registro.py`, pagina `assemblee:registro`):
  legge le voci di `django-auditlog` dei modelli del modulo e le riconduce
  all'assemblea con `registro.GENITORE` (catena delle FK; per gli oggetti eliminati dai
  valori salvati nella voce). Solo ADMIN e RdZ (`permessi.puo_vedere_registro()`), non
  la Segreteria. Un modello nuovo del modulo va registrato in auditlog in `apps.py`
  **e** aggiunto a `GENITORE`. I `bulk_create` (import dell'elenco) non passano da
  auditlog e quindi non compaiono.
- **Statistiche di partecipazione** (pagina e PDF dell'assemblea conclusa, serie storica
  e suo PDF): solo da `apps/assemblee/partecipazione.py`, che prende i presenti da
  `quorum.py` (presenti a fine lavori della seduta dei lavori, deleghe comprese) e non li
  ricalcola. Solo gestori; la serie storica conta solo le assemblee vere e concluse; i nomi
  dei presenti solo nel PDF della singola assemblea, mai nella serie storica. I grafici sono
  SVG costruiti in Python (coordinate già calcolate: il filtro `add` dei template tronca i
  decimali) e resi con `{% localize off %}`, altrimenti escono con la virgola decimale.
- **Tempo reale = polling ogni 3 secondi**, nessuna infrastruttura nuova (D-17 vale
  ancora).
- **Carta intestata dei PDF** (nota spese, foglio presenze, verbali, riepilogo dei
  contributi): un solo partial, `templates/pdf/carta_intestata.html` +
  `carta_intestata_stile.html`, con i dati della Zona (`ZONA`) e i percorsi di banda e
  loghi (`static/pdf/img/`) da `apps/core/pdf.py::contesto_carta_intestata()`. Riproduce
  il modello ufficiale `docs/ignored/carta_intestata.docx` (non versionato): lo stile fissa
  i margini della pagina del modello (5/2/3/3 cm) e intestazione e piè di pagina sono
  posizionati su quelli, quindi **un template non deve ridefinire i margini di `@page`**
  (solo aggiungere, per esempio, il numero di pagina). Non ricopiarla in un nuovo
  template.

### Organi di Zona (D-72, D-79)

Regole complete in D-72, piano e deviazioni in `docs/plan_pattuglie/piano.md`.
- **Il modulo è spento di default e si accende in Impostazioni**, solo con
  `pattuglie/modulo.py::imposta()` (in Django admin il campo è in sola lettura). Da spento gli
  URL danno 404 (`middleware.py`), i ruoli da nomina si chiudono e composizioni e comando
  periodico si fermano; i dati restano. Un nuovo punto di contatto del modulo con il resto della
  piattaforma (menu, import, pagine pubbliche) deve controllare `modulo.attivo()`.
- **Nome e lessico nell'interfaccia del modulo**: il modulo è «Organi di Zona» (indirizzi
  `/organi-di-zona/`), nel codice resta `pattuglie`; «Segreteria Hirpinia», mai «Catello»;
  «incaricati», mai titolari o coordinatori; «Ruolo in Zona». Il livello Fo.Ca. si scrive
  sempre con `apps/anagrafica/foca.py::etichetta_livello()` («3 - CFM»).
- **Incarichi solo da `apps/pattuglie/organigramma.py`, nomine solo da `nomine.py`**: Django
  admin è in sola lettura. Nominano solo ruoli **diretti** (mai per delega) e mai in
  impersonificazione, perché una nomina assegna un ruolo. Le nomine si cessano, non si
  cancellano.
- **Livello 5 nel Comitato senza deroghe**, tranne l'incarico con ruolo AEZ
  (`IncaricoZona.controlla_foca`). I ruoli di Comitato si danno solo ad incarichi di quell'area
  (`RUOLI_PER_AREA`): altrimenti la regola si aggirerebbe. Per il Consigliere Generale (`CGZ`)
  non c'è alcuna deroga.
- **Incarichi fissi** (Responsabili, Assistente Ecclesiastico, Membri eletti, Consigliere
  Generale, L/C, E/G, R/S): definiti solo in `INCARICHI_FISSI` e creati solo da
  `organigramma.assicura_incarichi_fissi()`. Non si eliminano, i `CAMPI_BLOCCATI_FISSI` non si
  cambiano e nell'area Comitato non se ne creano altri. Le nomine con posto `VARI` non hanno
  limiti di numero: non assumere una sola persona per posto.
- **Una delega non dà mai posto in Comitato né un ruolo**: chi è eletto si nomina fra i Membri
  eletti, la delega è un incarico a parte (area `DELEGHE`), aperta a tutti i capi.
- **Comitato Allargato** (`TipoOrgano.ALLARGATO`): riservato come il Comitato. Un controllo sul
  Comitato che nasconde o esclude deve usare `RISERVATI`, non il solo tipo `COMITATO`. Chi è
  invitato (`invitato_allargato`, normalizzato in `salva_incarico()`) non vota mai.
- **Ruoli da nomina**: solo `accounts/ruoli_derivati.py::sincronizza_ruoli_nomina()`, chiamata
  da `pattuglie/ruoli.py::allinea_ruoli()`. Sono `DERIVATO`, hanno sempre una scadenza e
  valgono con qualsiasi email (`Ruolo.da_nomina`); il vincolo di dominio resta per i ruoli a
  mano e per il CG da incarico. Se cambiano gli accessi di RDZ, MCZ, CGZ, AEZ, IABZ o ISZ in
  un modulo, aggiorna `ACCESSI_PER_RUOLO`, mostrato prima della conferma.
- **Nomine future**: il ruolo si crea subito con `data_inizio` futura e nessun processo lo
  attiva. Chi legge `Ruolo` senza passare da `ruoli_effettivi()`/`utenti_con_ruoli()` deve
  filtrare anche `data_inizio`, o aprirebbe accessi in anticipo. Che i periodi sullo stesso
  posto non si sovrappongano lo garantisce solo `nomine.nomina()`, con il blocco
  sull'incarico.
- **`Capo.utente` si scrive solo in `apps/anagrafica/collegamento.py`**. Un account in attesa o
  un'email usata da più capi attivi non identificano nessuno: non allentare queste regole, da
  lì passano ruoli.

- **Durata degli incarichi solo da `durata.py`** (D-77): fine proposta, anni in continuità e
  avviso dei 6 anni. Propone e avvisa, non blocca mai: anche una delega può superare il mandato in
  Comitato. `nomine.fine_anno()` è la chiusura dell'anno associativo, non la fine da proporre.
- **Prolungare solo con `nomine.cambia_scadenza()`, anticipare solo con `cessa()`**: valgono per
  tutta la catena dei riporti e riallineano il ruolo. Un riporto chiuso anticipando si riapre, non
  se ne crea un altro.
- **Le deleghe hanno il loro modulo** (`DelegaForm`); un incarico non diventa delega né il
  contrario. `preferenza_comitato` cambia solo l'ordine delle proposte e il testo di un avviso.
- **Una nomina vale in più organigrammi** (D-77): posti occupati e persone già nominate si cercano su
  `incarico.in_ogni_anno()`, mai solo su `incarico.nomine`; negli anni già preparati la porta
  `nomine.riporta()`. `manca_la_copia()` impedisce di iniziare da capo un anno con mandati che
  continuano: toglierla permetterebbe due persone sullo stesso posto.
- **Tutoraggi, mandati passati e passaggio di una delega solo da `persone.py`**; chiudendo
  prima un mandato, `nomine.cessa()` chiude i tutoraggi e le deleghe, tranne quelle in
  `deleghe_da_tenere`. Un gruppo ha un solo tutor e la fine la calcola `persone.fine_tutoraggio()`;
  la tabella dell'anno si salva solo con `persone.salva_tutor()`. `Tutoraggio` è della persona e non apre
  accessi; uno annullato prima di iniziare ha `al` < `dal`: si legge con `alla()` o con
  `_tutoraggi_aperti()`. `MandatoPassato` serve solo a contare: mai ricavarne un ruolo.
- **Componenti solo da `composizione.py`** (`componenti_al()`, `ricalcola_tutto()`): si
  ricavano, non si inseriscono, tranne le pattuglie di incarico. Righe chiuse, mai cancellate.
  Chi cambia incarichi, ruoli diretti o nomine deve far ripartire `ricalcola_tutto()`.
- **Presenze lette solo con `presenze.effettive()`**, che applica la regola degli IABZ: mai
  contare `Presenza.presente` da solo. Le percentuali vengono solo da `statistiche.py`
  (presenze totali su convocazioni totali); ogni quadro controlla da sé chi lo può vedere.
- **`verbali` è l'unico punto di scrittura dei verbali**. I nomi di presenti e assenti nel
  verbale di pattuglia li leggono tutti, per decisione di Andrea: non oscurarli.
- **Verbali e convocazioni solo da `documenti.py`**: Word con `docxtpl` in sandbox, PDF con
  WeasyPrint sulla carta intestata comune (niente LibreOffice, per decisione di Andrea). I
  testi ufficiali stanno quindi in due posti, `modelli_word/` e `templates/pattuglie/
  {verbale,convocazione}_pdf.html`: se cambiano vanno aggiornati entrambi (un test li
  confronta). I modelli di partenza non devono contenere nomi o metadati di persone.
- **Email solo da `avvisi_email.py`**: prima la coda (`AvvisoEmail`), poi l'invio in un thread;
  ciò che resta lo riprende `pattuglie_periodico`. Il promemoria lo manda solo quel comando.
- **Il link iCal è una superficie pubblica senza login**, oltre a `apps/voto`: token salvato
  solo come hash, nel file solo titolo, orario e luogo. Lo stesso vale per Google Calendar
  (extra `calendar`, mai obbligatorio), dove Comitato e Comitato Allargato non vanno mai. I link
  sono tre (`TipoCalendario`), indipendenti e senza appuntamenti in comune: il filtro parte
  sempre da `appuntamenti_visibili()`. A chi esce dall'organo si risponde con un calendario
  vuoto, non con un 404: altrimenti il telefono terrebbe gli appuntamenti già scaricati.
- **Mailing list solo da `mailing_list.py`** (D-74): chi ne fa parte si ricalcola sempre con
  `membri_attesi()`, `IscrittoLista` è solo ciò che c'è già su Google. `google_gruppi.py` fa
  solo le chiamate HTTP. Google non modifica mai la piattaforma.
- **Esclusi da una lista** (`EsclusoDaLista`): li toglie solo `_persone()`; chi legge i membri da
  un'altra parte li riporterebbe dentro. Google non restituisce l'id degli indirizzi esterni al
  dominio quando si aggiungono: `_rileggi()` li prende dall'elenco, e il Google finto dei test
  imita questo comportamento, non toglierlo.
- **Caselle della Zona** (`_caselle()`, da Impostazioni): iscritte a tutte le liste senza un capo.
  Le protezioni di `Confronto` contano solo le righe con un capo; chi non riceve si riconosce da
  `solo_invio`, perché l'elenco dei membri di Google non dice la consegna.
- **Mailing list, sicurezza**: le impostazioni del gruppo prima di qualsiasi membro (nasce aperto
  a chiunque), le uscite per ultime e mai un id appena aggiunto o riconosciuto (alias Gmail);
  mai adottare né eliminare un gruppo; non allentare le protezioni di `Confronto`. Mai indirizzi,
  token o risposte di Google in log, esiti, errori e auditlog: niente `logger.exception`, il
  testo di un'eccezione può contenere l'indirizzo.
- **Chi cambia i componenti di un organo o l'email di un capo con un `update()` massivo** deve
  chiamare `mailing_list.segnala()` o `ricalcola_tutto()`: i segnali non lo vedono. I test usano
  `tests/google_in_memoria.py`, mai Google.
- **Il Comitato legge il contributo Fo.Ca. con `RUOLI_LETTURA_PARTECIPAZIONI`** (MCZ e CGZ in
  più): non aggiungerli a `RUOLI_GESTIONE_PARTECIPAZIONI`, che apre inserimento e import, né
  `CGZ` a `RUOLI_VALUTAZIONE_PARTECIPAZIONI`.
- **Registrazione con codice socio** (`accounts/registrazione_capo.py`): la risposta è sempre
  la stessa, che codice ed email esistano o no.
- **Manuale**: se cambi una pagina del modulo aggiorna `docs-manuali/pattuglie/` e, per i
  capigruppo, `docs-utente/capogruppo/pattuglie.md`.

### Voto elettronico (D-71)

Regole complete in D-71 e in `docs/plan_voto.md`. Qui ciò che il codice non deve violare:
- **`apps/voto` è l'unica superficie pubblica senza login.** Pagine autonome
  (`templates/voto/base_voto.html`), mai in cache (`never_cache`), nessuno script di
  terze parti. Non scrive mai `Capo`, `CensimentoCapo` o `IncaricoUnita` (D-70).
- **Codici: solo hash**, come l'OTP di D-20. Il codice in chiaro esiste solo nel valore
  restituito da `codici.emetti()` (email o schermo del banco): mai in sessione, database,
  log, auditlog, URL di path o querystring. Nei link sta nel *fragment* (`#c=…`), e così
  il segreto di attivazione dei seggi (`#s=…`). In sessione resta l'id del `CodiceVoto`.
  L'etichetta 50×80 mm per l'etichettatrice (`apps/voto/etichetta.py`, PNG e PDF) si
  genera solo in memoria nella stessa risposta di «Rigenera e mostra», incorporata come
  `data:` URI: non aggiungere un endpoint che la rigeneri, servirebbe il codice in chiaro.
  Unica eccezione dichiarata: nelle assemblee **di prova** «solo Mailpit» l'email del
  codice resta su Mailpit e i gestori la leggono dalla pagina dell'assemblea
  (`prova.email_su_mailpit()`); non estenderla alle assemblee vere.
- **`Scheda` non ha e non deve avere** FK verso avente, codice, votante o postazione, né
  timestamp; `Votante` nemmeno timestamp. Un test sul `_meta` lo verifica: non
  aggiungere campi «per comodità». Nessun log registra codici, ricevute o scelte, e
  nessun modello di `apps/voto` va registrato in auditlog o in Django admin.
- **Più urne aperte insieme**: si aprono in un colpo solo (`scrutinio.apri_urne()`, mai
  un'urna nuova con altre già aperte: la scheda in compilazione cambierebbe), si votano in
  una pagina con una sola conferma (`urna.vota_insieme()`, che chiama `vota()` per
  ciascuna, tutte o nessuna) e si chiudono tutte insieme (`scrutinio.chiudi_urne()`). I
  campi della scheda hanno il prefisso `<votazione>_<scheda>`.
- **Unici punti delle regole**: `urna.vota()` per votare, `codici` per emettere e
  revocare, `scrutinio` per aprire/chiudere l'urna, interpretare i nomi scritti, contare
  e pubblicare la bacheca, `postazioni` per i seggi, `sistema` per sistema e modalità di
  voto. La presenza si verifica con `quorum.presenti()`, le soglie con `votazioni.esito()`:
  non riscriverle.
- **Con il voto di Catello i voti in app non si inseriscono a mano**:
  `registra_risultati()` li prende da `scrutinio.conteggio()` e ignora quelli passati.
- **In bacheca e nel verbale mai il testo dei nomi scritti**, solo l'interpretazione
  della commissione (il testo potrebbe essere un segno di riconoscimento).
- Limiti dei tentativi **per sessione e per postazione, mai per IP** (NAT della sala) e
  mai un blocco per seduta (bloccherebbe l'urna a tutti).
- `manage.py prova_carico_voto` scrive codici in chiaro su file: funziona solo con
  `DEBUG`, non togliere quel controllo.
- Le pagine del voto (`templates/voto/base_voto.html`) hanno la policy dei referrer
  **`same-origin`, mai `no-referrer`**: con `no-referrer` i browser mandano
  `Origin: null` sui POST e il CSRF di Django rifiuta accesso all'urna e voto (i test con
  il client di Django non se ne accorgono, c'è un test dedicato).
- **Manuali** (`docs-manuali/`, PDF allegati alla release): se cambi una pagina elencata in
  `docs-manuali/pagine.toml`, aggiorna anche testo e schermate del manuale
  (`mise run manuali-schermate`); le schermate usano solo dati inventati.

### Home, Impostazioni, app installabile

- **Impostazioni è una pagina sola**, a sezioni: `apps/core/impostazioni.py::SEZIONI` è l'unico punto
  da toccare per aggiungerne una (form, partial, chi la può usare, riassunto senza segreti né
  indirizzi). Ogni sezione si salva da sola con `update_fields`. Un link usa `indirizzo_sezione()`.
- **Moduli che si spengono** (D-79): `apps/core/moduli.py` è l'unico punto per Assemblee, Nota Spese e
  Contributo Fo.Ca. (Organi di Zona ha `pattuglie/modulo.py`). Le pagine le ferma
  `ModuliSpentiMiddleware` dal namespace: un nuovo punto di contatto (menu, «Da fare», comando
  periodico, link in un'email) controlla `modulo.attivo()`. Si accende e si spegne solo con
  `moduli.imposta()`, che blocca se c'è qualcosa in sospeso. Mai per delega.
- **«Mailing list» e «Modelli»** si aprono solo da Impostazioni e solo con il ruolo diretto
  (`puo_gestire_organigramma()`), nelle viste e nel service layer.
- **«Da fare» della Home** solo da `apps/core/da_fare.py`: conta con le funzioni di permesso dei moduli
  e del ruolo in uso, mai con regole sue.
- **L'app installabile è solo online**: nessun service worker (decisione di Andrea). Le pagine del voto
  non hanno manifest né invito.
- **Dopo una release** (D-80): `static/js/aggiornamento.js` ricarica le pagine rimaste aperte solo se non
  c'è nulla da perdere. Non togliere `credentials: "omit"` (il controllo allungherebbe la sessione) né
  l'esclusione delle pagine nate da un POST (`context_processors.aggiornamento`).
- **«Da sapere»**: le novità stanno in `apps/core/novita.py::NOVITA`. Testo e destinatari si chiedono ad
  Andrea a ogni release; un `codice` non si cambia e non si riusa.
- Nell'app su iPhone un file aperto normalmente blocca la persona su una pagina senza ritorno: ci pensa
  `static/js/file-iphone.js`. Un link a un file si riconosce dall'indirizzo; un form che ne produce uno
  porta `data-file`.

### Contributo Fo.Ca.: campagne

- Le transizioni passano da `campagne.blocca_campagna()` (nelle note spese il blocco equivalente è in
  `transizioni.py`): senza, un doppio clic le ripete.
- Una campagna si corregge solo con `modifica_campagna()`, fino alla chiusura; cancella le simulazioni.
  Da chiusa è in sola lettura anche in Django admin, con partecipazioni e importi definitivi.
- Email al gruppo solo da `contributi/avvisi_email.py`, a chi ha inserito e ai capigruppo diretti.
- Il file dei bonifici passa da `bonifici.verifica_iban()`; il messaggio riporta i codici dei gruppi,
  mai l'IBAN. Gli allegati si aprono solo con `visibilita.allegato_visibile()`.

### Menu: ogni modulo è una voce principale

Ogni modulo è una sezione della sidebar (`_modulo()` in `apps/core/menu.py`) con le sue funzioni come
voci: due livelli, mai tre, e nessuna voce «Moduli» che li contenga (decisione di Andrea del
29/12/2026). Se ha una pagina iniziale va in `SezioneMenu.url`, mai come voce «Panoramica»:
si apre dal nome del modulo, una freccia a parte apre le voci, e il breadcrumb la usa come link. Un
modulo con una sola funzione per chi guarda è un link diretto (`link_diretto`). Contributo Fo.Ca. e
Tirocinanti stanno insieme in «Formazione Capi».

Una pagina fuori dal menu dichiara il suo percorso (`PercorsoMixin` o `breadcrumb_extra()` in
`apps/core/mixins.py`): un test segnala quelle che mostrerebbero solo «Home».

La sezione «Account» (`sezione_account()`) sta nel **menu dell'avatar**, non nella sidebar: il
breadcrumb la legge insieme alle altre. Una nuova pagina sul proprio account va lì.

### Tema

Usa `django-agesci-campania-theme` **3.x, che è su Bootstrap 6 (alpha)**, non 5: niente
variante CoreUI. **Non scrivere CSS custom** per i colori: usa le utility del tema
(`bg-ag-viola`, `text-ag-*`, `{% branca_bg %}`, `theme-primary`) e i blocchi di
`agesci_theme/base.html`. Se serve davvero una regola CSS nuova, chiedi prima.

**Markup Bootstrap 6, non 5.** Il markup v5 non dà errori ma non ha stile o non
funziona. Tabella completa nella guida del tema (`migrazione-bootstrap-6` su
readthedocs); in questo progetto:
- `btn-solid theme-primary` / `btn-outline theme-danger` (mai `btn btn-primary`),
  `badge theme-success`, `alert theme-warning`; colori testo `fg-2` (ex `text-muted`),
  `fg-danger`; `fs-lg fw-light` (ex `lead`).
- Spaziature con la scala nuova a parità di rem: `mb-3` → `mb-5`, `mb-4` → `mb-7`,
  `py-5` → `py-12`, `gap-2` → `gap-3`. Classi responsive con prefisso: `md:col-6`,
  `lg:d-none` (`lg` = 1024px).
- Modal/dropdown/offcanvas → `<dialog class="dialog">` / `.menu` / `drawer`
  (`data-bs-toggle="dialog|menu|drawer"`); `window.bootstrap` non esiste (JS solo ESM).
- Ogni campo di form sta in `<div class="form-field mb-5">` (checkbox compresi: niente
  `form-check`). `.form-field` è una **griglia**: un bottone o badge dentro si allarga a
  tutta la riga (serve `justify-self-start`), e un elenco `position-absolute` (gli
  autocompletamenti) finirebbe sopra la label — quei campi restano in un
  `<div class="mb-5 position-relative">` normale.
- `.alert` è flex orizzontale: se ha più figli (testo + lista) vanno avvolti in un solo
  `<div>`. `{{ form.non_field_errors }}` col renderer del tema è **già** un
  `alert theme-danger`: non avvolgerlo in un altro alert.
- `ag-btn-light` funziona solo insieme a `btn-solid`.

**Componenti comuni dell'interfaccia** (un test ne verifica una parte, `test_componenti_interfaccia.py`):
- Intestazione della pagina: `d-flex flex-wrap justify-content-between align-items-center gap-3 mb-5`
  con `<h1 class="mb-0">` e i pulsanti in un `d-flex flex-wrap gap-3`. Senza `flex-wrap` sul telefono
  i pulsanti escono dallo schermo e non si raggiungono (il contenitore del tema nasconde l'eccedenza).
- Liste con `paginate_by`: `{% include "partials/paginazione.html" %}` e `data-paginata` sulla tabella.
- Tabelle: sempre in `<div class="table-responsive">`; con più di tre o quattro colonne anche
  `sm:table-stacked` (Bootstrap 6), che sul telefono fa di ogni riga una scheda. I nomi dei dati li
  mette `static/js/tabelle-telefono.js` dall'intestazione. Lo stesso script affianca i dati brevi e nasconde quelli mancanti; una cella
  con una classe `d-*` nel template decide da sé. Prima cella = ciò che identifica la riga,
  solo `<td>` nel corpo; «Seleziona tutti» va fuori dall'intestazione, che lì non si vede.
- Azioni pesanti o irreversibili: `data-conferma="Che cosa succede."` sul pulsante di invio (più
  `data-conferma-titolo` e `data-conferma-azione`), lo gestisce `static/js/conferma.js`. È un aiuto, i
  controlli restano nella vista. Mai `confirm()`.
- Date: `apps.core.widgets.DataInput` nei form, mai `forms.DateInput` (il browser mostrerebbe vuoto un
  valore già salvato); nei template sempre `|date:"d/m/Y"` (con l'ora, `"d/m/Y H:i"`).
- Un pulsante pieno (`btn-solid`) per la sola azione principale della pagina; `theme-danger` per ciò
  che elimina, annulla o revoca.
- Sul telefono c'è un solo menu, la sidebar aperta dal pulsante in alto (`static/js/menu-unico.js`), e
  il percorso mostra solo la voce precedente (perciò ogni passo intermedio di `breadcrumb_extra()` ha il
  suo `url`): per questo `partials/breadcrumb.html` del tema è copiato.

**Layout: estendere i partial, non replicarli.** Sidebar e footer del tema sono partial
inclusi con `{% include %}`: i loro blocchi interni (`sidebar_items`,
`footer_col1_links`…) **non** si sovrascrivono da `base.html` (verificato, nonostante il
README del tema li elenchi come blocchi di `base.html`). Si sovrascrivono estendendo il
partial: `templates/partials/sidebar.html` e `templates/partials/footer.html` fanno
`{% extends "agesci_theme/partials/..." %}` e definiscono solo voci di menu, menu
utente, colonne e copyright. Non ricopiare la struttura del tema in `base.html`: non
seguirebbe gli aggiornamenti del pacchetto. Le sezioni della sidebar sono una
fisarmonica (Collapse con `data-bs-parent="#agSidebar"`): partono chiuse, si apre da
sola quella della pagina corrente, calcolata da
`apps/core/menu.py::sezione_della_pagina()` (prefisso di URL più lungo, così anche le
pagine "sotto" una voce aprono il loro gruppo). È una regola diversa, di proposito, da
quella del breadcrumb, che usa solo la corrispondenza esatta: non unificarle.
`templates/500.html` è l'unica pagina che
non estende `base.html` (renderizzata senza context processor) e carica da sé il CSS di
Bootstrap; lo fanno anche le pagine del voto e i proiettori delle assemblee.

**Nessun file da altri siti**: Bootstrap e font sono file statici del tema
(`agesci_theme/vendor/`). Mai CDN o Google Fonts, che riceverebbero l'IP di chi visita:
l'informativa non li dichiara più e un test lo verifica.

**Eccezione dichiarata (CSS del progetto)**: `static/css/catello.css`, collegato da
`templates/base.html` (blocco `extra_head`), contiene **una sola** regola approvata: a
sidebar compressa (`.ag-sidebar--collapsed`) i gruppi del menu non hanno rientro,
altrimenti le icone delle voci finiscono fuori dalla colonna di 64px. Sta fuori
dai `@layer` di Bootstrap 6, quindi vince sulle utility come `ps-7`. Non aggiungere altre
regole lì senza chiedere.

**Eccezione dichiarata**: TinyMCE (editor rich text di `TemplateEmail.corpo_html`, M8)
porta il proprio CSS/JS di toolbar, vendorizzato in `static/vendor/tinymce/` (nessuna
API key, nessun CDN esterno — build self-hosted, licenza GPL in
`static/vendor/tinymce/LICENSE-tinymce.md`). Limitata alla pagina di modifica
template email, alla firma email in Impostazioni e alle **note finali del verbale**
dell'assemblea (`templates/assemblee/verbale.html`, solo `lists`, niente immagini né
incolla di immagini; sanificate con `apps/assemblee/verbale.py::sanifica_note_finali()`,
vocabolario ridotto distinto da quello delle email): non estendere ad altre pagine
senza chiedere. I plugin `table` e
`image` sono vendorizzati (stessa versione 8.8.2 del core, stessa fonte, stesso file di
licenza) — se serve un altro plugin, stessa procedura: scaricare **la stessa versione
esatta** del core, mai `latest`.
- L'allowlist di `apps/core/invio_email.py::sanifica_html()` per tabelle/colonne
  (`table`/`col`) è stata verificata **empiricamente** contro il markup reale prodotto
  da TinyMCE, non dedotta dalla documentazione: la larghezza arriva sempre come
  `style="width:...px"`, mai come attributo `width` — la documentazione ufficiale di
  TinyMCE per `<col>` dichiara il contrario (solo attributo), ma non è quello che il
  plugin genera davvero in questa versione. Se cambi versione di TinyMCE, riverifica
  prima di toccare l'allowlist: non fidarti della documentazione da sola.
- Le immagini caricate dall'editor (`ImmagineTemplateEmail`) sono l'**unica**
  `FileField` del progetto il cui `.url` è pensato per essere pubblico (mai
  un'eccezione per le altre: import CSV/PDF e allegati partecipazioni restano dietro
  view autenticate, contengono dati personali). L'URL assoluto si costruisce con
  `f"{settings.SITE_URL}{...}"`, mai `request.build_absolute_uri()` — stessa
  convenzione già in uso per i link nelle email (`apps/accounts/inviti.py`).
- La validazione del contenuto (Pillow, tramite `forms.ImageField`) vive nel **form**
  (`CaricaImmagineTemplateEmailForm`), non nel model field: `Model.full_clean()` da
  solo non la esegue, è un comportamento di Django facilmente frainteso.

**Cookie banner**: `templates/agesci_theme/partials/cookie_banner.html` è un template
del progetto (il tema non ne ha uno), incluso dal blocco `footer` di `templates/base.html`
subito dopo il footer. Il banner di impersonificazione (`templates/hijack/notification.html`)
è inserito prima di `<header>` (`HIJACK_INSERT_BEFORE`), per restare visibile nel layout a
viewport fisso del tema. Il cookie banner è **informativo**
(una sola presa visione "Ho capito", persistita in `localStorage`), non un gate di
consenso a categorie: verificato che l'app imposta solo cookie tecnici necessari
(`sessionid`, `csrftoken`, più `voto_postazione`, tecnico anch'esso, impostato solo sui
dispositivi della Zona attivati come seggio, D-71), che `django-axes`/`django-hijack` non
usano cookie propri e
che il "trust this device" di `allauth.mfa` non è mai attivo (`MFA_TRUST_ENABLED` non
impostato). Se in futuro si introduce un cookie non necessario (analytics, terze parti,
un `mfa_trusted` attivato), il banner va **rifatto** come vero consenso con
accetta/rifiuta per categoria: non riusare quello attuale aggiungendo solo una voce,
l'assenza di scelta è corretta solo finché non ci sono cookie su cui scegliere.

### Parsing PDF

Il parser vive in `apps/anagrafica/parser/autorizzazioni.py` ed è codice **portato e
validato** (derivato da `autorizzazioni-agesci` v1.0.1, stesso autore, MIT).

- **Non riscrivere le regex.** Sono il risultato di tentativi successivi su un text
  layer che mescola le porzioni di testo. Sembrano fragili perché il problema lo è.
- Ogni modifica al parser richiede la riesecuzione dei test di integrazione con le
  fixture PDF (`apps/anagrafica/tests/fixtures/pdf/2026/`), non solo dei test unitari.
- Le fixture PDF **non vanno versionate**: contengono dati personali di soci reali.
  I test si auto-escludono se assenti; non "sistemare" quello skip.
- L'API da usare nelle view è `parse_pdf(source)`, che accetta un file-like: non
  scrivere il caricato su disco solo per poterlo passare come percorso.

### Docker e deploy

Guida operativa completa: `docs/docker.md`. Qui solo i vincoli che un intervento su
Docker/deploy non deve violare:

- **`configure-prod.sh` non esegue mai comandi con privilegi elevati** (niente
  `sudo`/`systemctl`/`apt`/riavvii di servizi): genera solo file di configurazione
  (`docker/nginx/catello.conf`, `compose.prod.nginx.yaml`, `deploy/*.example`). Se un
  passo richiede privilegi di sistema, lo script stampa istruzioni per l'operatore, non
  le esegue.
- **Lo script è idempotente**: una riesecuzione senza `--force` non rigenera nulla, si
  limita a segnalare la configurazione già presente in `.deploy-config`.
- **I servizi periodici di `compose.prod.yaml` aspettano le migrazioni** (`migrate --check`) prima del
  loro ciclo: un servizio nuovo deve fare lo stesso.
- **Backup notturno** (`scripts/backup_db.sh`, da cron): non togliere il controllo dell'urna aperta, una
  copia fatta in quel momento conserverebbe l'ordine delle schede (D-71).
- **`manage.py createcachetable` non va mai spostato in `docker/entrypoint.sh`**: non è
  idempotente (fallisce se la tabella esiste già) e romperebbe ogni riavvio successivo
  del container. Resta un passo manuale one-shot al primo deploy.
- **`docker/entrypoint.sh` esegue sempre, in questo ordine, `migrate` →
  `collectstatic` → `gunicorn`**: tutti idempotenti per costruzione. Non aggiungere
  passi non idempotenti qui: vanno documentati come manuali in `docs/docker.md`, come
  già `createcachetable`.
- **`DJANGO_SECURE_SSL_REDIRECT`/`DJANGO_SESSION_COOKIE_SECURE`/`DJANGO_CSRF_COOKIE_SECURE`
  restano `False` di default** in `config/settings/prod.py`: attivarli richiede un
  reverse proxy TLS reale già funzionante, altrimenti si genera un loop di redirect.
  Non cambiare questi default senza che sia esplicitamente richiesto.
- Nessuna delle tre opzioni di reverse proxy generate da `configure-prod.sh` configura
  TLS: è dichiarato esplicitamente nell'output dello script e in `docs/docker.md`, non
  va presentato come già pronto per un go-live.
- **Tutti i log di produzione vivono in `LOG_DIR` (`BASE_DIR/log`, montato su
  `/srv/segreteriahirpinia/log`)**: `catello.log` (applicativo) ed `email-console.log` (se mai
  raggiungibile) condividono la stessa directory per costruzione, non per coincidenza —
  non spostare uno dei due altrove senza spostare anche il volume in
  `compose.prod.yaml`. `email-console.log` in produzione non dovrebbe mai comparire:
  vedi il vincolo su `EMAIL_PROVIDER` in [Email](#email).
- **Mailpit, dev**: `mise run mailpit-up`, poi in `.env`
  `EMAIL_PROVIDER=smtp`/`EMAIL_HOST=localhost`/`EMAIL_PORT=1025`/`EMAIL_USE_TLS=False`.
  Nessun backend nuovo: è il provider `smtp` già esistente puntato su un endpoint
  locale — vedi `docs/email/sviluppo-e-test.md`.
- **Mailpit, prod**: `docker compose -f compose.prod.yaml up -d mailpit` (profilo
  `mailpit`, mai avviato dall'`up -d --build` del deploy normale), poi in `.env`
  `EMAIL_MAILPIT_HOST=mailpit`/`EMAIL_MAILPIT_PORT=1025` e riavviare `web`. L'interruttore
  vero e proprio resta però in Impostazioni (`email_su_mailpit`), non in `.env`: la
  presenza delle due variabili da sola non reindirizza nulla — vedi
  `docs/email/mailpit-override-produzione.md`.

---

## Checklist prima di consegnare una milestone

- [ ] `mise run lint` pulito (ruff + black + mypy)
- [ ] `mise run test` verde, con test sui casi limite del calcolo
- [ ] Migrazioni generate e applicabili su database vuoto **e** su database esistente
- [ ] Nessun `float` nel codice che tratta denaro (`rg "float\(" apps/contributi`)
- [ ] Nessuna logica duplicata rispetto al service layer
- [ ] Nessun IBAN in log, export generici o viste di elenco
- [ ] Nessuna OTP in chiaro nel database o nei log
- [ ] Gli export di anagrafica sono tracciati e usano il profilo colonne minimo per
      default
- [ ] `README.md` aggiornato se sono cambiati comandi o dipendenze
- [ ] Le deviazioni dal documento di progettazione sono elencate esplicitamente nella
      risposta, con motivazione

---

## Cosa NON fare

- Non portare nulla da `Dashboard_Zona` per assemblee, riunioni di pattuglia, verbali o
  `templates_verbali/`: i moduli Assemblee (D-70) e Organi di Zona (D-72,
  piano in `docs/plan_pattuglie/piano.md`) sono in perimetro ma scritti da zero.
- Non introdurre Celery, Redis o un broker (D-17).
- Non reintrodurre `autorizzazioni-agesci` come dipendenza esterna: il codice è
  internalizzato per scelta (D-07).
- Non aggiungere procedure automatiche di cancellazione delle annualità storiche: la
  retention è illimitata e la cancellazione è solo manuale (A-4).
- Non collegare Catello a Sestante o a qualsiasi SSO.
- Non aggiungere social login.
- Non riscrivere la formula del contributo "in modo più elegante" senza test che
  dimostrino l'equivalenza.
- Non rendere obbligatorie `google-auth` o `msal`: un deploy SMTP non deve installarle.
- Non impostare contemporaneamente `EMAIL_USE_TLS` e `EMAIL_USE_SSL`.
- Non usare `pandas` per leggere i CSV di BuonaStrada senza `index_col=False`
  (§ 6.1 del documento di progettazione: la virgola finale corrompe l'allineamento).
