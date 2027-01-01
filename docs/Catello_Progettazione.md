# Catello — Piattaforma di segreteria AGESCI Zona Hirpinia

**Documento di progettazione** · v1.0 · agosto 2026
Autore: Andrea Bruno (<https://bruand81.it>) · Licenza codice: MIT

---

## 1. Scopo

Catello è la piattaforma di segreteria della **AGESCI Zona Hirpinia** (Regione Campania).
Nella versione 1 comprende due moduli:

1. **Anagrafica** — importazione dei capi dal gestionale associativo **BuonaStrada**
   (export CSV "Ricerca Soci") e degli incarichi in unità dai **PDF di autorizzazione**
   dei gruppi.
2. **Contributo Formazione Capi (FoCa)** — gestione del contributo annuale che la Zona
   eroga ai capi che partecipano ai campi di formazione, con calcolo automatico,
   valutazione da parte del Comitato e generazione del file per i bonifici.

Catello **non** è collegato a Sestante (IdP SSO della Regione Campania): ha
autenticazione locale autonoma. Eredita dalle piattaforme regionali lo stack tecnico e
il tema grafico, non l'identità.

### 1.1 Origine e rapporto con i progetti esistenti

Catello nasce da un audit di due progetti preesistenti:

| Progetto | Ruolo rispetto a Catello |
| --- | --- |
| `Dashboard_Zona` | Sorgente delle regole di dominio già validate dall'uso reale. Portate selettivamente (§ 2, D-01). |
| `autorizzazioni-agesci` v1.0.1 | Parser dei PDF di autorizzazione. Il codice è **incorporato** in Catello (D-07). |

`Dashboard_Zona` contiene anche i moduli `assemblee` e `pattuglie/riunioni` (verbali,
presenze, statistiche). Entrambi gli ambiti sono in scope, le assemblee dal 2026-11 (D-70)
e le pattuglie con il Consiglio di Zona dal 2026-12 (D-72), ma con moduli **scritti da
zero**: nulla viene portato da `Dashboard_Zona`.

---

## 2. Decisioni architetturali

Ogni decisione è vincolante per l'implementazione. Le deviazioni vanno discusse, non
assunte.

### D-01 — Porting selettivo, non riscrittura integrale

Si porta ciò che incorpora regole di dominio validate; si riscrive ciò che dipende dal
soggetto dell'applicazione, che è cambiato.

| Componente di `Dashboard_Zona` | Azione |
| --- | --- |
| Formula di calcolo del contributo (`foca/views.py::_esegui_calcolo`) | Porting, con adeguamento del grano a partecipazione |
| Parsing CSV BuonaStrada (`_parse_valore`, `_parse_data`, uso di `csv.DictReader`) | Porting |
| Mappature branca / unità / capogruppo (`_processa_importazione_branche`) | Porting esteso (D-08) |
| Modelli `foca.*` | Porting con rinomina e nuovo grano |
| Modelli `anagrafica.Capo` / `anagrafica.Gruppo` | Porting con PK diversa (D-02) |
| `accounts.Ruolo`, `accounts.Delega` | Porting |
| `accounts.backends.EmailOrCodiceBackend`, login/reset custom | **Riscrittura** con allauth (D-05) |
| View, form, template, CSS custom (`bg-zona`, `card-header-zona`) | **Riscrittura** sul tema regionale (D-15) |
| `assemblee` | **Non portato**: modulo Assemblee riscritto da zero (D-70) |
| riunioni pattuglia, relativi verbali, `templates_verbali/` | **Non portato**: modulo Pattuglie e Consiglio di Zona scritto da zero (D-72) |

### D-02 — `Gruppo` ha per chiave primaria il codice ordinale

`Gruppo.codice` è un `CharField(max_length=8, primary_key=True)` che contiene il codice
ordinale AGESCI (es. `E0133` = AVELLINO 1, `E0134` = AVELLINO 2).

Verificato in audit: il campo `ORDINALE` di `RicercaSoci.csv` e il `codice_gruppo`
estratto dall'intestazione dei PDF di autorizzazione contengono lo **stesso valore**. È
la chiave di join naturale fra le due importazioni; nessuna euristica sul nome del
gruppo.

**Correzione rispetto a `Dashboard_Zona`:** l'import attuale usa
`Gruppo.objects.get_or_create(nome=...)`, quindi i dati anagrafici del gruppo vengono
scritti solo alla creazione e **non aggiornati mai più**. In Catello si usa
`update_or_create(codice=...)`.

`E9001` ("COM ZONA HIRPINIA") compare nell'export come un gruppo qualsiasi ma non è una
Comunità Capi: è il contenitore di censimento a livello di Zona e ospita gli account del
Comitato. Va marcato con `is_comitato_zona = True`; non ha autorizzazione da importare.
È escluso da partecipazioni e bonifici (A-8). **Non** è escluso da account,
allowlist né anagrafica: vedi **D-33**.

### D-03 — Modello utente unico con tipologia

L'utente che accede può essere una **persona** (segreteria, responsabili, membri di
comitato, delegati) o un **account funzionale di gruppo** (`avellino1@campania.agesci.it`).

```
Utente(AbstractUser)
    tipo            = PERSONA | GRUPPO
    gruppo          = FK(Gruppo, null=True)     # obbligatorio se tipo == GRUPPO
    codice_socio    = CharField(unique=True, null=True)  # solo per tipo PERSONA
```

Un solo modello di permessi per entrambi. Il numero di account funzionali per gruppo è
governato da `Gruppo.account_consentiti` (default 1, `E9001` vale 2): vedi **D-33**.

### D-04 — Ruoli e deleghe, entrambi con scadenza

Si porta il modello di `Dashboard_Zona`, che già implementa il requisito.

**Ruoli effettivi** (`Ruolo`): `ADMIN`, `SEGRETERIA`, `RDZ` (Responsabile di Zona),
`AEZ`, `MCZ` (Membro Comitato), `CGZ` (Consigliere Generale, D-72), `CG` (Capogruppo),
`IABZ`, `ISZ`. Hanno `data_inizio`,
`data_fine` opzionale, flag `attivo`, e `assegnato_da`.

**Vincolo di dominio:** un ruolo effettivo può essere assegnato solo a un utente con
email su `@campania.agesci.it` o `@zonahirpinia.org`. Validazione nel form e nel
`clean()` del modello. **Eccezione: `ADMIN`** — assegnabile su qualunque dominio, per
non escludere l'amministratore tecnico della piattaforma (che può non avere un
indirizzo AGESCI) e per il bootstrap del primo account (`createsuperuser` crea sempre
anche il `Ruolo(ADMIN)`, vedi `apps/accounts/models.py::UtenteManager`).

**Deleghe** (`Delega`): vedi **D-26**, che estende questa decisione consentendo la
delega a iniziativa del titolare del ruolo. In sintesi la delega:

- richiede `data_fine` **obbligatoria** (a differenza del ruolo effettivo);
- oltre la scadenza non concede alcun permesso — l'utente resta autenticabile ma senza
  accesso ai moduli, salvo altri titoli;
- non è ricorsiva: un delegato non può a sua volta delegare;
- non abilita l'impostazione di budget e parametri di campagna (D-11);
- può essere assegnata a un utente con email su **qualsiasi** dominio.

Il calcolo dei permessi effettivi è centralizzato in `apps/accounts/permessi.py`:
`tutti_i_ruoli()` restituisce l'unione di ruoli attivi non scaduti e deleghe attive non
scadute, `ruoli_effettivi()` quello con cui l'utente sta operando (D-73). **Nessuna view deve interrogare direttamente `Ruolo` o `Delega`.**

### D-05 — Autenticazione con django-allauth

- Registrazione autonoma con verifica email obbligatoria.
- Login con email (non username).
- **MFA obbligatoria** per `ADMIN` e `SEGRETERIA`, opzionale per gli altri.
- `django-axes` per il rate limiting sui tentativi falliti.
- **Nessun social login, nessun SSO**: Catello non si collega a Sestante.
- `django-auditlog` su `Utente`, `Ruolo`, `Delega`, `Gruppo.iban`, `Partecipazione`,
  `Campagna`.

### D-06 — Allowlist dei gruppi derivata dall'anagrafica

L'export `RicercaSoci.csv` contiene già la colonna `EMAIL GRUPPO`
(es. `avellino2@campania.agesci.it`). L'allowlist si genera quindi **automaticamente**
dall'importazione anagrafica: coppia (`codice`, `email`) per ogni gruppo censito. Il
Comitato di Zona (`E9001`) è l'eccezione: le sue due voci si inseriscono a mano, perché
`EMAIL GRUPPO` riporta un indirizzo diverso da quelli dei RdZ (D-33).

Il caricamento CSV manuale dell'allowlist resta disponibile come **fallback** (gruppo di
nuova costituzione, email cambiata prima del censimento successivo), non come meccanismo
primario.

Flusso di registrazione:

1. L'utente si registra con email `@campania.agesci.it`.
2. Se l'email è in allowlist → account attivato dopo verifica email, associato al gruppo
   corrispondente, accesso immediato al modulo contributi.
3. Se non è in allowlist → account creato in stato `IN_ATTESA`: può autenticarsi, vede
   solo una pagina di cortesia, **nessun accesso ai moduli** finché la segreteria non
   approva e associa il gruppo.

### D-07 — Parser delle autorizzazioni internalizzato

Il codice di `autorizzazioni-agesci` v1.0.1 (stesso autore, stessa licenza MIT) è
**incorporato in Catello**, non consumato come dipendenza esterna. Catello dipende
direttamente da `pdfplumber`.

Posizione: `apps/anagrafica/parser/autorizzazioni.py`, con i test portati in
`apps/anagrafica/tests/test_parser_unit.py` e `test_parser_integration.py`.

Adattamenti rispetto all'originale:

- aggiunta la dataclass `ParseResult` (`data_aggiornamento`, `anno`, `gruppo_nome`,
  `gruppo_codice`, `records`, proprietà `is_valido`);
- aggiunta l'API pubblica `parse_pdf(source: Path | str | BinaryIO) -> ParseResult`, che
  accetta anche un file in memoria: è il flusso reale di Catello (upload da browser →
  parsing immediato), mentre `parse_year()` lavorava solo su cartelle;
- `parse_year()` è mantenuta per import batch da filesystem e per un eventuale comando
  di gestione;
- rimossa la CLI (`cli.py`) e i relativi test: non ha senso dentro un progetto Django.

**Le regex e le regole di riconoscimento non vanno toccate.** Sono il risultato di
tentativi successivi su un text layer che mescola le porzioni di testo, e sono validate
su un campione reale di 15 PDF / 12 gruppi / 218 record. Qualsiasi modifica richiede la
riesecuzione dei test di integrazione con le fixture.

**Conseguenza da accettare:** il codice è ora duplicato fra due repository. Se il parser
evolve altrove, l'allineamento è manuale. Data la stabilità del formato PDF di Buona
Caccia e l'unicità dell'autore, il costo è accettabile e in cambio Catello non dipende
dalla pubblicazione di un pacchetto esterno.

**Le fixture PDF non sono versionate:** contengono dati personali di soci reali. I test
di integrazione si auto-escludono se assenti (`pytest.mark.skipif`), quindi la CI resta
verde. Istruzioni in `apps/anagrafica/tests/fixtures/pdf/README.md`.

### D-08 — Gli incarichi in unità vanno persistiti, non solo derivati

`Dashboard_Zona` scarta l'incarico: cerca le sottostringhe `CAPO GRUPPO`, `SUPPORTO`,
`ASSISTENTE ECCLESIASTICO` per ricavare un flag booleano e una branca, e getta il resto.

Catello persiste il record completo in `IncaricoUnita`, da cui `branca` e `is_capogruppo`
sono **derivati**, non sostitutivi.

Vocabolario chiuso delle funzioni, verificato sui 218 record di test del 2026 e
sui 204 del 2027, dove compare per la prima volta `SERVIZIO DI FORMATORE`:

| Valore nel PDF | Costante |
| --- | --- |
| `CAPO UNITÀ` | `CAPO_UNITA` |
| `AIUTO CAPO UNITÀ` | `AIUTO_CAPO_UNITA` |
| `CAPO GRUPPO` | `CAPO_GRUPPO` |
| `ASSISTENTE ECCLESIASTICO DI GRUPPO` | `AE_GRUPPO` |
| `ASSISTENTE ECCLESIASTICO DI UNITA` | `AE_UNITA` |
| `SERVIZIO DI SUPPORTO AL GRUPPO` | `SUPPORTO_GRUPPO` |
| `SERVIZIO DI SUPPORTO ALL'AZIONE EDUCATIVA` | `SUPPORTO_AZIONE_EDUCATIVA` |
| `SERVIZIO DI FORMATORE` | `FORMATORE` (dal 2027) |
| `MAESTRO DEI NOVIZI` | `MAESTRO_NOVIZI` |
| *(nessun incarico nell'anno)* | `A_DISPOSIZIONE` — valore **derivato**, mai presente nel PDF né persistito in `IncaricoUnita` (D-31) |

Codici unità osservati, deterministici:

| Prefisso | Branca | Genere unità |
| --- | --- | --- |
| `G1` | Adulti (Comunità Capi) | — |
| `H1` / `I1` | L/C | maschile / femminile |
| `L1` | L/C | misto |
| `M1` / `N1` | E/G | maschile / femminile |
| `O1` | E/G | misto |
| `T1` | R/S | misto |
| `P1` | R/S | femminile (visto nel 2027) |

> *Inferenza da verificare su più annualità:* l'associazione `H1`/`M1` → maschile e
> `I1`/`N1` → femminile è dedotta dal campione 2026 (16 unità maschili e 16 femminili,
> conteggi coerenti). Il valore autorevole resta `genere_unita` restituito dal parser,
> che va usato in scrittura; la tabella serve solo come controllo di coerenza.

**Gestione delle anomalie.** Sul campione, 1 record su 218 (0,5 %) presenta testo
corrotto da interleaving del text layer:
`funzione = "SERVIZIO DIin CSsoli R SUPPORTO AL GRUPPO"` (socio 415049, gruppo E2000).

Regola: ciò che **non corrisponde esattamente** a un valore del vocabolario chiuso **non
viene scritto** e finisce nel report anomalie dell'importazione per risoluzione manuale.
È vietato normalizzare per somiglianza, fare fuzzy matching o "indovinare" il valore
più probabile.

### D-09 — Snapshot delle autorizzazioni: la più recente vince, contro il database

I PDF sono **snapshot datati** della stessa autorizzazione di gruppo. Verificato:
Avellino 3 ha due file, aggiornati al 29/10/2025 (23 record) e al 08/05/2026 (22
record), con stesse unità, due uscite e un ingresso.

Regole di importazione:

1. Ogni gruppo ha in database `data_autorizzazione` (l'ultima importata).
2. Un PDF con `data_aggiornamento` **strettamente anteriore** a quella già registrata
   viene **rifiutato** e segnalato, mai applicato. Senza questo controllo, ricaricare un
   file vecchio resuscita capi già usciti. Un PDF con `data_aggiornamento` **uguale**
   a quella registrata viene invece **applicato**: è il reimport dello stesso snapshot
   (stesso file ricaricato, o un secondo caricamento della stessa esportazione), e deve
   poter sovrascrivere senza errore — vedi il punto 5.
3. Se un caricamento contiene più PDF, si processano in ordine di `data_aggiornamento`
   **crescente**, e per ogni codice gruppo si applica solo il più recente.
4. Un socio può comparire in gruppi diversi nello stesso anno: verificato, il socio
   1690974 risulta in E3471 (15/01/2026) e in E1681 (08/05/2026). Con
   `unique_together (codice_socio, anno_scout)` vince l'ultima scrittura, quindi
   **l'ordine deterministico del punto 3 è ciò che rende corretto il risultato**.
5. L'importazione è idempotente: rieseguire lo stesso file (stessa `data_aggiornamento`,
   stesso contenuto) non cambia lo stato risultante, anche se tecnicamente cessa e
   ricrea gli `IncaricoUnita` coinvolti.

### D-10 — Regole di calcolo del contributo

**Unità di contributo: la partecipazione**, non il capo. Un capo che frequenta due campi
nello stesso anno associativo genera due partecipazioni e conta due volte nel divisore.

Sia:

- `B` = budget della campagna (`Campagna.budget`)
- `N` = numero di partecipazioni in stato `APPROVATA` (le respinte e le non valutate
  sono escluse)
- `T` = tetto massimo per partecipazione (`Campagna.tetto_per_partecipazione`, default
  50,00 €)
- `q_i` = quota di iscrizione effettivamente versata per la partecipazione *i*

Allora:

```
quota_proporzionale = B / N                       (Decimal, nessun arrotondamento qui)
importo_i = min(quota_proporzionale, T, q_i)      arrotondato a 2 decimali ROUND_DOWN
```

Il troncamento per difetto garantisce `Σ importo_i ≤ B` in ogni caso.

**Residuo.** `B − Σ importo_i` **resta alla Zona**: nessuna redistribuzione, nessun
secondo giro di calcolo. Il residuo è mostrato nel riepilogo come voce esplicita.

**Anno associativo:** 1 ottobre → 30 settembre dell'anno successivo. `Campagna.anno` è
l'anno di chiusura (es. campagna 2026 = 01/10/2025 – 30/09/2026). Le partecipazioni sono
ammissibili solo se `data_inizio` cade nella finestra.

L'implementazione vive in **`apps/contributi/calcolo.py`** ed è l'**unica** fonte di
verità: view, simulazione, export e report chiamano la stessa funzione. Nessuna
duplicazione della formula altrove.

### D-11 — Tipologie di campo, approvazione e quota di default

```
TipologiaCampo
    codice                  # CFM, CFA, CCG, ALTRO, ...
    nome
    approvazione_automatica = BooleanField
    quota_default           = DecimalField(null=True)
    livello                 = ZONA | REG | NAZ | ALTRO
    attiva                  = BooleanField
```

- `CFM`, `CFA`, `CCG`: `approvazione_automatica = True`, `quota_default = 51.50`.
  La segreteria verifica solo l'effettiva partecipazione; non serve delibera del Comitato.
- Tutte le altre tipologie: `approvazione_automatica = False`, valutazione del Comitato
  di Zona con esito motivato.

`quota_default` **precompila** `Partecipazione.quota_versata`, che resta **modificabile
dal gruppo**: è la spesa reale sostenuta e concorre al tetto `min(...)` di D-10. Non è
un tetto in sé.

**Chi imposta budget, tetto e parametri di campagna:** ruoli effettivi da `SEGRETERIA` in
su, inclusi i Responsabili di Zona. **I delegati sono esclusi** da queste operazioni,
anche se delegati a un ruolo che le consentirebbe.

**Documentazione probatoria:** non obbligatoria all'inserimento. Il Comitato può
richiederla su una singola partecipazione; la richiesta porta la partecipazione in stato
`DOCUMENTI_RICHIESTI` e il gruppo carica un allegato. Nessun upload obbligatorio nel
flusso ordinario.

### D-12 — Macchine a stati (django-fsm-2)

**`Campagna`**

```
APERTA ──► IN_VALUTAZIONE ──► CHIUSA ──► LIQUIDATA
```

| Transizione | Chi | Effetto |
| --- | --- | --- |
| `APERTA → IN_VALUTAZIONE` | Segreteria+ | Blocca l'inserimento; le auto-approvabili passano ad `APPROVATA` |
| `IN_VALUTAZIONE → CHIUSA` | Segreteria+ | Esegue il calcolo definitivo, congela gli importi, sblocca la visibilità cross-gruppo |
| `CHIUSA → LIQUIDATA` | Segreteria+ | Registra l'avvenuto bonifico (data + riferimento) |

Il passaggio a `CHIUSA` è consentito solo se **nessuna** partecipazione è in
`INSERITA` o `DOCUMENTI_RICHIESTI`.

**`Partecipazione`**

```
INSERITA ──► APPROVATA
         └─► RESPINTA
         └─► DOCUMENTI_RICHIESTI ──► APPROVATA | RESPINTA
```

`RESPINTA` richiede **sempre** una causale non vuota, senza eccezioni. Per il
respingimento automatico dovuto alla disattivazione del gruppo la causale è «Gruppo non
più attivo» (D-24). Tutte le transizioni sono tracciate
(`valutata_da`, `data_valutazione`) e registrate in auditlog.

### D-13 — Visibilità

| Soggetto | Prima della chiusura | Dopo `CHIUSA` |
| --- | --- | --- |
| Account di gruppo | Solo le proprie partecipazioni e i propri importi | Le proprie in dettaglio + **totali** degli altri gruppi |
| Segreteria / RdZ / Comitato | Tutto | Tutto |
| Delegato | Come il ruolo delegato, meno i parametri di campagna | idem |

Il dettaglio nominativo dei capi di **altri** gruppi non è mai esposto agli account di
gruppo: dopo la chiusura vedono l'importo totale per gruppo, non l'elenco dei capi.

La funzione `partecipazioni_visibili(utente, campagna)` in
`apps/contributi/visibilita.py` è l'unica fonte di verità, usata da view, export e
futura API.

### D-14 — Dati bancari e file bonifici

`Gruppo.iban` e `Gruppo.intestazione_conto` sono inseriti **dal gruppo stesso**.

- Validazione IBAN completa: lunghezza per paese e **checksum mod-97** (ISO 13616), non
  solo regex di forma.
- Ogni modifica è registrata in auditlog con utente e timestamp.
- Visibile solo al gruppo proprietario e ai ruoli da `SEGRETERIA` in su. Mai in liste,
  mai in export non bancari, mai nei log applicativi.
- Il passaggio della campagna a `CHIUSA` richiede che tutti i gruppi con almeno una
  partecipazione approvata abbiano un IBAN valido; in caso contrario, elenco bloccante.

**File bonifici:** calcolato **al momento della generazione** sommando le partecipazioni
secondo l'attribuzione corrente (D-29), non da un aggregato congelato alla chiusura.
Esportazione **CSV e XLSX** con una riga per gruppo
(`codice`, `denominazione`, `intestazione_conto`, `iban`, `importo`, `causale`). Un unico
bonifico annuale dopo il 20 settembre. Causale standard parametrizzabile, default:
`Contributo FoCa <anno> - AGESCI Zona Hirpinia`.

SEPA XML `pain.001.001.03` è **rinviato a v1.1**: valutato in progettazione, non
necessario per la v1 (il volume è di ~12 bonifici l'anno, il data entry manuale è
sostenibile e il formato XML richiede dati aggiuntivi dell'ordinante non ancora
disponibili).

### D-15 — Tema e branding

`django-agesci-campania-theme >= 3.0.0a11` (PyPI, serie 3.x su Bootstrap 6 alpha), installato con `uv add`.

```python
AGESCI_THEME_BRANCA = "capi"           # viola, coerente con l'emblema di Zona
AGESCI_THEME_NOME = "Zona Hirpinia"
AGESCI_THEME_LOGO_NAVBAR = "core/img/CAMPANIA_HIRPINIA.png"
```

Il tema fornisce già l'emblema Hirpinia via `{% emblema_zona "hirpinia" %}`.
**Nessun CSS custom**: i colori si ottengono dalle utility del tema
(`bg-ag-viola`, `text-ag-*`, `{% branca_bg %}`). Le classi `bg-zona` e
`card-header-zona` di `Dashboard_Zona` non vanno portate.

Palette ufficiale di riferimento: viola `#7A1E99`, viola scuro `#622599`, oro `#FFCC1E`.
Il rosso R/S corretto è `#EF3340` (il valore RGB del manuale 2011 per il Pantone 032C è
un refuso di stampa confermato).

### D-16 — Simulazione del calcolo

Si mantiene il flag `is_simulazione` di `Dashboard_Zona`: la segreteria può eseguire il
calcolo a vuoto quante volte vuole prima di chiudere, senza scrivere gli importi
definitivi. Funzionalità non richiesta esplicitamente ma già presente, utile e a costo
zero nel porting.

### D-17 — Niente Celery in v1

Le operazioni pesanti (import CSV ~200 righe, parsing di ~15 PDF, calcolo su ~50
partecipazioni) sono rare e completano in pochi secondi. Introdurre Celery aggiungerebbe
broker, worker e complessità di deploy senza beneficio.

L'import PDF gira **in-request** con `transaction.atomic`. Se in esercizio i tempi
superano i 30 s, si valuta Celery in v1.1 (l'interfaccia di importazione va scritta in
modo da non precludere l'asincronia: funzione pura chiamata da view, non logica
nella view).

Di conseguenza **Redis non è previsto** nella v1: cache locmem in dev, database cache in
prod.

### D-18 — Deploy

Docker Compose sul pattern Plancia:

- **Sviluppo:** PostgreSQL in Docker, Django sull'host.
- **Produzione:** tutto in Docker tranne il reverse proxy, selezionabile con
  `configure-prod.sh` (nginx in Docker, nginx su host, Apache su host).

Domini: `segreteria.agescihirpinia.it` (primario), `catello.agescihirpinia.it` (alias).
Entrambi in `ALLOWED_HOSTS` e `CSRF_TRUSTED_ORIGINS`.

### D-19 — Invio email: provider selezionabile, autenticazione moderna

L'invio email è un componente astratto con più implementazioni, selezionabile con la
variabile d'ambiente `EMAIL_PROVIDER`. Tutto il codice applicativo (incluso allauth)
usa `django.core.mail` e **non conosce il provider attivo**.

| `EMAIL_PROVIDER` | Autenticazione | Uso previsto |
| --- | --- | --- |
| `console` | — | Sviluppo |
| `locmem` | — | Test |
| `smtp` | Password + STARTTLS/SSL | Provider generici, Exchange on-premises, fallback |
| `gmail_service_account` | Service account + delega di dominio | Gmail/Workspace, senza token da rinnovare |
| `gmail_oauth` | OAuth utente, scope `gmail.send` | Gmail, quando la delega di dominio non è disponibile |
| `microsoft_graph` | OAuth client credentials, permesso `Mail.Send` | Microsoft 365 / Exchange Online |

Dettaglio in **§ 8**.

### D-20 — Attivazione degli account tramite OTP inviata per email

Accanto alla registrazione autonoma (D-06) esiste un percorso **su iniziativa della
Zona**: `SEGRETERIA`, `ADMIN` e `RDZ` possono attivare gli account delle caselle
istituzionali — dei gruppi e dei Responsabili di Zona — inviando un codice monouso via
email, **anche in modo massivo** selezionando più destinatari.

```
InvitoAttivazione
    email             Email               destinatario
    gruppo            FK(Gruppo, null)    valorizzato per gli account di gruppo
    ruolo_proposto    Char(null)          es. RDZ, per gli account personali
    codice_hash       Char                OTP salvata con hash, mai in chiaro
    stato             INVIATO | USATO | SCADUTO | REVOCATO
    scadenza          DateTime            default: 7 giorni
    tentativi         Int                 massimo 5, poi REVOCATO
    creato_da         FK(Utente)
    inviato_il, usato_il
```

Regole:

- **L'OTP non è mai salvata in chiaro**: si conserva l'hash, si invia il valore una sola
  volta nell'email. Un invito smarrito si riemette, non si recupera.
- Emettere un nuovo invito per lo stesso indirizzo **revoca** il precedente.
- L'OTP consente solo di **impostare la password** e completare il profilo: non
  autentica da sola e non concede permessi prima che la password sia impostata.
- L'invito implica pre-autorizzazione: l'account nasce già associato al gruppo e in
  stato `ATTIVO`, saltando l'approvazione della segreteria prevista da D-06.
- Per `RDZ` (e per ogni ruolo che richiede MFA, D-05) l'attivazione **impone**
  l'iscrizione al secondo fattore prima del primo accesso ai moduli.
- L'invio massivo è tracciato: un record per destinatario, con esito. Un fallimento di
  invio non deve interrompere il lotto.
- Rate limiting sull'inserimento del codice tramite `django-axes`, come per il login.

L'email contiene sia il codice sia un collegamento che lo precompila; entrambi
risolvono allo stesso token monouso.

### D-21 — Caricamento massivo delle partecipazioni da xlsx

Oltre all'inserimento manuale (§ 7), le partecipazioni si possono caricare da file
**xlsx** (accettato anche CSV, stesso schema di colonne).

**Perimetro per ruolo — vincolo di sicurezza, non solo di comodità:**

| Chi carica | Righe ammesse |
| --- | --- |
| Account di gruppo | Solo capi il cui censimento dell'anno riporta **lo stesso ordinale** del gruppo che carica |
| `SEGRETERIA`, `ADMIN`, `RDZ` | Tutti i gruppi della Zona |

Una riga fuori perimetro è un **errore bloccante segnalato**, mai una riga scartata in
silenzio: un gruppo che sbaglia file deve accorgersene.

Colonne del tracciato (modello scaricabile dalla piattaforma):
`codice_socio`, `cognome`, `nome`, `codice_tipologia`, `data_inizio`, `data_fine`,
`luogo`, `quota_versata`. `cognome` e `nome` sono **campi di controllo**: se non
corrispondono all'anagrafica, la riga è segnalata come sospetta e non importata.
`quota_versata` vuota viene precompilata dal `quota_default` della tipologia (D-11).

Flusso obbligatorio in **due fasi**: caricamento → **anteprima** con righe valide,
sospette e in errore → conferma esplicita. Nessuna scrittura prima della conferma.

Idempotenza: la chiave logica è (`campagna`, `capo`, `tipologia`, `data_inizio`). Una
riga già presente non crea un duplicato; se differisce nei restanti campi viene
segnalata come conflitto e lasciata alla decisione dell'utente.

Il caricamento è consentito solo con campagna in stato `APERTA` e dentro la finestra di
inserimento.

### D-22 — Identità persistente del capo e disattivazione (revisione del modello)

**Questa decisione corregge il modello portato da `Dashboard_Zona`.**

Nel progetto originale `Capo` ha `unique_together = ("codice_socio", "anno_scout")`:
un record per persona **per anno**. Con quello schema il requisito "disattivare i capi
non presenti nell'import dell'anno, ma non cancellarli se hanno partecipazioni" non è
esprimibile: un capo assente dall'import semplicemente non ha un record per quell'anno,
quindi non c'è nulla da disattivare, e le partecipazioni degli anni precedenti puntano
a record distinti della stessa persona.

Il modello si separa quindi in **identità** e **censimento annuale**:

```
Capo                                    CensimentoCapo
    codice_socio   Char PK                  capo          FK(Capo)
    nome, cognome                           anno_scout    Int
    sesso, data_nascita, CF                 gruppo        FK(Gruppo)
    email, cellulare                        branca        derivata
    attivo         Bool                     is_capogruppo derivata
    data_disattivazione                     livello_foca  Int
    utente         FK(Utente, null)         comunita_socio, status_socio
                                            unique: (capo, anno_scout)
```

Regole di disattivazione:

> Completate da D-75: capi creati dall'autorizzazione, chiusura degli accessi, archivio.

1. L'import CSV dell'anagrafica (§ 6.1) è **l'unica fonte** che disattiva: è l'elenco
   autorevole dei censiti. L'import delle autorizzazioni non disattiva nessuno.
2. La disattivazione si applica **solo entro il perimetro del file importato**: i capi
   dei gruppi presenti nel file e assenti dalle sue righe. Se un import copre parte
   della Zona, i capi degli altri gruppi restano invariati.
3. Disattivare significa `attivo = False` più `data_disattivazione`. **Nessuna
   cancellazione**, mai automatica.
4. La disattivazione è **reversibile**: se il capo ricompare in un import successivo,
   torna attivo e la data si azzera.
5. Un capo disattivato non è selezionabile per nuove partecipazioni, ma resta
   consultabile e conserva lo storico.

Regole di cancellazione:

- `Partecipazione.capo` usa `on_delete=PROTECT`. Un capo con almeno una partecipazione
  **non è cancellabile**, in nessuna circostanza e da nessun ruolo.
- La cancellazione di un capo senza partecipazioni è riservata ad `ADMIN`, manuale,
  con conferma esplicita, e registrata in auditlog.
- Coerente con A-4: nessuna procedura automatica di purge.

Il report dell'importazione elenca sempre, in sezione separata, i capi disattivati in
quella esecuzione: è l'informazione che la segreteria usa per verificare i trasferimenti
e le uscite dalla Comunità Capi.

### D-23 — Esportazione dell'anagrafica

Export dei capi in **xlsx** e **csv**, con filtri e raggruppamenti.

Filtri: anno associativo, gruppo (di censimento **o** di servizio), unità, funzione,
livello FoCa, stato (attivi / disattivati / entrambi).

Ogni riga riporta **entrambe** le colonne, `gruppo_censimento` e `gruppo_servizio`
(D-34): un export che ne mostri una sola è ambiguo.

Raggruppamento selezionabile, che determina la struttura del file:

| Raggruppamento | xlsx | csv |
| --- | --- | --- |
| Nessuno | foglio unico | file unico |
| Per unità di servizio | un foglio per unità | colonna `unita` + ordinamento |
| Per funzione (ruolo) | un foglio per funzione, incluso «A disposizione» | colonna `funzione` + ordinamento |
| Per livello FoCa | un foglio per livello | colonna `livello_foca` + ordinamento |

Un capo con incarichi in più unità compare in più fogli: è corretto, riflette il
servizio reale. Il conteggio totale va quindi indicato come numero di **capi distinti**,
non come somma delle righe, per non generare letture errate.

**Perimetro:** un account di gruppo esporta solo i propri capi; `SEGRETERIA`, `ADMIN` e
`RDZ` tutta la Zona.

**Protezione dei dati.** L'export contiene dati personali (codice fiscale, residenza,
recapiti). Quindi:

- due profili di colonne: **minimo** (nome, cognome, gruppo, unità, funzione, livello
  FoCa) come default, ed **esteso** (con recapiti e dati anagrafici) selezionabile
  esplicitamente;
- ogni esportazione è registrata (`EsportazioneAnagrafica`: utente, filtri, profilo
  colonne, numero di righe, timestamp) e visibile ad `ADMIN`;
- il file non viene conservato sul server dopo il download.

CSV in UTF-8 **con BOM** e separatore `;`, per apertura diretta in Excel italiano.
Non si replica la riga `sep=,` di BuonaStrada: è una stranezza del gestionale, non uno
standard da propagare.

### D-24 — Ciclo di vita del gruppo, gestito da interfaccia

Lo stato di un gruppo **non** è un booleano: è una proprietà dell'anno associativo, e
un gruppo può entrare o uscire in corso d'anno.

```
StatoGruppoAnno
    gruppo        FK(Gruppo)
    anno_scout    Int
    attivo        Bool
    motivo        Text
    disposto_da   FK(Utente)
    disposto_il   DateTime
    unique: (gruppo, anno_scout)
```

Risoluzione dello stato per un anno *X*: vale il record con `anno_scout` più alto fra
quelli ≤ *X*. Così una disattivazione **si propaga agli anni successivi** finché non
viene disposto un nuovo stato, che è esattamente il comportamento richiesto. Il metodo
`Gruppo.e_attivo(anno)` è l'unico punto che implementa questa risoluzione.

**La disattivazione vale per l'intero anno associativo in cui avviene**, quindi
retroattivamente dal 1° ottobre. Conseguenze:

- l'account funzionale del gruppo non può più autenticarsi;
- il gruppo non compare fra i destinatari degli inviti (D-20), né nei bonifici;
- i suoi capi non sono selezionabili per nuove partecipazioni. `Capo.attivo` **non**
  viene toccato: resta governato dall'import (D-22), e la selezionabilità si calcola
  come `capo.attivo AND gruppo.e_attivo(anno)`. Due fonti di verità sullo stesso flag
  divergerebbero.

**Durata minima.** Una disattivazione copre **almeno l'intero anno associativo** in cui
avviene. Non è quindi possibile riattivare un gruppo nello stesso anno in cui è stato
disattivato: la riattivazione può disporsi al più presto per l'anno successivo, anche in
corso d'anno.

**Effetto sul contributo (A-6, deciso).** Un gruppo disattivato **non ha diritto ad
alcun contributo per quell'anno**, nemmeno per il periodo in cui era attivo. Le sue
partecipazioni passano a `RESPINTA` con causale «Gruppo non più attivo» e, essendo
respinte, escono dal divisore *N* (D-10).

La causale di respingimento è **sempre obbligatoria**, per qualunque respingimento e non
solo per questo: una partecipazione respinta senza motivazione è indistinguibile da un
errore.

**Ordine delle operazioni.** Prima si ri-attribuiscono le partecipazioni dei capi
trasferiti al nuovo gruppo (D-29), poi si respinge ciò che resta attribuito al gruppo
disattivato. Invertendo l'ordine si respingerebbero partecipazioni di capi che nel
frattempo sono passati a un gruppo attivo e che quindi il contributo lo meritano.

La disattivazione richiede motivazione obbligatoria e conferma esplicita che elenca
quante partecipazioni verranno respinte e quante ri-attribuite altrove.

**Disattivazione a campagna già chiusa (A-10, deciso).** Se la campagna è `CHIUSA` con
importi già congelati e comunicati, ma il bonifico non è ancora partito:

1. **Prima** si ri-attribuiscono le partecipazioni dei capi nel frattempo passati ad
   altri gruppi (D-29). L'importo congelato non cambia: cambia solo il destinatario, e il
   nuovo gruppo lo incassa regolarmente.
2. **Poi** le partecipazioni che restano attribuite al gruppo disattivato non vengono
   pagate.
3. Gli importi degli **altri** gruppi restano invariati: nessun ricalcolo, nessuna
   ridistribuzione. Erano già stati comunicati e ricalcolarli significherebbe smentirli.
4. La somma non erogata confluisce nel **residuo che torna alla Zona** (D-10).

A campagna `LIQUIDATA` non si fa nulla: il denaro è già uscito, e la disattivazione
produce effetti solo dall'anno successivo.

Il fatto che il totale per gruppo si calcoli al momento della generazione del file
bonifici (D-29) è ciò che rende possibile tutto questo senza ricalcoli: la
ri-attribuzione sposta una riga da un gruppo all'altro, non tocca gli importi.

> **Nota sull'attribuzione a cavallo d'anno.** Il bonifico si dispone dopo il 20 settembre,
> a ridosso della chiusura dell'anno associativo. Se un ritardo lo porta oltre il 1°
> ottobre e nel frattempo l'anagrafica del nuovo anno registra un trasferimento, vale
> l'attribuzione **in essere al momento della generazione del file**. È la lettura
> coerente con «il contributo segue il capo», ed è l'unica che non richiede di
> ricostruire uno stato passato al momento di pagare.

**Aggiunta di un gruppo in corso d'anno**, da interfaccia, per `SEGRETERIA` in su:

1. **Riattivazione** di un gruppo esistente: nuovo `StatoGruppoAnno` con `attivo=True`,
   per un anno **successivo** a quello della disattivazione. Anagrafica, capi e storico
   restano quelli di prima.
2. **Nuovo gruppo**: `codice` (ordinale) **obbligatorio**, validato nel formato
   osservato (`E` + 4 cifre) e univoco. Se l'ordinale corrisponde a un gruppo esistente
   ma disattivato, l'interfaccia **non crea un duplicato**: propone la riattivazione.

Il gruppo creato manualmente ha `origine = MANUALE`; l'import successivo di BuonaStrada
ne aggiorna i dati senza sovrascrivere lo stato disposto da interfaccia. Alla creazione
va inserita l'email istituzionale, che alimenta l'allowlist (D-06) e rende possibile
l'invito con OTP.

### D-25 — Recupero autonomo dell'OTP scaduta

L'email di attivazione (D-20) contiene, oltre al codice e alle istruzioni, anche
**come procedere se il codice è scaduto**: un collegamento alla pagina di richiesta di
un nuovo codice, utilizzabile dal destinatario senza passare dalla segreteria.

Regole della pagina di recupero:

- richiede solo l'indirizzo email;
- risponde **sempre allo stesso modo**, che l'indirizzo esista o meno: non deve
  rivelare quali caselle sono censite (prevenzione dell'enumerazione);
- emette un nuovo codice solo se per quell'indirizzo esiste un invito in stato
  `SCADUTO` o `INVIATO`, e se il gruppo o il ruolo associato è ancora attivo (D-24);
- il nuovo codice **revoca** il precedente;
- rate limiting per indirizzo e per IP (`django-axes`), per evitare che diventi un
  canale di invio massivo verso terzi;
- un invito in stato `REVOCATO` (per esaurimento tentativi) **non** è recuperabile in
  autonomia: richiede l'intervento della segreteria. È la differenza fra «ho aspettato
  troppo» e «qualcuno ha provato a indovinare».

### D-26 — Delega a iniziativa del titolare del ruolo

**Questa decisione estende D-04**, dove la delega era prerogativa dei soli `ADMIN`.

Chi detiene un ruolo **effettivo** può delegarlo. Un account di gruppo può quindi
abilitare in autonomia altre persone — un capogruppo, un incaricato di segreteria — allo
stesso ruolo e sullo stesso perimetro, senza passare dalla Zona.

Vincoli:

| Regola | Motivo |
| --- | --- |
| Solo un ruolo **effettivo** è delegabile; un delegato non può ri-delegare | Evita la propagazione incontrollata (già in D-04) |
| La delega **non può eccedere** la scadenza del ruolo di origine | Un delegato non deve sopravvivere al delegante |
| Revoca o scadenza del ruolo di origine **revoca a cascata** le sue deleghe | Altrimenti un gruppo disattivato lascerebbe accessi attivi |
| Perimetro identico a quello del delegante, mai più ampio | Un CG del gruppo E0133 delega solo su E0133 |
| Numero massimo di deleghe attive per ruolo: **3**, configurabile | Limite pratico contro la diffusione silenziosa degli accessi |
| `SEGRETERIA` e `ADMIN` vedono e revocano **qualsiasi** delega | Serve una via di rimedio centrale |
| I parametri di campagna restano preclusi ai delegati (D-11) | Invariato |

**Invito del delegato.** Se la persona non ha ancora un account, il delegante la invita
direttamente per email: si riusa `InvitoAttivazione` (D-20) con `ruolo_proposto`
valorizzato e un riferimento alla `Delega` creata in stato pendente. La delega diventa
effettiva **solo** ad attivazione completata; se l'invito scade o viene revocato, decade
anche la delega pendente.

Ogni creazione, attivazione e revoca di delega è notificata per email al delegante e
registrata in auditlog. La segreteria ha una vista d'insieme di tutte le deleghe attive
nella Zona, con scadenza: senza quella vista, la delega distribuita diventa un accesso
non governato.

### D-27 — Impersonificazione da parte degli amministratori

Gli `ADMIN` possono operare come un altro utente, con `django-hijack`.

- Solo `ADMIN`. Nessun altro ruolo, nemmeno per delega.
- **Banner permanente e non chiudibile** durante l'impersonificazione, con l'indicazione
  di chi si sta impersonando e il pulsante per uscire.
- Inizio e fine sono registrati in auditlog. Ogni azione compiuta in impersonificazione
  conserva **entrambe** le identità: `eseguito_da` (l'utente impersonato) e
  `eseguito_da_reale` (l'amministratore). Un'azione tracciata su una sola identità
  renderebbe l'audit inutilizzabile proprio nei casi in cui serve.
- **Azioni precluse durante l'impersonificazione**, anche se il ruolo impersonato le
  consentirebbe:
  - modifica di IBAN e intestazione del conto;
  - modifica di password, email e MFA dell'utente impersonato;
  - cancellazioni;
  - transizioni di campagna verso `CHIUSA` e `LIQUIDATA`.

  Sono le azioni irreversibili o che spostano denaro: devono richiedere che il
  legittimo titolare sia realmente presente.
- L'utente impersonato riceve una notifica email a fine sessione, con data e nome
  dell'amministratore. È una scelta di trasparenza, non un requisito tecnico.

Oltre all'impersonificazione di un utente reale, l'interfaccia offre una **vista di
prova per ruolo** in sola lettura («vedi la piattaforma come un account di gruppo»),
utile per verificare i permessi senza toccare l'account di nessuno.

### D-28 — Molteplicità dei ruoli

Un utente può detenere **più ruoli contemporaneamente**, effettivi o per delega, anche
su perimetri diversi: una persona può essere CG del gruppo E0133, delegata al ruolo del
gruppo E0134 e membro del Comitato di Zona.

> **Superata in parte da D-73 (2026-12-28).** Si possono ancora detenere più ruoli, ma si
> opera con **uno solo alla volta**: «unione» e «più permissivo», qui sotto, valgono solo dove
> non c'è un ruolo in uso (comandi di gestione, link iCal).

- Nessun vincolo di unicità su `Ruolo.utente`: il modello lo consente già.
- I permessi sono l'**unione** dei ruoli attivi non scaduti e delle deleghe attive non
  scadute. `ruoli_effettivi()` (D-04) restituisce un insieme, mai un singolo valore.
- Il perimetro è a sua volta l'unione: `gruppi_visibili(utente, anno)` in
  `apps/accounts/permessi.py` restituisce l'insieme dei gruppi su cui l'utente può
  operare, tenendo conto sia dei ruoli sia dello stato del gruppo per quell'anno (D-24).
  **Nessuna view deve ricavare il gruppo da `utente.gruppo`**: quel campo identifica
  l'account funzionale, non il perimetro operativo.
- Quando i ruoli danno permessi diversi, vale il più permissivo; le esclusioni esplicite
  (parametri di campagna preclusi ai delegati, D-11) restano tali anche se l'utente ha
  contemporaneamente una delega e un ruolo effettivo minore.
- L'interfaccia mostra i ruoli attivi dell'utente e, dove il perimetro è ambiguo (più
  gruppi), richiede la selezione esplicita del gruppo su cui si sta operando prima di
  scrivere dati.

### D-29 — Mobilità dei capi fra gruppi

Un capo cambia gruppo nel corso degli anni, e può cambiarlo anche **in corso d'anno**:
verificato in audit, il socio 1690974 compare nell'autorizzazione di E3471 aggiornata al
15/01/2026 e in quella di E1681 aggiornata al 08/05/2026.

La separazione fra `Capo` (identità, PK `codice_socio`) e `CensimentoCapo` (anno +
gruppo) introdotta da D-22 regge la mobilità senza modifiche. Ne discendono però quattro
regole che vanno rispettate ovunque.

**1. Il gruppo di appartenenza è sempre relativo a un anno.** Non esiste «il gruppo di
un capo»: esiste il gruppo del suo censimento per un dato anno. Ogni query che collega
un capo a un gruppo deve passare da `CensimentoCapo` con l'anno esplicito. Un accesso a
`capo.gruppo` non deve essere possibile, perché il campo non esiste sul modello.

**2. Il contributo segue il capo.** Se un capo cambia gruppo, la sua partecipazione viene
**ri-attribuita** al nuovo gruppo, che diventa il destinatario del bonifico.

Questo corregge una scelta opposta, precedentemente adottata in questo documento, per cui
`Partecipazione.gruppo` restava congelato al gruppo di appartenenza al momento del campo.
La regola vigente è la ri-attribuzione.

Conseguenze operative:

- `Partecipazione.gruppo` è **aggiornabile** in seguito a un trasferimento rilevato, e
  ogni aggiornamento è tracciato in auditlog con il gruppo di provenienza.
- **Gli aggregati per gruppo non si congelano.** A campagna `CHIUSA` si congelano gli
  importi **per partecipazione** (`ContributoPartecipazione`); il totale per gruppo e il
  file bonifici si calcolano **al momento della generazione**, sommando le
  partecipazioni secondo l'attribuzione corrente. Congelare `ContributoGruppo` alla
  chiusura renderebbe impossibile spostare il versamento senza ricalcolare tutto.
- La ri-attribuzione **non cambia l'importo**: sposta il destinatario, non la cifra.
- A campagna `LIQUIDATA` non si ri-attribuisce più nulla: il bonifico è già partito.

Conseguenza sulla visibilità (D-13): un gruppo vede le partecipazioni attualmente
attribuite a sé. Il gruppo di provenienza smette di vedere quelle trasferite; il gruppo
di destinazione le vede, importo compreso, perché ne è il destinatario.

**3. Un trasferimento non è un'uscita.** Nella disattivazione dei capi (D-22), un capo è
disattivato solo se assente da **tutte** le righe dell'import, non se assente dalle
righe del gruppo che aveva prima. Se compare sotto un altro ordinale, è un
trasferimento: il censimento dell'anno viene aggiornato al nuovo gruppo e il capo resta
attivo.

Questa distinzione conta anche oltre l'anagrafica: nei conteggi di ricambio della
Comunità Capi, i trasferimenti fra gruppi della stessa Zona non sono né uscite né
ingressi, e sommarli produce numeri gonfiati su entrambi i lati.

**4. Il trasferimento va registrato, non solo applicato.**

```
TrasferimentoCapo
    capo             FK(Capo)
    anno_scout       Int
    gruppo_origine   FK(Gruppo)
    gruppo_destino   FK(Gruppo)
    rilevato_il      DateTime
    origine          IMPORT_CSV | IMPORT_AUTORIZZAZIONI | MANUALE
```

`CensimentoCapo` resta unico per (capo, anno): rappresenta la situazione corrente, non
la cronologia. Il registro dei trasferimenti conserva la storia, compare in una sezione
dedicata del report di importazione ed è ciò che la segreteria consulta quando i conti
di un gruppo non tornano.

**Ordine di applicazione.** Con più fonti nello stesso anno vale la regola di D-09: si
processa in ordine di `data_aggiornamento` crescente e l'ultima rilevazione determina il
censimento corrente. Senza quell'ordine, il gruppo assegnato dipenderebbe dall'ordine dei
file caricati.

**Ruoli legati al gruppo di provenienza.** Vedi **D-30**: il trasferimento **revoca** i
ruoli il cui perimetro è il gruppo che il capo ha lasciato.

### D-30 — `CG` è un ruolo derivato, non un atto amministrativo

I ruoli di Catello non sono tutti della stessa natura, e trattarli allo stesso modo
produce disallineamenti.

| Natura | Ruoli | Origine | Revoca |
| --- | --- | --- | --- |
| **Derivato** | `CG` | L'incarico `CAPO GRUPPO` nell'autorizzazione del gruppo | Automatica, quando il fatto che lo genera cessa |
| **Amministrativo** | `ADMIN`, `SEGRETERIA`, `RDZ`, `AEZ`, `MCZ`, `CGZ`, `IABZ`, `ISZ` | Assegnazione esplicita da interfaccia | Solo manuale |

Essere capogruppo è un **fatto della Comunità Capi**, non una concessione della
piattaforma: risulta dal PDF di autorizzazione. Quando il fatto cambia, il ruolo deve
seguirlo.

**Sincronizzazione all'import.** Il `Ruolo` di tipo `CG`, con perimetro sul gruppo,
si allinea a `CensimentoCapo.is_capogruppo`:

- il capo compare come `CAPO GRUPPO` nell'autorizzazione → il ruolo viene aperto (o
  riaperto) sul gruppo corrispondente;
- il capo si trasferisce a un altro gruppo → il ruolo sul gruppo di **provenienza** viene
  chiuso (`data_fine` alla data di rilevazione, `attivo = False`). Se nel gruppo di
  destinazione risulta capogruppo, ne riceve uno nuovo su quel perimetro;
- il capo resta nel gruppo ma perde l'incarico → il ruolo viene chiuso.

**La revoca è una chiusura, non una cancellazione.** Si valorizza `data_fine`, il record
resta e l'operazione è tracciata in auditlog e riportata in una sezione del report di
importazione. Rimane quindi visibile chi era CG e fino a quando, ed è possibile
correggere a mano un import sbagliato.

**Effetto a cascata sulle deleghe (D-26).** La chiusura del ruolo `CG` revoca le deleghe
che ne discendono. È l'aspetto più importante di questa decisione: senza, un capogruppo
che si trasferisce lascerebbe dietro di sé persone con accesso attivo a un gruppo a cui
nessuno dei due appartiene più.

**Perimetro della revoca.** Si chiudono **solo** i ruoli il cui perimetro è il gruppo
lasciato. I ruoli di Zona — `SEGRETERIA`, `RDZ`, `MCZ`, `CGZ`, `IABZ`, `AEZ`, `ISZ` — non
dipendono dal gruppo di appartenenza e **non** vengono toccati da un trasferimento: un
membro del Comitato di Zona che cambia gruppo resta membro del Comitato.

**Account.** La sincronizzazione agisce sul `Ruolo` solo se il capo ha un account
collegato (`Capo.utente`). Se non ce l'ha, non c'è nulla da aprire o chiudere: il ruolo
verrà creato all'attivazione dell'account, sulla base del censimento corrente.

### D-31 — Capi senza incarico: «A disposizione»

Un capo censito che nell'anno non ha alcun incarico in unità è **a disposizione** del
proprio gruppo. Non è un'assenza di dato: è una posizione di servizio, e come tale va
mostrata, filtrata ed esportata.

**Come si ottiene.** È un valore **derivato**, non letto dal PDF: nessuna autorizzazione
contiene la dicitura «A disposizione». Segue lo stesso trattamento di `branca` e
`is_capogruppo` (D-08), cioè si calcola all'import e si memorizza sul censimento:

```
CensimentoCapo.a_disposizione = (nessun IncaricoUnita attivo per quel capo in quell'anno)
```

dove «attivo» significa `cessato_il` nullo (D-32). Ricalcolato a ogni importazione delle
autorizzazioni, a ogni assegnazione manuale di incarico e **a ogni trasferimento
rilevato**: chi cambia Co.Ca. torna a disposizione fino a nuovo incarico. **Non si crea alcun record
sintetico in `IncaricoUnita`**: quella tabella contiene solo ciò che il PDF dichiara, e
inserirvi una funzione inventata violerebbe il vincolo di non fabbricare dati.
`A_DISPOSIZIONE` esiste quindi come voce del vocabolario delle funzioni **solo ai fini di
visualizzazione e raggruppamento**, mai come valore persistito.

Conseguenze:

- **Branca**: un capo a disposizione non ha branca di servizio (`NON_ASSEGNATA`), e non
  entra in nessuna pattuglia di branca.
- **Export per funzione** (D-23): «A disposizione» è uno dei fogli, alla pari degli
  altri. Un capo che vi compare non compare in nessun altro foglio.
- **Elenchi e schede**: la posizione è mostrata esplicitamente, non come campo vuoto. Un
  campo vuoto si legge come dato mancante; «A disposizione» si legge come informazione.
- **Contributo formazione capi**: nessun effetto. Un capo a disposizione è censito e può
  partecipare ai campi come chiunque altro.
- **`E9001`**: si applica eccome, ed è anzi la posizione tipica dei censiti a livello di
  Zona, che non prestano servizio in una Comunità Capi di gruppo. Fanno eccezione i
  detentori di un ruolo di Zona, mostrati con quel ruolo — vedi D-33.
- **Segnale per la segreteria**: il report di importazione riporta il conteggio dei capi
  a disposizione per gruppo. Un numero anomalo indica quasi sempre un'autorizzazione non
  caricata o caricata parziale, non una Co.Ca. con molti capi fuori servizio.

### D-32 — Incarichi al trasferimento e assegnazione manuale

**Il trasferimento azzera gli incarichi.** Quando l'import anagrafico rileva che un capo
è passato a un'altra Co.Ca. (D-29), gli incarichi che aveva nel gruppo di provenienza
**cessano** per quell'anno: appartenevano a quella Comunità Capi, non alla persona. Il
capo entra nel gruppo di destinazione come **«A disposizione»** e ci resta finché non
accade una di queste due cose:

1. viene importata l'autorizzazione del gruppo di destinazione, che dichiara il nuovo
   incarico;
2. un incarico viene assegnato **manualmente** da interfaccia.

Questo risolve una finestra temporale reale: l'anagrafica rivela il trasferimento
appena la segreteria importa il CSV, ma l'autorizzazione aggiornata del gruppo di
destinazione può arrivare mesi dopo. Nel frattempo il capo non deve risultare né in un
limbo né, peggio, ancora capo unità in un gruppo che ha lasciato.

**Cessazione, non cancellazione.** `IncaricoUnita` acquisisce `cessato_il` (nullable):
gli incarichi del gruppo di provenienza vengono chiusi, non eliminati. Gli incarichi
*attivi* sono quelli con `cessato_il` nullo, ed è su questi che si calcolano branca,
`is_capogruppo` e `a_disposizione`.

**Assegnazione manuale.**

| Chi | Perimetro |
| --- | --- |
| Account di gruppo | Solo capi censiti nel proprio gruppo nell'anno corrente |
| `SEGRETERIA`, `ADMIN`, `RDZ` | Tutti i gruppi della Zona |

L'incarico manuale ha `origine = MANUALE`, registra autore e data, ed è tracciato in
auditlog. Vale lo stesso vocabolario chiuso di D-08: nessuna funzione libera.

**L'autorizzazione importata prevale sempre.** Quando arriva il PDF di un gruppo, esso
**sostituisce integralmente** gli incarichi di quel gruppo per quell'anno, manuali
compresi. L'assegnazione manuale è un ponte fino all'arrivo del documento ufficiale, non
una fonte concorrente: non si scrive logica che la preservi. Gli incarichi manuali
sostituiti vengono cessati, non cancellati, così resta traccia di chi aveva assegnato
cosa e per quanto tempo.

**Visibilità in anteprima.** La sostituzione resta automatica e non condizionata, ma non
silenziosa: in fase di anteprima (§6.2), prima della conferma esplicita già prevista dal
flusso a due fasi, ogni incarico manuale attivo che il piano andrebbe a sostituire è
segnalato come avviso (non bloccante) nel report anomalie. Chi importa vede quindi cosa
verrà sovrascritto prima di confermare, senza che sia necessario un secondo gate di
conferma dedicato.

**Ruolo `CG` manuale.** Se l'incarico assegnato a mano è `CAPO_GRUPPO`, la
sincronizzazione di D-30 si applica identica: il ruolo di piattaforma segue l'incarico,
qualunque ne sia l'origine.

### D-33 — `E9001`: censimento di Zona e account del Comitato

**Questa decisione corregge D-02 e D-03.**

`E9001` — «COM ZONA HIRPINIA» — non è una Comunità Capi. Assolve a due funzioni distinte
che vanno tenute separate nel modello.

**1. È il contenitore di censimento a livello di Zona.** Vi sono censiti:

- l'**Assistente Ecclesiastico di Zona**, sempre censito in Zona quando la Zona ne ha uno;
- i **capi «a disposizione» della Zona**, cioè adulti censiti che non prestano servizio
  in una Comunità Capi di gruppo.

La composizione è **contingente e variabile**: non è un elenco fisso, non ha una
numerosità attesa, e nessuna logica deve dipendere da quanti o quali soci vi si trovino
in un dato anno. Nel campione 2026 i censiti sono due, ma è una circostanza di
quell'anno, non una regola.

**2. Ospita gli account funzionali del Comitato di Zona**, che sono due:

- `rzm.zonahirpinia@campania.agesci.it` — Responsabile di Zona Maschile
- `rzf.zonahirpinia@campania.agesci.it` — Responsabile di Zona Femminile

**I due RdZ sono censiti nei propri gruppi di appartenenza, non in `E9001`.** L'account
è legato all'organo, la persona al suo gruppo: sono due cose diverse e il modello non
deve confonderle.

#### Conseguenza: account e censimento sono disaccoppiati

`Utente.gruppo` identifica **l'account funzionale**, non dove la persona è censita. Per i
RdZ vale `Utente.gruppo = E9001` mentre il loro `CensimentoCapo.gruppo` è il gruppo di
origine — e può cambiare di anno in anno senza alcun effetto sull'account.

Ne discende, in forma già enunciata da D-28 ma qui decisiva: **il perimetro operativo si
ricava sempre da `gruppi_visibili(utente, anno)`, mai da `utente.gruppo`**. Per un RdZ il
perimetro è l'intera Zona e deriva dal ruolo `RDZ`, non dall'ordinale del suo account.

Un RdZ che sia anche capogruppo del proprio gruppo detiene semplicemente due ruoli
(D-28): `RDZ` sulla Zona e `CG` sul gruppo dove è censito.

#### Numero di account per gruppo

Il vincolo di unicità di D-03 è sostituito da un limite per gruppo:

```
Gruppo.account_consentiti   PositiveSmallInteger, default 1
```

`E9001` vale 2. Il controllo sta nel `clean()` del modello e nel form di attivazione, non
come `UniqueConstraint`, perché il limite non è più uniforme.

**Eccezione all'allowlist derivata (D-06):** per `E9001` l'allowlist **non** si ricava da
`EMAIL GRUPPO`, che nel campione riporta `zonahirpinia@campania.agesci.it`, un indirizzo
diverso da entrambi quelli dei RdZ. Le due voci vanno inserite manualmente e l'import non
deve sovrascriverle.

#### Incarichi e posizione dei censiti in Zona

`E9001` **non ha unità e non ha PDF di autorizzazione** — verificato: nessuno dei 15
documenti del campione lo riguarda. Quindi per i suoi censiti non esistono incarichi in
unità, e la derivazione di D-31 si applica con una sola distinzione:

- chi detiene un **ruolo di Zona** (tipicamente l'AE con `AEZ`) è mostrato con quel
  ruolo;
- tutti gli altri risultano **«A disposizione»**, che per `E9001` non è un residuo ma la
  descrizione esatta della loro posizione.

Non è un'anomalia e non va segnalata come tale: essere censiti in Zona senza incarico è
la situazione normale per questo ordinale.

#### Cosa vale e cosa non vale per `E9001`

| Ambito | Comportamento |
| --- | --- |
| Anagrafica e censimenti | **Incluso** |
| «A disposizione» (D-31) | **Incluso** |
| Account e allowlist | **Incluso**, due voci inserite a mano |
| Invito con OTP (D-20) | **Incluso** |
| Incarichi in unità | **Non applicabile**: nessuna unità, nessuna autorizzazione |
| Inserimento partecipazioni e bonifici | **Escluso** (A-8) |

**A-8 — deciso: `E9001` è escluso dal contributo formazione capi.** Non rappresenta un
gruppo reale ma un contenitore per i capi a disposizione e per l'AE di Zona, e non ha un
IBAN cui liquidare alcunché. I suoi censiti non sono selezionabili per le partecipazioni
e non compaiono nel file bonifici.

L'esclusione riguarda anche i censiti in `E9001` che prestino servizio in un gruppo
reale: poiché la competenza sul contributo segue il **censimento** (A-9), e il loro
gruppo di censimento è escluso, non esiste un gruppo competente a inserire la
partecipazione. Vedi la nota in D-34.

Il flag `Gruppo.is_comitato_zona` governa l'esclusione da partecipazioni e bonifici e
l'assenza di autorizzazione da importare. Non governa account, allowlist né derivazione
di «A disposizione».

### D-34 — Censimento e servizio sono due gruppi distinti

Un capo può essere **censito** in un gruppo e prestare **servizio** in un altro: risulta
nell'anagrafica sotto l'ordinale A e compare con un incarico nell'autorizzazione del
gruppo B. Non è un'anomalia né un trasferimento: è una situazione ordinaria.

Le due informazioni hanno fonti diverse e non vanno mai confuse:

| Concetto | Fonte autorevole | Dove vive |
| --- | --- | --- |
| **Gruppo di censimento** | `RicercaSoci.csv`, campo `ORDINALE` | `CensimentoCapo.gruppo` |
| **Gruppo di servizio** | Intestazione del PDF di autorizzazione | `IncaricoUnita.gruppo_servizio` |

`IncaricoUnita` acquisisce quindi `gruppo_servizio` (FK a `Gruppo`), valorizzato con il
gruppo la cui autorizzazione dichiara l'incarico. Un capo può avere incarichi attivi in
**più gruppi** contemporaneamente.

**L'import delle autorizzazioni non determina più il gruppo del capo.** Prima scriveva
il gruppo sul capo; ora scrive `gruppo_servizio` sull'incarico e non tocca il censimento.
Il censimento si aggiorna esclusivamente dall'anagrafica (eccezione: quello provvisorio di
D-75).

> **Corretta da Andrea il 2026-12-29: a parità di anno vince l'autorizzazione.** Contiene meno
> dati della ricerca soci ma più aggiornati. Un capo passa al gruppo dell'autorizzazione se
> quella del gruppo in cui risulta è arrivata e non lo elenca, e lo elenca quella di un solo
> altro gruppo. Se è in entrambe resta dov'è: è servizio. Se è in più gruppi nuovi resta dov'è,
> con un avviso. Chi è censito nel Comitato non si sposta mai, perché il Comitato non ha
> un'autorizzazione. Vale anche per una ricerca soci caricata dopo i PDF. Un censimento
> confermato che si sposta è un trasferimento (D-29); per uno provvisorio lo registra la ricerca
> soci alla conferma. Regola unica: `presenza.GruppiSecondoAutorizzazioni`.

#### Revisione di D-29: come si rileva un trasferimento

Un trasferimento è un **cambio di gruppo di censimento**, e si rileva **solo**
dall'import di `RicercaSoci.csv`. La comparsa in un'altra autorizzazione non è più
indizio di trasferimento.

> **Correzione di un'inferenza precedente.** Il caso del socio 1690974, presente nelle
> autorizzazioni di E3471 (15/01/2026) e di E1681 (08/05/2026), era stato letto come un
> trasferimento in corso d'anno. Alla luce di questa distinzione è **ambiguo**: può
> essere un trasferimento oppure servizio in due gruppi. Solo il CSV anagrafico lo
> stabilisce, e nel campione disponibile non è verificabile. Va trattato come caso di
> test da chiarire sui dati reali, non come comportamento accertato.

Conseguenze sulle regole già scritte:

- **D-22, disattivazione**: invariata, si basa già sul solo CSV.
- **D-29, cessazione degli incarichi al trasferimento**: si applica agli incarichi nel
  gruppo di **censimento** che il capo lascia. Gli incarichi in un terzo gruppo di
  servizio **non** vengono toccati: dipendono dall'autorizzazione di quel gruppo, non da
  dove il capo è censito.
- **D-30, ruolo `CG`**: il perimetro è il **gruppo di servizio**. Un capogruppo è
  capogruppo del gruppo che guida, indipendentemente da dove è censito.
- **D-31, «A disposizione»**: vale se il capo non ha incarichi attivi in **nessun**
  gruppo. È mostrato come a disposizione del proprio gruppo di censimento.
- **D-21, caricamento xlsx**: il perimetro resta il gruppo di **censimento**, come già
  definito.
- **D-23, export**: il capo compare per il gruppo di censimento e per ciascun gruppo di
  servizio. Le due colonne sono distinte e sempre entrambe presenti; un export che ne
  riporti una sola è ambiguo e va evitato.

#### Visibilità

Un gruppo vede i capi censiti presso di sé **e** quelli che vi prestano servizio pur
essendo censiti altrove. `gruppi_visibili()` (D-28) resta il punto unico che risolve il
perimetro; la funzione simmetrica `capi_visibili(utente, anno)` deve considerare
entrambe le relazioni.

#### Competenza sul contributo: il gruppo di censimento (A-9, deciso)

Quando censimento e servizio divergono, **competente è il gruppo di censimento**: è quel
gruppo a inserire la partecipazione e a riceverne il bonifico.

La scelta ha tre effetti che semplificano il modello:

- **nessuna ambiguità con più gruppi di servizio.** Il censimento è unico per anno
  (`unique_together` su `CensimentoCapo`), quindi il competente è sempre uno solo e non
  serve chiedere all'utente di sceglierlo;
- **coerenza con la ri-attribuzione** di D-29. Un trasferimento *è* un cambio di gruppo
  di censimento, e la competenza segue il censimento: le due regole descrivono lo stesso
  movimento, e la partecipazione si sposta esattamente quando cambia il competente;
- **il perimetro di D-21** (caricamento xlsx delle partecipazioni), già definito sul
  censimento dell'anno, resta valido senza modifiche.

Il gruppo di servizio non acquisisce alcun titolo sul contributo: vede il capo in
anagrafica e ne gestisce gli incarichi, ma non ne inserisce le partecipazioni.

> **Conseguenza da verificare.** Combinata con A-8, questa regola esclude dal contributo
> i censiti in `E9001` **anche quando prestano servizio in un gruppo reale**: il loro
> gruppo di censimento è escluso, e il gruppo di servizio non è competente. Riguarda l'AE
> di Zona e i capi a disposizione della Zona. Se l'intenzione era di ammetterli tramite
> il gruppo di servizio, questa è la riga da cambiare; l'esclusione piena resta comunque
> coerente, se la Zona copre già altrimenti la loro formazione.

#### Ricerca di un capo censito altrove (A-9, deciso)

Per assegnare un incarico a un capo censito in un altro gruppo (D-32), un account di
gruppo lo cerca **esclusivamente per codice socio**. Nessuna ricerca per cognome, nessun
elenco sfogliabile, nessun suggerimento automatico: chi assegna l'incarico conosce già la
persona e ne ha il codice. Un campo di ricerca libero trasformerebbe ogni account di
gruppo in un motore di interrogazione sull'anagrafica dell'intera Zona.

La ricerca restituisce i soli dati necessari a confermare l'identità e ad assegnare
l'incarico — nome, cognome, gruppo di censimento — mai recapiti né dati anagrafici.
L'assegnazione è notificata al gruppo di censimento e alla segreteria, e registrata in
auditlog.

Per `SEGRETERIA`, `ADMIN` e `RDZ` esiste la via alternativa dell'**import
dell'autorizzazione** del gruppo di servizio, che popola gli incarichi in blocco senza
ricerche manuali.

### D-35 — Cardinalità del ruolo `CG`: un gruppo reale per capo, derivazione su `E9001`

**Questa decisione corregge il testo di D-33 sul CG di un RdZ** (righe "Un RdZ che sia
anche capogruppo... detiene semplicemente due ruoli") e integra D-30.

**Un capo ha ruolo `CG` attivo su un solo gruppo reale alla volta.** `E9001` non è un
gruppo reale ai fini di questo vincolo (A-8, D-33): un RdZ può quindi avere
contemporaneamente `CG` sul proprio gruppo di censimento **e** `CG` derivato su `E9001`
(vedi sotto) — è l'unica combinazione ammessa di due `Ruolo(tipo=CG)` attivi per lo
stesso utente.

**`E9001` riceve un `CG` derivato automaticamente da chi detiene ruolo `RDZ` diretto**
(non per delega): finché il ruolo `RDZ` resta attivo, esiste un
`Ruolo(tipo=CG, gruppo=E9001, origine=DERIVATO)` corrispondente; alla chiusura del
`RDZ` (D-30, stesso schema di cessazione: `attivo=False`, `data_fine` valorizzata, mai
delete, cascata sulle deleghe che ne discendono) il `CG` derivato si chiude a sua volta.
Questo **corregge** la lettura precedente di D-33, secondo cui il CG di un RdZ è sempre
e solo quello del proprio gruppo di censimento: quella lettura resta vera per il CG
*non derivato*, ma non esclude più il CG derivato su `E9001`.

**Un gruppo reale ha normalmente due `CG` attivi, un uomo e una donna.** Il sesso usato
per questo vincolo è quello **estratto dal PDF stesso** per ogni riga `CAPO GRUPPO`
(`parser/autorizzazioni.py::_RE_GENDER`, già presente nel testo del PDF accanto alla
data di nascita) — non `Capo.sesso`, che ha fonte diversa (CSV BuonaStrada) e può
essere vuoto o non aggiornato: il dato del PDF è quello legato all'incarico stesso, non
un campo anagrafico separato da tenere sincronizzato. Questa regola vale solo in fase di
**importazione dell'autorizzazione** (unico punto che deriva `CG` da incarico
`CAPO_GRUPPO`, D-30) e produce, senza mai bloccare l'intero import:

- **due `CG` attivi con lo stesso sesso sullo stesso gruppo → errore bloccante** sulla
  riga interessata (unico caso, in tutto il sistema di import, in cui una condizione
  non di perimetro blocca invece di produrre un'anomalia — deviazione dichiarata
  rispetto allo stile generale D-21/D-24, giustificata dal fatto che la situazione non
  è rappresentabile nel dominio, non è un dato "anomalo ma reale");
- **un solo `CG` attivo sul gruppo → anomalia non bloccante** (il secondo posto è
  vacante, situazione reale e temporanea);
- **`CG` con `livello_foca` (da `CensimentoCapo`, D-23) diverso da 5 → anomalia non
  bloccante**, per ciascuno dei due capigruppo;
- **sesso non riconosciuto dal parser per quella riga** → il blocco per "stesso sesso"
  **non si applica** al capo con sesso ignoto (non è verificabile né escludibile), ma la
  situazione produce comunque un'anomalia informativa sul conteggio dei CG del gruppo.

**Violazione di "un solo gruppo reale"**: se l'autorizzazione importata mostra lo stesso
capo come `CAPO_GRUPPO` in due gruppi reali diversi nello stesso anno, è **anomalia non
bloccante** (coerente con lo stile generale di import, D-21/D-24): il sistema non sceglie
arbitrariamente quale gruppo tenere né blocca l'intero import per una situazione che può
riflettere un errore nei PDF quanto un caso reale da verificare a mano.

**La revoca di un `CG` (compreso il derivato su `E9001`) è sempre un atto
amministrativo esplicito** — delibera della Comunità Capi, o dell'Assemblea di Zona per
`E9001`, oppure dimissioni — mai un effetto collaterale automatico di altri dati. Questo
richiede un percorso applicativo di revoca per i ruoli non derivati da incarico (oggi
assente: la sola via era la modifica diretta dei campi da Django admin, senza cascata
sulle deleghe collegate — gap preesistente, colmato da questa stessa decisione
introducendo un service layer dedicato di revoca ruolo).

### D-70 — Modulo Assemblee di Zona

Decisione del 2026-11-10, per l'Assemblea di Zona autunnale del 22/11/2026 (anno scout
2027). Il modulo genera l'elenco degli aventi diritto al voto, il tracciato per l'app di
voto del Nazionale, il foglio presenze cartaceo, gestisce presenze e votazioni durante la
seduta e produce i verbali. Fonte delle regole di voto: *Regolamento dell'Assemblea di
Zona Hirpinia* approvato il 12/11/2023, **applicato alla lettera**.

**Elenco degli aventi diritto separato dall'anagrafica.** Ogni assemblea ha un proprio
elenco, copiato dall'anagrafica al momento dell'import e poi modificato solo lì:
`Capo`, `CensimentoCapo` e `IncaricoUnita` non vengono mai scritti dal modulo. Motivo: i
capi da aggiungere in autunno spesso non hanno ancora un codice socio (che è la PK di
`Capo`, D-02), e le eliminazioni dall'elenco non sono uscite dall'associazione (D-22).
- **Import all'apertura**: creando l'assemblea l'elenco si importa subito da tutti i
  censiti (Comitato compreso, con o senza incarico). Primaverile: anno scout corrente.
  Autunnale: anno scelto **gruppo per gruppo** (autorizzazioni parziali): un gruppo che
  ha già censiti dell'anno corrente in Catello usa quelli, gli altri l'anno precedente.
  Ogni riga ricorda l'anno da cui arriva.
- **Aggiorna gruppo**: quando i dati dell'anno corrente di un gruppo arrivano dopo
  l'apertura, il gruppo si riallinea a quel censimento, con anteprima prima di applicare:
  chi è censito entra o resta, chi non lo è più esce dall'elenco come "non censito"
  (ripristinabile), i capi inseriti a mano ritrovati nel censimento (stesso codice socio,
  o stesso nome e cognome da confermare) diventano importati; i trasferimenti verso
  altri gruppi restano.
- **Modifiche manuali**: eliminazioni (reversibili, tracciate, senza motivazione),
  trasferimenti di gruppo (si conserva il gruppo di provenienza), nuovi capi con nome,
  cognome, gruppo e provenienza obbligatori (passaggio dal clan / nuovo ingresso /
  rientro / non nota), codice socio e incarichi facoltativi.
- **Voto in app o su carta**: vota nell'app del Nazionale chi ha dati da BuonaStrada,
  cioè chi per codice socio risulta tra i censiti della Zona dell'anno da cui è importato
  il suo gruppo, e non è stato eliminato; tutti gli altri votano su carta. Nel tracciato
  il gruppo è quello del censimento di origine, anche dopo un trasferimento.
- **Passaggio a carta**: gestori e operatori possono segnare che un votante in app vota
  su carta (reversibile, con chi e quando). Conta tra i cartacei, esce dal tracciato
  rigenerato e compare fra i "da rimuovere dall'app nazionale": toglierlo dall'app e
  verificare che non vi abbia già votato spetta a chi gestisce l'app.

**Permessi.** Gestiscono l'elenco e scaricano i file ADMIN, SEGRETERIA e RdZ. Per ogni
assemblea nominano il **comitato elettorale** (correzione del 2026-11-11, prima «operatori
di voto»): qualsiasi avente diritto dell'elenco, scelto con l'autocompletamento, in
qualunque momento prima della conclusione. Di norma il componente riceve l'accesso: se non
ha già un account personale (cercato per codice socio, poi per email) gliene viene creato
uno senza password, con l'invito di attivazione di D-20; con l'accesso registra presenze,
deleghe e risultati ma non modifica l'elenco. Si può aggiungere anche senza accesso (o
senza email): compare solo nel verbale, che riporta l'elenco dell'intero comitato. Toglierlo
dal comitato non tocca l'account. Unico punto: `apps/assemblee/comitato.py`. Un capo che si
presenta senza essere in elenco lo inseriscono solo ADMIN, SEGRETERIA o RdZ.

**Duplicazione** (2026-11-11, `apps/assemblee/duplica.py`). Chi gestisce le assemblee può
creare una nuova assemblea come copia di un'altra, anche conclusa: tipo, anno, sistema e
modalità di voto proposti dall'originale e modificabili, nuova prima convocazione. Si
copiano l'elenco così com'è (eliminazioni, trasferimenti, email, qualifiche, incarichi
dichiarati), il comitato elettorale con gli stessi account e i titoli dei punti all'ordine
del giorno; non si copiano sedute, presenze, deleghe, votazioni, codici, seggi e verbali,
né i passaggi a carta. L'anagrafica non si legge: l'elenco copiato si riallinea ai censiti
solo con «aggiorna il gruppo».

**Posizioni al voto e candidature in anticipo** (2026-11-11,
`apps/assemblee/candidature.py`, piano R1–R2, D3, D4, D6): per l'assemblea si preparano le
posizioni al voto (incarico, posti maschili, femminili e indifferenti, punto dell'ordine
del giorno) e le candidature man mano che arrivano (un avente diritto, con il sesso
dell'elenco, oppure un nome scritto a mano con il suo sesso, e la data di arrivo). I
controlli sul sesso sono avvisi: candidato di sesso diverso da posti solo maschili o solo
femminili, sesso non noto, quota che le candidature non coprono. Il giorno dell'assemblea
«Nuova votazione» apre l'elezione dalla posizione, copiandone incarico, posti, quote e
candidati; un'elezione con posti maschili o femminili non si apre finché ogni candidato non
ha il sesso (unico controllo bloccante).

**Elezioni con posti divisi per sesso** (2026-11-11, decisione di chi gestisce la Zona,
piano D1, D2, D4-bis, D4-ter, D5; vale accanto alle soglie del regolamento, che non
cambiano):
- *eletti* (`votazioni.esito()`): prima i posti maschili ai maschi più votati sopra soglia
  e i femminili alle femmine, ciascuno con la propria graduatoria e la regola della parità
  sull'ultimo posto; poi i posti indifferenti ai più votati sopra soglia fra i rimanenti;
- *ballottaggio*: per un posto vacante, fra i due non eletti più votati dello stesso sesso
  del posto (di qualunque sesso per un posto indifferente); uno solo per elezione, come
  sempre;
- *voto in app* (`urna.valida_scelte()`): al massimo tante preferenze quanti i posti, e per
  ciascun sesso al massimo i posti di quel sesso più gli indifferenti; per un nome scritto
  l'elettore dichiara se è per un posto maschile o femminile;
- *scrutinio* (`scrutinio.conteggio()` e bacheca): un nome scritto attribuito a una persona
  di sesso diverso da quello dichiarato non conta, il resto della scheda sì; con le quote la
  commissione attribuisce un nome solo a un avente di cui è noto il sesso;
- *carta*: le stesse regole le applicano gli scrutatori, che inseriscono i voti già
  validati; una scheda di carta con più preferenze di un sesso di quante ne ammettono i
  posti di quel sesso più gli indifferenti è nulla per intero; la pagina della votazione
  ricorda le regole.

**Ufficio di presidenza e comitato mozioni in preparazione** (2026-11-11,
`apps/assemblee/presidenza.py`, piano D7–D12): si indicano per l'assemblea, fra gli aventi
diritto dell'elenco, presidenti (al massimo due, di sesso diverso: bloccante se entrambi
noti, avviso se uno non è noto), segretario, comitato mozioni (sempre tre, raccolti fino a
tre) e i due scrutatori, scelti fra i componenti del comitato elettorale. Precompilano il
verbale di ogni seduta (modificabile, con «Riprendi dalla preparazione»); con due
presidenti il verbale scrive «nelle persone di X e Y» e prevede due firme; i membri
mancanti del comitato mozioni compaiono come «[…]». Presidenti e segretario possono avere
l'accesso a Catello (account e invito come il comitato elettorale): vedono risultati,
presenze e quorum, compilano e scaricano il verbale, scrivono la discussione dei punti
dell'ordine del giorno ma non ne cambiano i punti; non fanno
operazioni di voto né la variazione del rappresentante legale.

**Dati dei capi, elenco vuoto, assemblee di prova** (2026-11-11, piano completo in
`docs/plan_preparazione_assemblea.md`, D6–D29):
- l'elenco ha anche il **sesso** (`AventeDiritto.sesso`), preso da `Capo.sesso` solo se
  `M`/`F`; sesso ed email si correggono nel modulo senza scrivere l'anagrafica, e le
  correzioni restano marcate (`sesso_corretto`, `email_corretta`; negli elenchi già
  esistenti un'email diversa da quella dell'anagrafica vale come corretta);
- **«Riallinea con l'anagrafica»** (pulsante, anteprima e conferma, mai ad assemblea
  conclusa): nome, cognome, sesso, email e gruppo del censimento dei capi con codice
  socio, senza sovrascrivere le correzioni né i trasferimenti fatti a mano; «Ripristina»
  riallinea anche i dati del capo che torna nell'elenco;
- un'assemblea può nascere con l'**elenco vuoto**; «Aggiungi dall'anagrafica» aggiunge
  un censito, un gruppo intero o tutti, con le stesse regole dell'import (anno scelto
  gruppo per gruppo; chi è uscito si ripristina, non si reimporta);
- **assemblea di prova** (`di_prova`, scelto solo alla creazione): indicata nel nome,
  nelle pagine, nei PDF («DI PROVA») e nelle pagine del voto; è l'unica che si può
  eliminare del tutto; quorum e soglie restano quelli del regolamento. Con «Email solo su
  Mailpit» codici di voto e inviti non arrivano ai destinatari: restano su Mailpit e i
  gestori li leggono dalla pagina dell'assemblea, con il codice degli inviti oscurato.

**Sedute e quorum costitutivo (art. 4).** Ogni convocazione (1ª, 2ª, 3ª) è una seduta
separata, con data, luogo e presenze proprie; l'elenco degli aventi diritto è unico per
l'assemblea. Quorum costitutivo: metà degli aventi diritto + 1 in 1ª e 2ª convocazione,
nessuno in 3ª. Le presenze si registrano solo all'ingresso; la **verifica del quorum**
(art. 4 c.5-6) è un nuovo appello, con ora e richiedente, i cui presenti valgono da quel
momento (anche per la maggioranza delle votazioni); le votazioni precedenti restano valide.
Se la verifica non conferma il quorum costitutivo l'Assemblea è dichiarata chiusa: la
seduta si chiude alla chiusura della verifica (`sedute.py::chiudi_verifica()`). Il verbale riporta ogni verifica
chiusa, con richiedente, orari, presenti ed esito; la frase di costituzione resta sui numeri
alla dichiarazione di seduta costituita.

**Deleghe (art. 5), alla lettera.** Può delegare solo un AE. L'AE di gruppo delega un
componente della propria Co.Ca. o un altro AE; l'AE di Zona delega un Responsabile di Zona
o un membro del Comitato. Nessuno raccoglie più di una delega. Il voto dell'AE segue la sua
modalità (app o carta).

**Soglie di voto (alla lettera).**

| Votazione | Base | Soglia |
| --- | --- | --- |
| Deliberazioni: mozioni, raccomandazioni, bilanci, regolamento (art. 14) | presenti aventi diritto | favorevoli ≥ metà dei presenti + 1 |
| Elezioni: RdZ, Comitato, Consigliere generale (art. 18 c.1-2) | presenti aventi diritto | voti al candidato ≥ metà dei presenti + 1 |
| Ballottaggio fra i primi due (art. 18 c.3-5) | presenti all'Assemblea | maggioranza assoluta; con l'app del Nazionale **solo voto cartaceo** (l'app non lo supporta; con il voto di Catello anche in app, D-71); nessun ballottaggio con candidatura unica |
| Mozione d'ordine, nuovi punti all'OdG (art. 13) | votanti (favorevoli + contrari + astenuti) | metà dei votanti + 1 |
| Revoca di un mandato (art. 19 c.3) | aventi diritto | metà degli aventi diritto + 1, indipendentemente dai presenti |

"Metà + 1" si calcola come `n // 2 + 1`, in un'unica funzione
(`apps/assemblee/votazioni.py`). I risultati si inseriscono a mano; i presenti di
riferimento sono fotografati all'apertura della votazione e, finché i risultati non sono
registrati, crescono con chi arriva (presenza o delega AE): chi arriva a votazione aperta
vota. Togliere una presenza o revocare una delega a votazione aperta non si può: cambierebbe
la base già usata (decisione del 2026-11-11). Deliberazioni, mozioni
d'ordine e nuovi punti all'OdG si votano per alzata di mano: un solo conteggio di
favorevoli, contrari e astenuti, oppure l'esito **palese** (si chiedono prima i contrari, poi
gli astenuti: se non ce ne sono è approvata senza contare; nei totali i favorevoli sono i
presenti della votazione e il verbale dice «approvata a voto palese»). Elezioni e revoca sono a scrutinio segreto, con app e
carta separate (nelle elezioni anche schede bianche e nulle; nella revoca, su carta,
anche le schede nulle, mentre le bianche contano come astenuti — decisione del 2026-11-11). Un'elezione è una votazione
per incarico con N posti: eletti i candidati sopra soglia in ordine di voti; parità
sull'ultimo posto o posti scoperti → ballottaggio fra i due più votati non eletti, un solo
turno; senza maggioranza nemmeno al ballottaggio, il posto resta vacante.

**Tempo reale senza infrastruttura nuova.** Cruscotti di presenze, quorum e votanti
app/carta si aggiornano interrogando il server ogni 3 secondi: D-17 resta valida (niente
Redis, broker, Channels). L'elenco dei presenti in app per chi li abilita sull'app del
Nazionale ha invece un pulsante "Aggiorna".

**Verbali** in PDF (WeasyPrint), generati interamente da Catello sulla struttura dei
modelli nazionali: verbale dell'assemblea per punti all'ordine del giorno, con il numero
dei presenti nella frase sul quorum e la frase di esito di ogni votazione calcolata;
verbale per la variazione del rappresentante legale, se viene eletto un RdZ, con i dati
del RL precompilati dall'anagrafica e modificabili; il RL si sceglie fra tutti gli aventi
diritto dell'elenco (chi è appena eletto RdZ non ne ha ancora la qualifica), con prima gli
eletti della seduta e poi gli RdZ in carica (decisione del 2026-11-11). L'ordine del giorno è libero, con i
punti tipici del modello nazionale proposti. Presidenza, segretario, scrutatori, comitato
mozioni e RdZ firmatari (la Responsabile e il Responsabile di Zona, un posto può essere
vacante; precompilati con gli RdZ in carica nell'elenco, uno per sesso, decisione del
2026-11-11) sono testo libero con suggerimenti da tutto l'elenco, comuni ai due verbali della seduta. I numeri della frase sul
quorum sono quelli fotografati alla dichiarazione di seduta costituita. Ordine del giorno
e verbali sono riservati ad ADMIN, SEGRETERIA e RdZ (non al comitato elettorale); dal
2026-11-11 presidenti e segretario indicati in preparazione, con l'accesso, compilano il
verbale dell'assemblea e scrivono la discussione dei punti dell'ordine del giorno, senza
cambiarne i punti (vedi sotto).

**Sottopunti dell'ordine del giorno** (decisione del 2026-11-15): un punto può avere
sottopunti a, b, … (`SottopuntoOdG`, regole in `odg.py`), solo testo: compaiono nell'OdG e
nel verbale, si copiano duplicando l'assemblea; discussione, votazioni, posizioni al voto e
programma dei lavori restano collegati al punto.

**Programma dei lavori** (decisione del 2026-11-15): il cronoprogramma della giornata,
**per seduta** (`RigaProgramma`, regole in `apps/assemblee/programma.py`). Ogni riga ha
ora di inizio, ora di fine facoltativa, attività libera e punti dell'ordine del giorno
facoltativi (più righe per lo stesso punto e più punti per riga, es. le votazioni di due
elezioni; pause e accoglienza senza punti). Lo
modificano solo i gestori, anche durante i lavori, fino alla chiusura della seduta; la
seduta successiva può copiare il programma della precedente. Presidenti e segretario lo
vedono e lo scaricano in PDF (carta intestata); nel giorno della seduta la pagina
evidenzia le righe in corso secondo l'orologio, con il polling di 3 secondi (D-17): una
riga senza fine dura fino all'inizio della successiva. Il comitato elettorale non lo vede,
come l'ordine del giorno.

**Email di nomina con i manuali** (decisione del 2026-11-15): a ogni nomina nel comitato
elettorale, come presidente, segretario o scrutatore parte un'email (template «Assemblea —
nomina», `apps/assemblee/nomina.py`) all'email dell'elenco, anche a chi ha già un account
o non ha l'accesso, con i link ai manuali su Read the Docs, versione `stable` (ultima
release): banco e seggi e gestione per comitato elettorale e scrutatori, gestione per
presidenti e segretario, a tutti quelli di voto da girare ai votanti. Il comitato mozioni
non la riceve. Un invio fallito non annulla la nomina. I manuali sono pubblicati nello
stesso sito della guida della piattaforma (`assemblea/`) e allegati in PDF solo alle release
che li cambiano.

**Statistiche di partecipazione** (decisioni di Andrea del 2026-11-23): solo i gestori,
dati aggregati per gruppo. Per un'assemblea **conclusa** (anche di prova): aventi diritto,
presenti, presenti per delega, percentuale, presenti per sesso, gruppo rappresentato sì/no.
Presente = **presente a fine lavori** (appello effettivo finale) della seduta in cui si sono
svolti i lavori (la costituita, altrimenti l'ultima convocazione), di persona o per delega
(art. 4 c.2) con colonna a parte per le deleghe; il gruppo è quello **attuale** nell'elenco
(dopo i trasferimenti); il Comitato di Zona è una riga a parte, nel totale di Zona ma non
fra i gruppi rappresentati. **Serie storica**: solo assemblee vere e concluse, tabella
gruppi × assemblee e grafico a linee della percentuale di Zona; il dato complessivo di un
gruppo è la somma dei presenti sulla somma degli aventi (non la media delle percentuali).
Entrambe hanno un report PDF sulla carta intestata con grafici; solo quello della singola
assemblea contiene l'elenco nominativo dei presenti per gruppo. Unico punto del calcolo:
`apps/assemblee/partecipazione.py`; grafici SVG generati lato server, nessuna libreria.

### D-71 — Voto elettronico di Catello per le elezioni

Decisione del 2026-11-10 (piano completo e storia delle scelte in `docs/plan_voto.md`),
obiettivo l'assemblea primaverile. Catello ha un proprio voto online per le **elezioni di
persone e i ballottaggi**; deliberazioni e mozioni restano per alzata di mano, la revoca
del mandato (art. 19) resta su carta. Il regolamento ammette «strumenti telematici»
(art. 9 c.1). Aggiorna D-70 dove indicato sotto.

**Sistema di voto per assemblea.** Alla creazione si sceglie fra *app del Nazionale*
(D-70 invariata: tracciato, risultati copiati a mano, carta per chi ha problemi) e *voto
di Catello* (`Assemblea.sistema_voto`). Si cambia fino all'apertura della prima votazione;
tornando al Nazionale i codici emessi si revocano. Con il voto di Catello si sceglie anche
la modalità, modificabile il giorno stesso: dispositivi personali e seggi, oppure solo
seggi (`modalita_voto`).
Nell'interfaccia il voto di Catello si chiama **«Voto in app»** (correzione del
2026-11-11): di default votano tutti in app, la carta è solo per chi ha problemi (passaggio
manuale a carta, `elenco.passa_a_carta()`).

**Deviazioni da D-70** (solo con il voto di Catello):
- *vota in app* non significa più «ha dati da BuonaStrada» ma «vota con il codice»: vota
  in app chiunque non sia passato a carta, anche senza codice socio
  (`elenco.calcola_vota_in_app()`, unico punto della regola);
- il ballottaggio si vota anche in app (`votazioni.canali()`); nel ballottaggio non si
  scrivono nomi, si sceglie fra i due candidati;
- i voti in app non si inseriscono a mano: arrivano dallo scrutinio dell'urna
  (`registra_risultati()` li prende da `apps/voto/scrutinio.conteggio()`);
- tracciato e pagina «abilitazione app» non servono e non compaiono.
- *assemblee di prova «solo Mailpit»* (2026-11-11): i codici di voto inviati per email
  restano su Mailpit e i gestori li leggono in chiaro dalla pagina dell'assemblea, per
  provare l'urna. È l'unica eccezione alla regola «il codice in chiaro esiste solo nel
  valore restituito da `codici.emetti()`», e vale solo per le assemblee di prova.

**Email degli aventi diritto.** `AventeDiritto.email` (vale anche con l'app del Nazionale,
che la riceve nel tracciato): precompilata da `capo.email` all'import, corretta a mano, al
banco o con l'Excel per gruppo verificato dai capigruppo (export, import con anteprima e
conferma, report anomalie). Non scrive mai l'anagrafica. L'import del capogruppo per il
proprio gruppo arriverà con l'autunnale successiva.

**Codice di voto** (`apps/voto/codici.py`). 10 caratteri da un alfabeto senza caratteri
ambigui (31 simboli, circa 50 bit), mostrati a gruppi (`K7QM-R4XP-2W`) per essere copiati
a mano. Uno attivo per avente e seduta; si salva **solo l'hash** (HMAC-SHA256, come l'OTP
di D-20). Parte per email alla registrazione della presenza, con il codice nel *fragment*
del link (`/voto/#c=…`, mai nei log del server); al banco si inserisce l'email mancante o si
fa «Rigenera e mostra» (codice e QR a schermo una volta sola, tagliando stampabile dal
browser se c'è una stampante; dal 2026-11-11 anche etichetta 50×80 mm per
un'etichettatrice termica, in PNG e PDF, generata nella stessa risposta e mai salvata). Il passaggio a carta revoca il codice ed è rifiutato a chi
ha già votato in app in una votazione non ancora scrutinata.

**Urna** (`apps/voto/urna.py::vota()`, unico punto). Il codice vale se è attivo e della
seduta, l'urna della votazione è aperta, l'avente è fra i presenti dell'appello effettivo
(`quorum.presenti()`), non è passato a carta e non ha già votato. Con una delega
registrata il delegato esprime anche la scheda del delegante (al massimo due). Scheda:
fino a N preferenze (N = posti) contando i nomi scritti, oppure bianca, oppure nulla. Due
passi: riepilogo e conferma; poi una ricevuta per scheda. Più urne della stessa seduta si
aprono **insieme**, in un colpo solo dall'elenco delle votazioni (`scrutinio.apri_urne()`):
con urne già aperte non se ne aprono altre, così la scheda di chi sta votando non cambia.
L'elettore le vota tutte nella stessa pagina, con un solo riepilogo e una sola conferma
(`urna.vota_insieme()`, che passa da `vota()` per ciascuna; tutte o nessuna, bianca e nulla
ammesse), e le urne si chiudono tutte insieme (`scrutinio.chiudi_urne()`) (decisione del
2026-11-11; prima: una sola urna aperta per seduta). Durante il voto si vede solo il numero
dei votanti.

**Seggi** (`apps/voto/postazioni.py`). Postazioni per seduta attivate con un link monouso
(segreto nel fragment); il dispositivo riceve un cookie firmato di cui si salva solo
l'hash. Al seggio la ricevuta resta 30 secondi e la pagina si azzera. Con «solo seggi»
l'urna rifiuta i dispositivi personali.

**Scrutinio** (`apps/voto/scrutinio.py`). Alla chiusura: verifica bloccante schede =
votanti, poi rimescolamento (schede riscritte in ordine casuale con id nuovi, in un'unica
transazione). I nomi scritti li interpreta la **commissione elettorale**, per testo: a un
avente diritto (che diventa candidato) o nulli; una scheda senza preferenze valide è
nulla; finché resta un nome da interpretare il conteggio non parte. Bacheca pubblica a
risultati registrati (ricevuta → scheda interpretata, **mai il testo scritto**: potrebbe
fare da segno di riconoscimento) con impronta SHA-256 fissata alla registrazione dei
risultati, mostrata in bacheca con l'elenco scaricabile come testo e le indicazioni per
ricalcolarla, non nel verbale (decisione del 2026-11-11); verifica personale della
ricevuta.

**Anonimato: cosa garantisce e cosa no.** Nessun legame nel modello fra `Scheda` e
`Votante` (niente FK, id casuali, nessun timestamp); il rimescolamento cancella nel dato a
regime la traccia fisica dell'ordine di inserimento. **Rischio residuo dichiarato**: chi
amministra il server *durante* la votazione (WAL, backup fatti in quel momento, codice
modificato) può in teoria correlare: l'anonimato verso l'amministratore è
**organizzativo**, come la fiducia in chi custodisce l'urna, non crittografico (non è un
sistema end-to-end verificabile). La bacheca garantisce che ciascuno ritrovi la propria
scheda e che chiunque possa ricontare; con la ricevuta si può dimostrare a terzi il proprio
voto (limite accettato). Chi legge l'email di un altro può votare al suo posto solo se
quella persona risulta presente; il titolare se ne accorge, ma il voto non si annulla.
Codici, ricevute e scelte non passano mai da log o auditlog.

**Limiti dei tentativi** per sessione e per postazione, **non per IP** (200 telefoni
escono dallo stesso NAT). Deviazione dal piano: nessun blocco per seduta, che
permetterebbe a chiunque in sala di bloccare l'urna a tutti; a 50 bit la forza bruta
online resta comunque irrealistica.

**Tempo reale** come D-70: polling ogni 3 secondi su uno stato condiviso in cache per
seduta (2 secondi).

**Prova di carico** (`manage.py prova_carico_voto` + `scripts/carico_voto.py`, solo
DEBUG). Eseguita il 2026-11-10 su un Mac di sviluppo (impostazioni dev, non la macchina
di produzione), 400 votanti simulati con 5 giri di polling ciascuno:
- 3 worker sync (default attuale): 40 votanti contemporanei senza errori ma p95 498 ms,
  al limite; un picco di 200 contemporanei dà connessioni rifiutate;
- 3 worker × 4 thread (`GUNICORN_THREADS=4`): 40 contemporanei p95 390 ms; 120
  contemporanei senza errori ma p95 1,2 s;
- in ogni prova schede = votanti.
Indicazione: in produzione `GUNICORN_THREADS=4`, e ripetere la prova su
`segreteriahirpinia` prima della primaverile. Il collo di bottiglia più probabile resta la
rete della sala: è il motivo dell'interruttore «solo seggi».

**Prerequisito bloccante: HTTPS.** Le configurazioni generate da `configure-prod.sh` non
includono TLS; codici e cookie del seggio non devono mai viaggiare in chiaro. Va verificato
sul server prima di qualunque prova reale.

---

### D-72 — Modulo Organi di Zona (fino alla 2.4.1 «Pattuglie e Consiglio di Zona»)

Decisione del 2026-12-24, sull'analisi funzionale approvata il 19/12/2026
(`docs/ignored/plan_pattuglie/analisi.md`, non versionata). Porta nella piattaforma l'organigramma degli incarichi
di Zona, le pattuglie, il Consiglio di Zona, le riunioni con presenze e verbali, il
calendario e le statistiche. **Supera** la riga «fuori scope» di D-01: il modulo è scritto
da zero, come le Assemblee (D-70), e nulla viene portato da `Dashboard_Zona`.

Modello dati, milestone e domande aperte sono in `docs/plan_pattuglie/piano.md`. Qui
stanno solo le regole già decise.

**Interruttore** (2026-12-26). Il modulo è spento in una nuova installazione e si accende da
Impostazioni (ADMIN, Segreteria e RdZ con ruolo diretto, mai in impersonificazione). Da
spento non esiste per nessuno: pagine e link iCal rispondono 404, non partono email, la
registrazione con codice socio è chiusa e i ruoli da nomina si chiudono con le loro deleghe
(D-26). I dati restano; alla riaccensione composizioni e ruoli si riallineano.

**Nome e lessico.** Nell'interfaccia, nelle email e nei documenti del modulo la piattaforma
si chiama «Segreteria Hirpinia», mai «Catello». Si scrive «incaricati» (mai «titolari» né
«coordinatori»), «Ruolo in Zona», e il livello Fo.Ca. sempre come «3 - CFM», con la scala
`1 - Nulla`, `2 - Tirocinio`, `3 - CFM`, `4 - CFA`, `5 - Brevetto Nomina a Capo`.

**Organigramma**, per anno associativo, gestito da Segreteria, RdZ e ADMIN.
- Un incarico ha area (Comitato, Branche, Settori, Deleghe, Supporto tecnico), livello
  Fo.Ca. minimo, diarchia o più persone, eventuale pattuglia, tema
  e Ruolo in Zona. I gruppi in tutoraggio sono della persona, non dell'incarico (D-77). La partecipazione al Comitato e quella al Consiglio sono due
  campi separati (no, con voto, senza voto).
- **Incarichi fissi** (2026-12-28). Ogni anno ci sono sempre, anche vacanti: Responsabili di
  Zona, Assistente Ecclesiastico di Zona, Membri eletti del Comitato, Consigliere Generale,
  Incaricati L/C, E/G e R/S. Nascono da soli per l'anno in corso e il successivo e non si
  eliminano; si cambiano per esempio nome e voto in Consiglio, non area, posti, ruolo, voto
  in Comitato e livello. Nell'area Comitato non si creano altri incarichi.
- **Nel Comitato stanno tutti gli eletti**, anche senza un incarico specifico: Membri eletti
  e Consigliere Generale accettano un numero libero di persone, senza regole sul sesso.
- **Deleghe**. Un'area a parte, per esempio per la formazione capi. Le può ricevere
  chiunque, non solo chi è in Comitato; non danno ruoli né posti in Comitato e possono
  guidare una pattuglia. Nell'organigramma compaiono anche accanto al nome di chi è in
  Comitato.
- **Consigliere Generale**. In Comitato senza diritto di voto, in Consiglio con voto. Può
  essercene più di uno. Livello 5 sempre, senza deroga. Ruolo `CGZ`: vede ciò che vede il
  Comitato e le richieste di contributo Fo.Ca., che non valuta. I suoi impegni nazionali
  restano fuori dalla piattaforma.
- Con la diarchia i posti sono uno maschile e uno femminile, e uno può restare vacante. Due
  incaricati dello stesso sesso sono un blocco; il sesso non noto è un avviso.
- Sotto il livello minimo si nomina solo con conferma e motivo, tracciati. Nell'area
  Comitato serve `5 - Brevetto Nomina a Capo`; l'unica eccezione è l'Assistente
  Ecclesiastico di Zona, per cui il livello non si controlla. Un livello non noto vale come
  sotto soglia. Senza il censimento dell'anno si usa l'ultimo disponibile.
- Senza diarchia l'incarico ha una sola persona, salvo quelli segnati «più persone».
- **La nomina assegna il Ruolo in Zona**, come ruolo `DERIVATO` che scade con l'incarico e
  alla cessazione si chiude da solo, con revoca a cascata delle deleghe (D-26). Integra
  D-30: `RDZ`, `AEZ`, `MCZ`, `CGZ`, `IABZ` e `ISZ` possono nascere anche da una nomina, oltre che
  da un'assegnazione esplicita. L'import continua a non toccarli. Il ruolo da nomina vale
  con **qualsiasi email** (eccezione al vincolo di dominio di D-04, che resta per i ruoli
  assegnati a mano e per il CG da incarico) e apre gli stessi accessi del ruolo assegnato a
  mano. `RDZ` si apre sull'account personale di chi è nominato, oltre a quello degli account
  funzionali di E9001 (integra D-33), con il CG derivato di D-35 e la stessa scadenza.
- **Una nomina si può preparare per una data futura**, anche nell'organigramma dell'anno
  successivo. Il ruolo nasce subito con quella data di inizio e fino ad allora non apre
  nulla, nemmeno per delega: `ruoli_effettivi()` conta solo i ruoli già iniziati. Sullo
  stesso posto i periodi non si sovrappongono; di chi è in carica si può fissare in
  anticipo l'ultimo giorno. Le nomine preparate le vede solo chi gestisce l'organigramma.
- Il ruolo si apre quando il capo ha un account collegato (`Capo.utente`): all'attivazione
  dell'invito, alla nomina o dalla scheda dell'incarico. L'email identifica un capo solo se
  nessun altro capo attivo la usa.

**Pattuglie.**
- *Di branca*: tutti i capi con un incarico attivo in un'unità di quella branca, in
  qualsiasi gruppo; chi serve in due branche è in entrambe. Gli IABZ della branca ne fanno
  sempre parte. Questa regola non passa più da `CensimentoCapo.branca`, che resta la branca
  principale (§ 6.2).
- *Di incarico*: i componenti li scelgono Segreteria e RdZ fra i capi censiti in Zona.
- La composizione ha uno storico: ingresso, uscita e origine. Si chiude, non si cancella.
  Le presenze puntano a capo e riunione, mai alla riga di composizione.
- A inizio anno restano i capi dell'anno prima, gruppo per gruppo, finché quel gruppo non
  importa la nuova autorizzazione. Gli spostamenti registrati a mano sono un ponte: l'import
  li sostituisce, con un avviso nell'anteprima (come D-32).
- Gestiscono una pattuglia i suoi incaricati e i segretari che nominano fra i componenti;
  Segreteria e RdZ sempre.

**Consiglio di Zona.** La composizione si ricava, non si inserisce: Comitato
dall'organigramma, capigruppo e AE di gruppo dagli incarichi attivi, invitati senza voto
(IABZ e settori) dall'organigramma. Lo gestiscono gli RdZ, i segretari che nominano e la
Segreteria. Le presenze degli invitati contano come le altre.

**Comitato di Zona.** È un organo come il Consiglio, con componenti ricavati
dall'organigramma. Le sue riunioni sono attive dalla prima versione (decisione del
2026-12-24, prima rimandate); le vede solo chi ne fa parte, con Segreteria e RdZ.

**Comitato di Zona Allargato** (2026-12-28). Un organo a parte, unico, con riunioni,
presenze e verbali propri. Ne fanno parte i componenti del Comitato, con il voto che hanno
lì, e come invitati senza diritto di voto gli incaricati di Branche e Settori. Per deleghe e
supporto tecnico si sceglie quando si crea l'incarico. Lo vede solo chi ne fa parte, con
Segreteria e RdZ; chi è solo invitato non vede per questo il Comitato. Verbale e convocazione
sono quelli del Comitato, riferimenti a Statuto e Regolamento compresi, con in più la frase
sugli incaricati alle Branche e ai Settori invitati senza diritto di voto.

**Contributo Fo.Ca.** (2026-12-28). Membri eletti e Consigliere Generale aprono campagne,
dettaglio e riepilogo dei gruppi in sola lettura. I membri eletti (`MCZ`) conservano la
valutazione che avevano già; il Consigliere Generale (`CGZ`) non valuta. Inserimento, import,
allegati e dichiarazioni restano a `RUOLI_GESTIONE_PARTECIPAZIONI`.

**Riunioni, eventi, verbali.**
- Una riunione è convocata, poi svolta, oppure annullata (fuori dalle statistiche). Le
  presenze sono solo presente o assente, sui componenti alla data.
- *Regola IABZ*: se due riunioni si sovrappongono nello stesso giorno, la presenza di un
  IABZ alla pattuglia di cui è incaricato vale anche per l'altra pattuglia di cui è
  componente. È derivata e mostrata con una nota, mai inserita a mano.
- Un evento sta solo in calendario: niente presenze né verbale.
- Il verbale ha un campo per punto dell'ordine del giorno, un testo libero e gli allegati.
  In bozza lo vedono solo i gestori; lo pubblica chi lo scrive, anche per il Consiglio.
  Nessun limite di conservazione (A-4). Si scarica in Word, sui modelli della Zona che
  la Segreteria può sostituire dall'interfaccia, e in PDF sulla carta intestata comune.

**Visibilità.** Valgono i permessi del ruolo in uso, più quelli degli incarichi senza ruolo e
delle segreterie (D-73, che supera la somma decisa all'inizio); la tabella completa è
nell'analisi. Un componente vede solo le proprie presenze, ma il **verbale
di pattuglia riporta i nomi di presenti e assenti** e lo leggono tutti, componenti e
capigruppo, in un'unica versione (decisione del 2026-12-24). Il capogruppo vede quelle dei
«propri capi»: censiti nel gruppo nell'anno, oppure con un incarico attivo nel gruppo.

**Email e accesso.** Convocazione, promemoria e verbale pubblicato sono facoltativi, scelti
riunione per riunione. Li riceve anche chi non ha un account, con l'invito a registrarsi
con lo stesso indirizzo e il codice socio: solo per i capi importati, con il codice monouso
di D-20 e senza che nessuna risposta riveli se un indirizzo o un codice esiste.

**Calendario Unico di Zona.** Vista unica con filtro e avviso di sovrapposizione non
bloccante, link iCal personali con token revocabile, sincronizzazione in una sola direzione
verso Google Calendar, come extra opzionale. Resta valido D-17: niente Celery.

I link iCal sono tre, separati (2026-12-28): Zona, Comitato e Comitato Allargato. Ognuno si
crea e si revoca da solo e nessun appuntamento sta in due calendari. Chi esce dal Comitato
ma accede ancora al modulo riceve un calendario vuoto, così il telefono toglie gli
appuntamenti; il 404 resta per i link revocati e per chi non accede più.

Su Google vanno solo titolo, orario e luogo, mai le riunioni di Comitato e Comitato Allargato.

**Mailing list.** Un gruppo Google per ogni pattuglia e organo, tenuto aggiornato da qui: D-74.

**Statistiche.** Una percentuale è sempre il totale delle presenze diviso il totale delle
convocazioni, mai la media delle percentuali. Contano solo le riunioni svolte. Il capogruppo
vede i propri capi e la media di Zona, mai i nomi degli altri gruppi.

### D-73 — «Cambia ruolo»: un ruolo alla volta

Decisione di Andrea (2026-12-28), che supera l'unione dei permessi di D-28. Un capogruppo
che è anche Consigliere Generale, con la somma dei ruoli, poteva inserire richieste Fo.Ca.
per tutta la Zona: né il capogruppo né il Consigliere Generale possono farlo. Quindi **chi
ha più ruoli opera con uno solo alla volta**, in tutta la piattaforma.

**La scelta.**
- All'accesso si parte dal ruolo **più ampio**: `ADMIN`, `SEGRETERIA`, `RDZ`, `AEZ`, `MCZ`,
  `CGZ`, `IABZ`, `ISZ`, `CG`. A parità di tipo il ruolo diretto precede la delega.
- Dal menu del profilo, «Cambia ruolo» elenca i propri ruoli, deleghe comprese. Lo stesso
  ruolo diretto e per delega sono due scelte, perché danno permessi diversi. Il ruolo in uso
  è sempre visibile sotto il nome. Chi ha un solo ruolo non nota nulla.
- Il `CG` di `E9001` derivato dall'RdZ (D-35) resta unito all'RdZ e non è una scelta.
- Un superutente ha scelte solo se ha un `Ruolo` `ADMIN` diretto; altrimenti resta
  amministratore come prima.

**Che cosa ne dipende.** Tutto ciò che passa da `ruoli_effettivi()`: menu, gruppi, azioni,
riunioni e verbali. **Non ne dipendono**: secondo fattore obbligatorio, durata della
sessione, email e convocazioni ricevute, link iCal già creati, ruoli che si possono
delegare, comandi di gestione. Restano sempre validi anche gli accessi che non nascono da un
ruolo: proprie note spese, segretari di pattuglia, comitato elettorale, presidenza e
segretario di un'assemblea, incarichi di Zona senza ruolo.

**Come funziona.**
- `accounts/ruolo_in_uso.py` contiene ordine, elenco e scelta; `RuoloInUsoMiddleware` indica
  il ruolo sull'oggetto utente (`Utente.ruolo_in_uso`, non un campo). In sessione sta solo un
  identificativo, verificato a ogni richiesta contro i ruoli attuali.
- `tutti_i_ruoli()` restituisce ciò che l'utente possiede, `ruoli_effettivi()` ciò con cui sta
  operando. Fuori da una pagina (comandi, thread, iCal) non c'è un ruolo in uso e valgono
  tutti.
- Se il ruolo scelto non c'è più si torna al più ampio con un messaggio; se sparisce durante
  la richiesta non resta **nessun** permesso, mai la somma degli altri.
- Sulle pagine senza login (urna, link iCal) chi è autenticato non ha alcun ruolo in uso.
- La scorciatoia `is_superuser` sta solo in `permessi.vale_da_superutente()`: vale senza un
  ruolo in uso o operando da `ADMIN` diretto. Così impersonare richiede di operare da `ADMIN`.
- **Django admin non cambia**: dipende da `is_staff` e dai permessi di Django, non dal ruolo
  in uso. Un superutente che opera da capogruppo può ancora aprirlo.
- In impersonificazione (D-27) si parte dal ruolo più ampio dell'impersonato e si può
  cambiare fra i suoi; alla fine l'amministratore torna al proprio più ampio.

**Pattuglie e Consiglio (D-72).** Molti accessi nascono da una nomina. Una nomina conta se il
suo incarico non dà un ruolo, se quel ruolo è quello in uso, o se l'utente non lo possiede (non
potrebbe mai sceglierlo). La regola è solo in `pattuglie/permessi.py::_nomine_che_contano()`.
Da capogruppo quindi non si vedono riunioni, verbali e presenze di Comitato e Comitato
Allargato, nemmeno da loro segretario. Il **Consiglio** resta invece visibile a chi ne fa parte
come capogruppo, qualunque ruolo stia usando (confermato da Andrea il 2026-12-28). Le proprie presenze nelle pattuglie lasciate restano
visibili.

**Avvisi.** Le pagine 403 e 404 propongono gli altri ruoli, senza dire quale servirebbe né se
la pagina esiste. A campagna aperta, chi non può inserire partecipazioni ma potrebbe con un
altro suo ruolo trova il pulsante per passarci.

**Registro.** Ogni voce di audit scritta da una pagina riporta in `con_ruolo` l'etichetta del
ruolo in uso, accanto a `eseguito_da_reale` quando si impersona.

### D-74 — Mailing list su Google Workspace

Decisione di Andrea (2026-12-28). La piattaforma crea e tiene aggiornati i gruppi Google di
pattuglie, Consiglio, Comitato, Comitato Allargato e capigruppo. **Chi ne fa parte lo decide
la piattaforma; Google non la modifica mai.**

**Regole.**
- Una lista per organo, più i capigruppo. Tutte spente all'inizio, si accendono una per una.
- Iscritti: `composizione.componenti_al()` alla data di oggi, qualunque sia il ruolo in uso
  (D-73). Dalla lista del Consiglio sono esclusi gli Assistenti Ecclesiastici di gruppo, che
  si aggiungono uno per uno; chi è in Consiglio anche per altro c'è.
- Scrivono gli iscritti. I messaggi degli esterni li approvano gli incaricati per una
  pattuglia, gli RdZ per le altre liste. Google fa approvare solo chi è membro: gli RdZ
  quindi entrano in tutte le liste che non sono di pattuglia.
- Proprietaria è una casella della Segreteria sullo stesso dominio, che non riceve copia.
- Nessuno esce da solo: chi esce viene rimesso, chi è aggiunto a mano viene tolto.
- L'indirizzo è quello delle convocazioni (anagrafica, poi account). Stesso indirizzo = un
  solo membro, con il ruolo più alto. Chi non ne ha è elencato a parte. Le email dei capi si
  leggono e non si scrivono mai.
- Gestiscono Segreteria, RdZ e amministratori; gli incaricati vedono indirizzo e iscritti
  della propria pattuglia, i componenti solo l'indirizzo. In impersonificazione non si
  accende, spegne, conferma né si cambia il proprietario.

**Accensione.** Prima si vede l'elenco, letto da Google senza scrivere; la conferma è firmata e
vale solo per quell'elenco. Poi, nell'ordine: gruppo, impostazioni, membri, perché un gruppo
appena nato è aperto a chiunque. Un gruppo già esistente non si adotta: si sceglie un altro
indirizzo. Un segno casuale nella descrizione, salvato prima di creare, riconosce come proprio
un gruppo nato mentre la connessione cadeva. Spegnere ferma gli aggiornamenti e lascia il
gruppo com'è; la piattaforma non elimina mai un gruppo.

**Aggiornamento.** Dopo ogni transazione che può cambiare gli iscritti, in un thread; il comando
orario riprende ciò che manca e una volta per notte, dopo le 3, confronta tutto con Google.
Senza differenze non chiama Google. Le uscite sono sempre per ultime e mai per un id appena
aggiunto o riconosciuto: Google considera uguali grafie diverse dello stesso Gmail. Un solo
aggiornamento alla volta (`TurnoAggiornamento`, prenotazione di 30 minuti). Resta valido
D-17.

**Protezioni.** Se uscirebbero tutti, o almeno due e più della metà degli iscritti messi dalla
piattaforma, o se altrettanti mancano da Google, la lista si ferma, manda una sola email alla
Segreteria e aspetta una conferma. Un gruppo sparito non si ricrea da solo.

**Riservatezza.** Indirizzi, token, chiave e risposte di Google mai in log, esiti, errori e
auditlog. `IscrittoLista` è l'unica tabella con gli indirizzi ed è fuori da auditlog.

**Dove.** `pattuglie/google_gruppi.py` (solo HTTP), `pattuglie/mailing_list.py` (regole),
`pattuglie/google_credenziali.py` (chiavi). Configurazione e prima prova in
`docs/mailing-list/google-workspace.md`.

**Esclusione su richiesta** (2026-12-29). Una persona può chiedere di uscire da una lista:
`EsclusoDaLista`, per lista, solo gestori, mai in impersonificazione, reversibile e tracciata. Senza,
rientrerebbe alla notte successiva perché il suo servizio continua.

**Indirizzi esterni al dominio.** Aggiungendoli, Google non restituisce l'identificativo del
membro (verificato in produzione il 2026-12-29): si rilegge dall'elenco nello stesso giro. Finché
qualcuno resta non riconosciuto non esce nessuno.

**Caselle della Zona** (decisione di Andrea, 2026-12-29). Gli indirizzi istituzionali scrivono a
tutte le liste senza approvazione: sono iscritti a ciascuna, da due elenchi in Impostazioni. Il
primo riceve anche i messaggi (gli RdZ, che accettano una seconda copia), il secondo scrive
soltanto (consegna `NONE`, per la casella condivisa). Non contano nelle protezioni, che guardano
solo le persone. L'elenco dei membri di Google non dice chi riceve: lo tiene
`IscrittoLista.solo_invio` e ogni notte si rilegge.

### D-75 — Capi in attesa, «Senza incarichi» e archivio

Decisione di Andrea (2026-12-29). Per i soci nuovi l'autorizzazione arriva prima della
ricerca soci. Corregge D-22 e D-34, che lasciavano creare i capi solo alla ricerca soci.

**Autorizzazione.**
- Chi è nel PDF e non in anagrafica viene **creato**, senza email né telefono: `Capo` più un
  `CensimentoCapo` con `provvisorio = True` nel gruppo dell'autorizzazione.
- Chi c'era già riceve il censimento provvisorio dell'anno nel **suo** ultimo gruppo: un'altra
  autorizzazione da sola è servizio, non trasferimento. Se però quella del suo gruppo non lo
  elenca più, si sposta (D-34). Di un censimento confermato cambia solo il gruppo, mai il resto.
- Il PDF scrive «COGNOME NOME» in un'unica stringa. Con due parole si divide, con di più no: il
  testo intero resta in `cognome` finché la ricerca soci non dà i due campi.
- Chi non è nel PDF **non** viene disattivato: va in «Senza incarichi».
- Il ruolo `CG` di chi non è più indicato si chiude anche quando il PDF è di un anno nuovo.

**Ricerca soci.**
- Completa la scheda esistente e conferma il censimento. Se il gruppo è diverso da quello
  provvisorio non è un trasferimento: conta solo il confronto fra due ricerche soci.
- Resta l'unica che disattiva. Non disattiva chi è nell'autorizzazione dello stesso anno e nel
  file ancora manca, né chi risulta già presente in un anno successivo.
- Chi esce perde account (sospeso), ruoli, deleghe date e ricevute, nomine e posti nelle
  pattuglie di incarico. L'anteprima li elenca. Unica eccezione l'account di chi sta importando.
- Rientra chi ricompare in un'autorizzazione o ricerca soci dello stesso anno o successivo. Si
  riapre l'account, se era stato sospeso dall'uscita; ruoli e nomine si ridanno a mano, tranne
  il `CG`, che segue l'incarico.

**Dove si vede.**
- Un censimento provvisorio non vale per contributi Fo.Ca., assemblee e note spese: si usa
  `CensimentoCapo.objects.confermati()`.
- «Senza incarichi»: capogruppo per il suo gruppo, `RDZ`, `SEGRETERIA` e `ADMIN` per la Zona,
  Comitato escluso. La voce di menu compare solo se c'è qualcuno.
- «Archivio capi»: `RDZ`, `SEGRETERIA`, `ADMIN`. È l'unica pagina con i disattivati, che escono
  da elenchi, ricerche ed esportazione (tolto il filtro «Stato»). Nei dati passati il nome resta
  e un contributo già inserito segue il suo corso.

### D-76 — Elenco dei tirocinanti Fo.Ca.

Decisione di Andrea (2026-12-29). Una pagina «Tirocinanti» con quattro sezioni, ricavate a ogni
apertura. A è l'anno associativo in corso; si parte dall'ultimo censimento di ogni capo attivo.
«Noto» è chi ha almeno un censimento confermato dalla ricerca soci (D-75).

| Sezione | Chi |
| --- | --- |
| Tirocinanti | Noti a livello 1 con ingresso in Co.Ca. >= A; livello 1 con decisione «ancora in tirocinio» presa in A; mai confermati con livello 1 confermato a mano, oppure con livello 1 e ingresso >= A nell'autorizzazione |
| Potenziali tirocinanti | Noti a livello 1 con ingresso < A o non indicato, senza decisione valida |
| Da verificare | Mai confermati, non corretti a mano, senza livello oppure a livello 1 con ingresso < A o non indicato |
| Completati | Chi ha una decisione «completato», qualunque sia il livello |

**Regole.**
- Una persona sta in una sola sezione. «Completato» prevale su tutto e non scade; «ancora in
  tirocinio» vale solo per l'anno in cui è stata presa, senza processi periodici.
- Il livello è quello dell'ultimo censimento; se a un capo noto manca, quello dell'ultimo
  confermato; se manca anche lì non compare. L'ingresso conta solo se è un anno di quattro cifre.
- L'ingresso è quello della ricerca soci; se manca, quello scritto nell'autorizzazione («Anno di
  ingresso in COCA»), salvato sul censimento provvisorio (decisione di Andrea, 2026-12-30: chi è
  nuovo e a livello 1 non va più confermato a mano). Il comando `recupera_ingressi_coca` lo legge
  dai PDF importati prima di questa regola. Il ripiego vale anche per un capo noto a cui la ricerca
  soci non dà l'anno *(dedotto)*.
- Un capo noto con il censimento dell'anno ancora provvisorio **non** è da verificare: è il caso
  normale di ogni autunno. Chi ha livello 2 o più esce da solo, tranne che dai completati.
- Segnare completato non cambia il livello Fo.Ca. Le decisioni si annullano, non si cancellano;
  al massimo una vale per persona, per vincolo del database.

**Livello indicato a mano.** Si conferma o corregge per chi è da verificare, si corregge anche per
chi è fra i tirocinanti grazie all'autorizzazione, e resta
correggibile finché non arriva la ricerca soci. Una nuova autorizzazione dello stesso anno non lo
sovrascrive; quella di un anno nuovo riparte dal PDF; la ricerca soci vince sempre. **Nel Comitato
vale come non noto** e blocca la nomina: altrimenti un capogruppo potrebbe aprirne l'accesso.
Negli altri incarichi vale, con un avviso. Ogni correzione lascia una voce mirata in auditlog,
perché registrare tutto `CensimentoCapo` riempirebbe il registro a ogni import.

**Chi può.**

| | Vede ed esporta | Decide il tirocinio | Conferma o corregge il livello |
| --- | --- | --- | --- |
| `ADMIN`, `SEGRETERIA`, `RDZ`, anche per delega | Tutta la Zona | Sì | Sì |
| Incaricati Fo.Ca. | Tutta la Zona | Sì | Sì |
| `CG` | I censiti nel suo gruppo | No | Solo nel suo gruppo |
| Altri | Niente | No | No |

Gli incaricati Fo.Ca. sono chi ha una nomina in corso a un incarico con «Gestisce la Formazione
Capi» (`IncaricoZona.gestisce_foca`), possibile solo nelle aree Deleghe, Settori e Supporto
tecnico. L'accesso nasce dalla nomina e non da un ruolo: segue D-73 e vale solo a modulo Pattuglie
acceso.

**Esportazioni.** PDF ed Excel: «Solo confermati» (predefinita, i soli Tirocinanti) o «Tutti»
(anche potenziali e da verificare). Mai i completati, mai recapiti, una riga per persona. Ognuna
si traccia in `EsportazioneAnagrafica` (D-23).

**Dove.** Tutto in `anagrafica/tirocinio.py`.

### D-77 — Durata degli incarichi, tutoraggi e revisione annuale

Decisioni di Andrea (2026-12-29).

**Durata.** La piattaforma propone la fine e avvisa; chi nomina può scegliere altre date.
- Un mandato dura al massimo 4 anni e in continuità si arriva a 6: la fine proposta è quanto manca
  a 6 anni, con un massimo di 4 (0 anni fatti → 4, 1 → 4, 4 → 2, 5 → 1).
- C'è continuità se il periodo precedente è finito da meno di 6 mesi. Una pausa più lunga azzera
  il conteggio *(dedotto dalla regola, detto ad Andrea)*.
- Per RdZ e membri eletti gli anni si sommano fra loro. Oltre 6 anni un avviso mostra il conteggio
  e la nomina si può confermare. Gli altri incarichi, Consigliere Generale compreso, contano solo
  se stessi *(per il Consigliere è dedotto)*, senza avvisi.
- Assistente Ecclesiastico di Zona: sempre 3 anni, rinnovabili senza limiti, nessun conteggio.
- La stessa nomina riportata nell'anno dopo e i periodi sovrapposti contano una volta sola.
- I mandati di Comitato e RdZ finiti prima della piattaforma si inseriscono a mano
  (`MandatoPassato`): contano e basta, non creano nomine, ruoli o accessi.

**Mandati su più anni.** Con mandati di 4 anni la stessa nomina vale in più organigrammi. Il posto si
controlla sullo stesso incarico di ogni anno (`IncaricoZona.in_ogni_anno()`), e una nomina fatta
quando l'anno dopo è già preparato vi si riporta subito. Un organigramma ancora vuoto non si inizia
da capo se ci sono mandati che continuano: prima si copia.

**Tutoraggi.** Un gruppo lo segue una persona in Comitato (RdZ, Assistente, eletti, Consigliere
Generale), non un incarico: `Tutoraggio` sostituisce il vecchio elenco di gruppi sull'incarico,
mai usato in produzione. È solo informativo. Un gruppo ha un solo
tutor alla volta: chi viene sostituito smette il giorno prima e resta nello storico. Il tutoraggio
finisce con l'anno associativo (30 settembre), o prima con il mandato in Comitato. Si assegnano in
una tabella per anno, in corso o prossimo, con un solo salvataggio; per l'anno nuovo è proposto il
tutor dell'anno prima, che vale solo se si salva.

**Fine del mandato.** Gli incaricati Fo.Ca. sono membri di Comitato per tradizione di Zona, non per
regola: una delega può finire dopo il mandato, con un avviso. Si propongono due date, la fine del
mandato e la durata della delega. Chiudendo o anticipando un mandato, chi lo chiude sceglie quali
deleghe chiudere, tutte già spuntate; i tutoraggi si chiudono comunque. Un altro mandato in corso o
consecutivo li tiene aperti. Se chi ha una delega entra poi in Comitato con un mandato più corto,
la delega non cambia: un avviso lo segnala.

**Prolungare.** La scadenza di una nomina in corso o futura si può spostare più avanti, in tutti gli
organigrammi, senza chiedere di nuovo il livello Fo.Ca. Se il capo non è più attivo non si prolunga
*(dedotto, detto ad Andrea)*.

**Nuova delega.** Le deleghe si creano con un modulo loro; un incarico non diventa una delega, né il
contrario. Con la scelta preferenziale nel Comitato chi nomina vede prima i membri del Comitato, ma
può scegliere chiunque.

**Revisione annuale.** La pagina «Deleghe e tutoraggi» mostra tutto il Comitato, le deleghe di chi
non ne fa parte e i gruppi senza tutor. Una delega passa da una persona all'altra a una data
scelta, in un'unica operazione. Non c'è un passo «conferma»: ciò che non si cambia resta com'è.

---

### D-78 — Incarichi esterni a zona o regione

Decisione di Andrea (2026-12-30). Un capo censito in Zona può prestare servizio in un gruppo di
un'altra zona o regione: nessuna autorizzazione della Zona lo elenca, e restava in «Senza
incarichi».

- Si registra gruppo, zona o regione, funzione e branca (obbligatoria per capo e aiuto capo unità).
  Il gruppo è testo libero: non esiste in piattaforma, quindi non può essere un `IncaricoUnita`.
- Lo registrano, confermano e chiudono `ADMIN`, `SEGRETERIA` e `RDZ` per tutta la Zona, `CG` per i
  censiti nel suo gruppo. Conta il censimento, non il servizio.
- Toglie la persona da «Senza incarichi» e da «a disposizione»; si vede in anagrafica, nelle
  esportazioni e fra i tirocinanti. **Non** mette in pattuglie o mailing list di branca, non dà
  ruoli (nemmeno da capogruppo) e non cambia la branca del capo.
- Vale per l'anno associativo. L'anno dopo la persona torna in «Senza incarichi» con un pulsante
  che riporta gli incarichi dell'anno prima. Non si cancella: si chiude.
- Un'importazione non lo tocca e non parte nessuna email *(dedotto)*: il gruppo che riceve il
  servizio non è della Zona.

### D-79 — «Organi di Zona», moduli che si spengono, pagina iniziale dal nome

Decisioni di Andrea (2026-12-30).

- Il modulo di D-72 si chiama **«Organi di Zona»** ovunque si vede, indirizzi compresi
  (`/organi-di-zona/`). `/pattuglie/…` rimanda ai nuovi indirizzi, link al calendario compreso. Nel
  codice restano `apps/pattuglie`, il namespace e le tabelle. «Pattuglie» è la voce che le elenca.
- **Interruttore anche per Assemblee** (con le pagine del voto), **Nota Spese e Contributo Fo.Ca.**
  (`apps/core/moduli.py`), accesi dopo l'aggiornamento. Anagrafica, Tirocinanti e Amministrazione
  non si spengono. Lo usano `ADMIN`, `SEGRETERIA` e `RDZ` diretti, mai per delega. Da spento: 404,
  niente menu, «Da fare», testi delle email e comandi periodici; i dati non si toccano. Django
  admin resta aperto *(dedotto)*: è lo strumento tecnico, non il modulo.
- **Con qualcosa in sospeso lo spegnimento è bloccato** e il messaggio dice che cosa: lavori o
  votazioni aperti, note spese non chiuse, campagne non `LIQUIDATA`. Le bozze delle note spese non
  bloccano: una dimenticata impedirebbe per sempre di spegnere; la conferma dice quante sono.
- **«Panoramica» non è più una voce**: la pagina iniziale si apre dal nome del modulo, una freccia
  separata apre e chiude le voci.
- **«Mailing list» e «Modelli» si aprono da Impostazioni**, con il solo ruolo diretto: prima
  bastava una delega. Il controllo è nelle viste e nel service layer
  (`puo_gestire_organigramma()`).

### D-80 — Dopo una release: pagine rimaste aperte e «Da sapere»

Decisioni di Andrea (2027-01-01), dal Quaderno di Caccia 2.39.0. Lì l'app tiene una copia di sé sul
telefono e deve sostituirla; qui è solo online, e resta indietro solo una pagina lasciata aperta.

- **La pagina si ricarica da sola** quando ci si torna e la versione sul server è cambiata, se non
  c'è nulla da perdere. Con dati scritti o una finestra aperta compare un avviso con «Aggiorna» e
  «Più tardi». Una ricarica sola per versione.
- Le pagine nate da un invio non si ricaricano: si ripeterebbe l'invio, o si perderebbe un link
  mostrato una volta sola (calendario, seggi). Voto e proiettori restano fuori.
- Il controllo parte senza cookie, per non allungare la sessione; `/versione/` è pubblica e dà una
  sigla, non il numero di versione.
- **«Da sapere»**: le novità che chiedono di fare qualcosa, a chi riguardano e una volta per
  persona, finché non preme «Ho capito». Testo e destinatari si decidono a ogni release; chi ha
  l'account da dopo non le vede, chi impersona nemmeno.
- Non ripresi perché qui non servono: barra di avanzamento, versione minima, conteggio dei
  dispositivi.

## 3. Stack

| Ambito | Scelta |
| --- | --- |
| Linguaggio | Python ≥ 3.14 |
| Framework | Django ≥ 6.0 |
| Database | PostgreSQL ≥ 17 |
| Gestione ambiente | `uv` + `pyproject.toml` (hatchling), `mise` per i task |
| Autenticazione | `django-allauth` (email + MFA), `django-axes` |
| Audit | `django-auditlog` |
| Permessi oggetto | nessuna dipendenza dedicata: visibilità e perimetro sono nel service layer (`gruppi_visibili()`, `partecipazioni_visibili()`, D-13) |
| Impersonificazione | `django-hijack` (D-27) |
| Macchine a stati | `django-fsm-2` |
| Parsing autorizzazioni | `pdfplumber` (parser interno, D-07) |
| Export | `openpyxl` (XLSX), `csv` stdlib, `WeasyPrint` (PDF report) |
| Frontend | Bootstrap 6 (alpha) via `django-agesci-campania-theme >= 3.0.0a11` |
| Qualità | `ruff`, `black`, `mypy`, `pytest` + `pytest-django` |
| CI | GitHub Actions |
| Invio email | SMTP, Gmail API (`google-auth`), Microsoft Graph (`msal`) — extra opzionali |
| Server | `gunicorn` |

---

## 4. Struttura del repository

```
catello-hirpinia/
├── .github/workflows/ci.yml
├── config/
│   ├── settings/{base,dev,prod,test}.py
│   ├── urls.py, wsgi.py, asgi.py
├── apps/
│   ├── core/            # template base, context processor, utility
│   │   └── email/       # backend di invio: SMTP, Gmail, Microsoft Graph
│   ├── organizzazione/  # Gruppo, AnnoAssociativo, AllowlistGruppo
│   ├── accounts/        # Utente, Ruolo, Delega, permessi, allauth adapter
│   ├── anagrafica/      # Capo, IncaricoUnita, Importazione*, importer
│   └── contributi/      # Campagna, TipologiaCampo, Partecipazione,
│                        # Contributo*, calcolo.py, visibilita.py, bonifici.py
├── docker/
├── docs/Catello_Progettazione.md
├── static/, templates/
├── compose.yaml, compose.prod.yaml, configure-prod.sh
├── pyproject.toml, .mise.toml, .env.example
├── CLAUDE.md, README.md, LICENSE, .gitignore
└── manage.py
```

---

## 5. Modello di dominio

### 5.1 `organizzazione`

**`Gruppo`**

| Campo | Tipo | Note |
| --- | --- | --- |
| `codice` | Char(8) **PK** | Ordinale AGESCI, es. `E0133` |
| `nome` | Char(100) | Es. `AVELLINO 1` |
| `is_comitato_zona` | Bool | `True` per `E9001`; esclude da account e contributi |
| `email_istituzionale` | Email | Da `EMAIL GRUPPO` del CSV |
| `indirizzo`, `civico`, `cap`, `comune`, `provincia`, `telefono` | Char | Da CSV |
| `codice_fiscale`, `denominazione_sociale`, `parrocchia`, `diocesi` | Char | Da CSV |
| `iban`, `intestazione_conto` | Char | Inseriti dal gruppo, validati (D-14) |
| `data_autorizzazione` | Date, null | Ultima `data_aggiornamento` importata (D-09) |
| `origine` | `IMPORT` / `MANUALE` | Creato da import BuonaStrada o da interfaccia (D-24) |
| `account_consentiti` | PositiveSmallInt, default 1 | `E9001` vale 2 (D-33) |

Lo stato attivo/disattivo **non è un campo di `Gruppo`**: vive in `StatoGruppoAnno` e si
risolve con `Gruppo.e_attivo(anno)` (D-24).

**`StatoGruppoAnno`** — `gruppo`, `anno_scout`, `attivo`, `motivo`, `disposto_da`,
`disposto_il`; `unique_together = ("gruppo", "anno_scout")`.

**`AnnoAssociativo`** — `anno` (int, unique, = anno di chiusura), proprietà
`data_inizio` (1/10/anno−1) e `data_fine` (30/9/anno).

**`AllowlistGruppo`** — `codice_gruppo`, `email`, `origine` (`IMPORT` | `MANUALE`),
`creata_il`, `creata_da`.

### 5.2 `accounts`

**`Utente(AbstractUser)`** — vedi D-03. Stati: `ATTIVO`, `IN_ATTESA`, `SOSPESO`.

**`Ruolo`** — `utente`, `tipo`, `gruppo` (per `CG`), `branca` (per `IABZ`), `settore`
(per `ISZ`), `attivo`, `data_inizio`, `data_fine`, `assegnato_da`, `origine`
(`DERIVATO` per `CG`, `AMMINISTRATIVO` per gli altri — vedi D-30).

**`Delega`** — `delegante`, `delegato`, `ruolo`, `attiva`, `data_inizio`,
`data_fine` (**obbligatoria**), `note`.

**`InvitoAttivazione`** — attivazione tramite OTP (D-20), riusato anche per invitare i
delegati (D-26): `delega_pendente` FK opzionale.

Nessun vincolo di unicità su `Ruolo.utente` né su `Delega.delegato`: un utente può
detenere più ruoli e più deleghe (D-28), usandone uno alla volta (D-73).

### 5.3 `anagrafica`

**`Capo`** — identità persistente della persona (D-22).

| Campo | Note |
| --- | --- |
| `codice_socio` | Char **PK** |
| `nome`, `cognome`, `sesso`, `data_nascita`, `comune_nascita` | Da CSV |
| `codice_fiscale`, `nazionalita`, indirizzo/residenza | Da CSV |
| `email`, `cellulare`, `professione` | Da CSV. Se il CSV riporta più valori separati da `;`, qui resta il primo (vedi `RecapitoCapo`) |
| `attivo` | `False` se assente dall'ultimo import del proprio gruppo |
| `data_disattivazione` | Valorizzata alla disattivazione, azzerata alla riattivazione |
| `utente` | FK opzionale verso l'account personale |

**`RecapitoCapo`** — email e cellulari multipli (il CSV BuonaStrada può riportare più
valori separati da `;` per la stessa persona): `capo` FK, `tipo` (`EMAIL`/`CELLULARE`),
`valore`. Un valore per riga, unique su `(capo, tipo, valore)`. Sincronizzato ad ogni
import: aggiunge i valori nuovi, rimuove quelli non più presenti nel file corrente.

**`CensimentoCapo`** — fotografia annuale della persona.

| Campo | Note |
| --- | --- |
| `capo` | FK |
| `anno_scout` | int |
| `gruppo` | FK — l'ordinale usato per il perimetro di D-21 |
| `branca`, `is_capogruppo` | Derivati dagli incarichi (D-08) |
| `a_disposizione` | Derivato: nessun incarico nell'anno (D-31) |
| `livello_foca`, `comunita_socio`, `status_socio`, `ingresso_coca` | Da CSV |
| `livello_foca_manuale` | Livello indicato a mano su un censimento provvisorio (D-76) |

`unique_together = ("capo", "anno_scout")`

**`IncaricoUnita`** — nuovo rispetto a `Dashboard_Zona`.

| Campo | Note |
| --- | --- |
| `capo` | FK |
| `anno_scout` | int |
| `gruppo_servizio` | FK(Gruppo) — il gruppo la cui autorizzazione dichiara l'incarico (D-34) |
| `codice_unita` | `G1`, `L1`, `O1`, `T1`, … |
| `nome_unita` | `BRANCO/CERCHIO MISTO`, … |
| `branca` | `LC` / `EG` / `RS` / `ADULTI` / `SCONOSCIUTA` |
| `genere_unita` | `MASCHILE` / `FEMMINILE` / `MISTO` (valore dal parser) |
| `funzione` | Vocabolario chiuso (D-08) |
| `livello_foca` | int |
| `origine` | `IMPORT` / `MANUALE` (D-32) |
| `cessato_il` | DateTime null — attivo se nullo (D-32) |
| `assegnato_da` | FK(Utente) null, per gli incarichi manuali |

`unique_together = ("capo", "anno_scout", "gruppo_servizio", "codice_unita", "funzione")`
sui soli incarichi attivi (`UniqueConstraint` con `condition=Q(cessato_il__isnull=True)`).

**`DecisioneTirocinio`** — `capo`, `stato` (`IN_CORSO` | `COMPLETATO`), `anno_scout`,
`data_completamento` (solo se completato), chi e quando ha deciso e annullato. Una sola non
annullata per capo (D-76).

**`TrasferimentoCapo`** — registro dei passaggi fra gruppi, vedi D-29.

**`IncaricoUnita`** fa riferimento al `CensimentoCapo` dell'anno, non al `Capo`. Le
pattuglie sono nell'app `pattuglie` (`Organo`, `ComponenteOrgano`: D-72).

**`ImportazioneCSV`** e **`ImportazioneAutorizzazioni`** — tracciano ogni esecuzione:
file, anno, conteggi, anomalie in JSON, **capi disattivati**, utente, timestamp. Report
scaricabile in CSV.

**`EsportazioneAnagrafica`** — traccia di ogni export di dati personali, vedi D-23.

### 5.4 `contributi`

**`Campagna`** — `anno` (unique), `budget`, `tetto_per_partecipazione` (default 50,00),
`data_inizio_inserimento`, `data_fine_inserimento`, `stato` (FSM), `creata_da`,
`chiusa_il`, `liquidata_il`, `riferimento_bonifico`.

**`TipologiaCampo`** — vedi D-11.

**`Partecipazione`** — `campagna`, `capo` (**`on_delete=PROTECT`**, D-22), `gruppo`,
`tipologia`, `descrizione_altro`,
`data_inizio`, `data_fine`, `luogo`, `quota_versata`, `stato` (FSM),
`motivazione_respingimento`, `inserita_da`, `valutata_da`, `data_valutazione`.

**`AllegatoPartecipazione`** — file, tipo, caricato_da; solo per
`DOCUMENTI_RICHIESTI`.

**`ContributoPartecipazione`** — importo congelato alla chiusura, con `is_simulazione`
(D-16). È l'unico aggregato persistito: il totale per gruppo si calcola sommando le
partecipazioni secondo l'attribuzione corrente (D-29), così una ri-attribuzione sposta il
versamento senza ricalcoli.

---

## 6. Importazione anagrafica

### 6.1 CSV "Ricerca Soci" di BuonaStrada

Trappole del formato, tutte verificate sul file di test (187 righe, 81 colonne):

1. La **prima riga è `sep=,`** e va saltata.
2. Encoding **UTF-8 con BOM** → `encoding="utf-8-sig"`.
3. La maggior parte dei valori è racchiusa come `="valore"` → va scartato l'involucro.
   **Le date no**: `25/02/1981` è nudo.
4. Ogni riga dati ha una **virgola finale**: 81 intestazioni contro 82 campi.
   `csv.DictReader` gestisce l'eccedenza in `restkey` senza slittamento di colonne;
   **pandas con impostazioni di default corromperebbe silenziosamente l'allineamento**.
   Usare `csv.DictReader`. Se in futuro servisse pandas, obbligatorio `index_col=False`.
5. Le colonne `INCARICO`, `UNITA INCARICO`, `INCARICO IN ZONA`, `INIZIO MANDATO`,
   `SCADENZA MANDATO` sono **vuote** nell'export filtrato sulle Comunità Capi (verificato:
   0 valorizzate su 187). Gli incarichi **non** sono ricavabili da qui: servono i PDF.
6. `BRANCA` vale sempre `Adulti` e `TIPO UNITA` sempre `` COMUNITA` CAPI `` nello stesso
   export: non usarli per dedurre la branca di servizio.

**Disattivazione dei capi assenti (D-22, D-29).** Al termine della scrittura, l'import
calcola il delta sui gruppi presenti nel file: un capo che aveva un censimento e non
compare in **nessuna** riga dell'import passa ad `attivo = False`. Se compare sotto un
ordinale diverso non è un'uscita ma un **trasferimento**: si aggiorna il censimento e si
registra in `TrasferimentoCapo`. Questo è l'**unico** punto in cui si rileva un
trasferimento (D-34): l'import delle autorizzazioni non ne rileva mai. Nessuna cancellazione, mai. I capi dei gruppi **non**
presenti nel file restano invariati. Disattivati e trasferiti sono due sezioni distinte
del report.

Chi può eseguire: ruoli da `SEGRETERIA` in su.

### 6.2 PDF di autorizzazione

Flusso: upload multiplo → per ogni file `apps.anagrafica.parser.parse_pdf()` → ordinamento per
`data_aggiornamento` crescente → controllo contro `Gruppo.data_autorizzazione` (D-09) →
scrittura `IncaricoUnita` → derivazione di `branca`, `is_capogruppo` e pattuglie →
report anomalie.

**Il gruppo dell'autorizzazione è il gruppo di servizio (D-34)**, non il gruppo del capo:
si scrive su `IncaricoUnita.gruppo_servizio` e **non** aggiorna `CensimentoCapo.gruppo`.
Un capo che compare nell'autorizzazione di un gruppo diverso da quello di censimento non
è un trasferimento: presta servizio altrove.

**Derivazione della branca principale** (porting da `Dashboard_Zona`, esteso): prima
branca fra `LC`/`EG`/`RS` presente negli incarichi del capo; se assente,
`SUPPORTO_GRUPPO`/`SUPPORTO_AZIONE_EDUCATIVA`/`FORMATORE` → `SG`,
`AE_GRUPPO`/`AE_UNITA` → `AE`;
altrimenti invariata.

**Capigruppo:** azzeramento in blocco di `is_capogruppo` per l'anno, poi riassegnazione
in base agli incarichi `CAPO_GRUPPO`. Comportamento portato e da mantenere: senza il
reset, un capogruppo uscente resterebbe tale. Il `Ruolo` di piattaforma `CG` si allinea
allo stesso calcolo (D-30), deleghe comprese.

**A disposizione:** i capi censiti senza alcun incarico **attivo** nell'anno ricevono
`a_disposizione = True` (D-31). Il flag va azzerato e ricalcolato a ogni import, non
aggiornato in modo incrementale.

**Sostituzione integrale (D-32):** l'autorizzazione importata sostituisce tutti gli
incarichi di quel gruppo per quell'anno, **inclusi quelli assegnati manualmente**. La
sostituzione cessa i precedenti (`cessato_il`), non li cancella.

**Trasferimenti (D-29, D-32):** i capi risultati trasferiti vedono cessati gli incarichi
del gruppo di provenienza e passano ad «A disposizione» nel gruppo di destinazione, in
attesa dell'autorizzazione o di un'assegnazione manuale.

Un capo presente nei PDF ma assente in anagrafica **non viene creato**: finisce nel report
anomalie. L'anagrafica CSV è la fonte autorevole delle persone.

---

## 7. Flusso operativo del contributo

1. **Apertura** (segreteria): crea la campagna dell'anno, imposta budget, tetto e
   finestra di inserimento.
2. **Inserimento** (gruppi): ogni gruppo inserisce le partecipazioni dei propri capi,
   una alla volta oppure caricando un file xlsx (D-21). `quota_versata` precompilata da
   `TipologiaCampo.quota_default`. Solo capi **attivi**, censiti nell'anno e
   appartenenti al gruppo. Segreteria, `ADMIN` e `RDZ` possono caricare per tutti i
   gruppi. Se il capo si trasferisce, la partecipazione viene ri-attribuita al nuovo
   gruppo, che diventa destinatario del bonifico (D-29).
3. **Valutazione** (`IN_VALUTAZIONE`): CFM/CFA/CCG passano automaticamente ad
   `APPROVATA` (la segreteria verifica solo l'effettiva partecipazione). Le altre sono
   valutate dal Comitato, con facoltà di richiedere documentazione.
4. **Simulazione** (segreteria): calcolo a vuoto, ripetibile.
5. **Chiusura** (`CHIUSA`): calcolo definitivo, importi congelati, visibilità
   cross-gruppo sbloccata. Richiede IBAN validi e nessuna partecipazione pendente.
6. **Bonifici**: export CSV/XLSX, un'unica disposizione dopo il 20 settembre.
7. **Liquidazione** (`LIQUIDATA`): registrazione di data e riferimento del bonifico.

---

## 8. Invio delle email

### 8.1 Architettura

Un solo punto di configurazione (`EMAIL_PROVIDER`), un solo punto di traduzione
(`apps/core/email/__init__.py::backend_path()`), nessuna conoscenza del provider nel
codice applicativo. Un provider sconosciuto solleva `ImproperlyConfigured`
**all'avvio**: è preferibile un mancato boot a una piattaforma che gira senza mandare
email di verifica.

```
apps/core/email/
├── __init__.py      mappa EMAIL_PROVIDER -> backend, backend_path()
├── base.py          ApiEmailBackend: MIME, fail_silently, cache del token
├── gmail.py         GmailServiceAccountBackend, GmailOAuthBackend
└── microsoft.py     MicrosoftGraphBackend
```

`base.ApiEmailBackend` implementa già la parte comune fra Gmail e Graph: conversione del
messaggio Django in MIME (`message.message().as_bytes(linesep="\r\n")`), rispetto di
`fail_silently`, cache del token di accesso e logging che **non registra mai il corpo
del messaggio né il token**. Le sottoclassi implementano solo `_richiedi_token()` e
`_invia_mime()`.

I token di accesso durano un'ora: vanno tenuti nella cache di Django (chiave distinta
per provider), non richiesti a ogni invio. Su risposta `429` o `5xx` serve un retry con
backoff esponenziale, massimo 3 tentativi.

Le dipendenze dei provider sono **extra opzionali** in `pyproject.toml`
(`uv sync --extra gmail`, `uv sync --extra microsoft`): un deploy SMTP non installa né
`google-auth` né `msal`.

### 8.2 Gmail — service account (consigliato)

Richiede Google Workspace. Il service account impersona la casella mittente tramite
**delega a livello di dominio**; non esiste alcun token utente da rinnovare e un cambio
password della casella non interrompe l'invio.

Configurazione lato Google:

1. Progetto in Google Cloud Console, API Gmail abilitata.
2. Service account con chiave JSON.
3. In Admin Console Workspace → *Sicurezza → Controllo API → Delega a livello di
   dominio*: autorizzare il Client ID del service account **solo** per lo scope
   `https://www.googleapis.com/auth/gmail.send`.

Implementazione: `google.oauth2.service_account.Credentials.from_service_account_info(...)`
con `.with_subject(GMAIL_MITTENTE)` e scope `gmail.send`; invio in POST su
`https://gmail.googleapis.com/gmail/v1/users/me/messages/send` con il MIME in
base64 **url-safe** nel campo `raw`.

La chiave JSON sta in `.env` (o in un file montato read-only), mai nel repository.
Rotazione annuale.

### 8.3 Gmail — OAuth utente (`gmail.send`)

Alternativa quando la delega di dominio non è disponibile. Si usano client id, client
secret e refresh token; l'access token si rinnova da solo.

Vincoli da conoscere prima di sceglierla:

- un'app con schermata di consenso **esterna** in stato *Testing* riceve refresh token
  che **scadono dopo 7 giorni**: inutilizzabile in produzione;
- pubblicare l'app richiede la verifica Google con audit di sicurezza, perché gli scope
  Gmail sono *restricted*;
- se l'app è **interna** a un'organizzazione Workspace, non si applicano né la scadenza
  a 7 giorni né il limite di utenti di test — è l'unica configurazione OAuth utente
  praticabile;
- un cambio password della casella **revoca** il refresh token quando questo contiene
  scope Gmail: l'invio si interrompe finché non si ri-autorizza.

Per queste ragioni il service account resta la prima scelta e questa modalità è il
ripiego, non il default.

### 8.4 Microsoft 365 / Exchange Online — Microsoft Graph

È l'equivalente Microsoft del service account: autenticazione **client credentials**
(app-only), nessun utente coinvolto, nessun token da rinnovare a mano.

Configurazione lato Entra ID:

1. Registrazione applicazione; annotare `tenant_id` e `client_id`.
2. Permesso **applicativo** `Mail.Send`, con consenso amministratore.
3. **Application Access Policy** (`New-ApplicationAccessPolicy` in Exchange Online
   PowerShell) per restringere l'applicazione alla **sola** casella mittente. Senza
   questo passaggio `Mail.Send` applicativo consente l'invio da qualunque cassetta del
   tenant: è il punto più importante dell'intera configurazione.
4. Segreto client con scadenza in calendario, oppure certificato.

Implementazione: `msal.ConfidentialClientApplication` con scope
`https://graph.microsoft.com/.default`; invio in POST su
`https://graph.microsoft.com/v1.0/users/{mittente}/sendMail` con il MIME in base64 e
`Content-Type: text/plain`.

**Perché non SMTP su Microsoft 365.** Microsoft sta ritirando l'autenticazione di base
per SMTP AUTH in Exchange Online: comportamento invariato fino a dicembre 2026,
disattivazione predefinita per i tenant esistenti a fine dicembre 2026 (con possibilità
di riabilitazione da parte dell'amministratore), indisponibilità per i nuovi tenant e
rimozione definitiva prevista nel 2027. Una piattaforma che entra in esercizio adesso
non deve nascere su un meccanismo con data di scadenza nota.

> *Nota:* il calendario è stato rivisto più volte da Microsoft. Va verificato sulla
> documentazione ufficiale prima del deploy.

### 8.5 SMTP con password

Mantenuto e pienamente supportato: `django.core.mail.backends.smtp.EmailBackend`
standard, con STARTTLS (porta 587) o SSL implicito (porta 465).

Casi d'uso legittimi:

- **Exchange on-premises**, dove la deprecazione di Exchange Online non si applica;
- relay SMTP interno o di ente;
- provider transazionali (Brevo, Postmark, Mailgun) con API key come password;
- Gmail con password per le app, come ripiego temporaneo.

Requisiti: cifratura sempre attiva (`EMAIL_USE_TLS` **oppure** `EMAIL_USE_SSL`, mai
entrambe, mai nessuna delle due), credenziali solo in `.env`.

### 8.6 Requisiti trasversali

- Nessuna credenziale nel repository, nei log o nei messaggi di errore.
- `DEFAULT_FROM_EMAIL` coerente con la casella autorizzata dal provider: con service
  account e Graph, inviare da un mittente diverso da quello autorizzato fallisce.
- Comando di verifica `manage.py test_email <destinatario>` che invia un messaggio di
  prova e riporta il provider attivo: serve in fase di deploy per validare la
  configurazione prima di aprire le registrazioni.
- Test con `locmem`, mai invii reali nella suite.
- Le email della piattaforma sono transazionali (verifica registrazione, reset
  password, notifiche di valutazione): volumi bassi, nessun invio massivo.

### 8.7 Mailpit — sviluppo e interruttore di produzione

Due meccanismi distinti, entrambi appoggiati allo stesso strumento (Mailpit, catcher
SMTP con interfaccia web), da non confondere:

**In sviluppo**, Mailpit è semplicemente una destinazione per il provider `smtp` già
esistente (§ 8.5): `EMAIL_PROVIDER=smtp` puntato su `localhost:1025` invece che su un
server reale. Nessun backend nuovo, nessuna eccezione all'architettura di § 8.1 — è lo
stesso meccanismo di scelta del provider all'avvio, solo con un endpoint locale.
Girato in Docker (`compose.yaml`, servizio opzionale, mai avviato da un `up -d` senza
argomenti) per non richiedere un'installazione a parte.

**In produzione** esiste invece un secondo meccanismo, volutamente un'eccezione a § 8.1:
un flag booleano su "Impostazioni di piattaforma" (`ImpostazioniPiattaforma.
email_su_mailpit`), letto **a ogni invio** anziché una sola volta all'avvio. Quando
attivo, ogni email che l'applicazione tenta di inviare viene reindirizzata su un
Mailpit interno (`EMAIL_MAILPIT_HOST`/`EMAIL_MAILPIT_PORT`) invece di raggiungere il
provider configurato in `EMAIL_PROVIDER`, senza riavviare il processo. Implementato in
un solo modulo aggiuntivo, `apps/core/email/override.py::MailpitOverridableBackend`,
selezionato incondizionatamente da `config/settings/prod.py` come mailer `default` di
`MAILERS` (gli alias `provider` e `mailpit` sono i due trasporti fra cui sceglie): la
decisione fra provider reale e Mailpit avviene lì, mai in view o service layer, che
continuano a usare solo `django.core.mail`.

Motivazione: verificare in produzione, con dati e configurazione reali, che l'intera
catena di invio funzioni — `TemplateEmail` compreso — senza recapitare email vere
durante la verifica. Il rischio operativo è simmetrico al beneficio: mentre attivo,
nessuna email reale (reset password, OTP, inviti) raggiunge i destinatari, senza errore
visibile lato utente. Per questo il flag è tracciato in `django-auditlog` (come ogni
altro campo di `ImpostazioniPiattaforma`) e l'interfaccia mostra un avviso esplicito
accanto al controllo. Dettagli operativi in
`docs/email/mailpit-override-produzione.md`.

## 9. Milestone

| # | Contenuto | Dipendenze |
| --- | --- | --- |
| **M0** | Scaffold: settings split, uv, mise, Docker, tema, CI, `.env.example` | — |
| **M1** | `organizzazione` + `accounts`: Gruppo, `StatoGruppoAnno`, Utente, Ruolo, Delega multipla, `ruoli_effettivi()` e `gruppi_visibili()`, allauth, MFA, allowlist, backend email (§ 8) | M0 |
| **M1b** | Attivazione con OTP massiva (D-20), recupero autonomo (D-25), delega a iniziativa del titolare con invito (D-26), impersonificazione (D-27) | M1 |
| **M2** | Import CSV BuonaStrada: `Capo` + `CensimentoCapo`, disattivazione dei non censiti (D-22), rilevazione dei trasferimenti (D-29), report anomalie | M1 |
| **M3** | Import autorizzazioni: `IncaricoUnita`, pattuglie, derivazioni (branca, capogruppo, a disposizione), sincronizzazione del ruolo `CG` (D-30), controllo snapshot | M2 |
| **M3b** | Assegnazione manuale degli incarichi con perimetro per ruolo (D-32), servizio fuori dal gruppo di censimento (D-34) | M3 |
| **M4** | `contributi` — modelli, FSM, inserimento manuale e caricamento xlsx con perimetro per ruolo (D-21) | M2 |
| **M5** | Valutazione, `calcolo.py`, simulazione, chiusura | M4 |
| **M6** | IBAN validato, export bonifici CSV/XLSX, liquidazione | M5 |
| **M7** | Visibilità cross-gruppo, report PDF, rifiniture | M5 |
| **M7b** | Ciclo di vita del gruppo da interfaccia: disattivazione con effetto sulle partecipazioni, riattivazione, nuovo gruppo (D-24) | M5 |
| **M8** | Export anagrafica xlsx/csv con filtri e raggruppamenti (D-23) | M3 |

**M3 e M8 sono parallelizzabili** rispetto a M4–M6: i due rami condividono solo `Capo`.
**M5 è la milestone a rischio più alto**: concentra FSM, calcolo monetario e permessi.
**M1b è la seconda per rischio**: OTP, deleghe a cascata e impersonificazione sono tutte
superfici di sicurezza, e vanno implementate con test espliciti sui casi negativi
(codice scaduto, delega di secondo livello, azione preclusa in impersonificazione).

Non esistono prerequisiti esterni: il parser è già dentro il repository (D-07), quindi
M3 dipende solo da M2.

---

## 10. Decisioni operative

Tutti i punti aperti sono stati chiusi. Restano tre **verifiche** da eseguire sui dati
reali o sull'ambiente, elencate in § 10.1.

| # | Questione | Decisione |
| --- | --- | --- |
| A-1 | Parser delle autorizzazioni | Codice **internalizzato** nel progetto, nessuna dipendenza esterna (D-07) |
| A-2 | Amministratori iniziali | Creati in fase di inizializzazione con `manage.py createsuperuser`. Vanno creati **almeno due** account prima della messa in esercizio, per non avere un unico punto di fallimento sulla piattaforma che gestisce i bonifici |
| A-3 | Email transazionali | Provider selezionabile via `EMAIL_PROVIDER`: Gmail con service account (consigliato) o OAuth `gmail.send`, Microsoft 365 via Graph, SMTP con password per Exchange on-premises e provider generici. Dettaglio in § 8 |
| A-4 | Retention | **Tutte** le annualità restano consultabili a tempo indeterminato. La cancellazione è solo manuale, riservata a `ADMIN`, e passa da una conferma esplicita. Nessuna procedura automatica di purge |
| A-5 | Causale del bonifico | Configurabile in due punti: valore predefinito nella **pagina impostazioni** (accessibile da `SEGRETERIA` in su) e sovrascrivibile **al momento della generazione** dell'export. Default: `Contributo FoCa <anno> - AGESCI Zona Hirpinia` |
| A-6 | Disattivazione di un gruppo con partecipazioni | **Deciso:** nessun contributo per l'intero anno, partecipazioni `RESPINTA` con causale «Gruppo non più attivo»; quelle dei capi trasferiti seguono il capo (D-24, D-29) |
| A-7 | I RdZ nell'assegnazione manuale degli incarichi | **Deciso:** sì, stesso perimetro di segreteria e superadmin (D-32) |
| A-8 | Trattamento di `E9001` nel contributo | **Deciso:** escluso da partecipazioni e bonifici (D-33) |
| A-9 | Competenza quando censimento e servizio divergono; ricerca dei capi | **Deciso:** competente è il gruppo di **censimento**; ricerca solo per codice socio, oppure import dell'autorizzazione per segreteria/admin/RdZ (D-34) |
| A-10 | Disattivazione di un gruppo a campagna già `CHIUSA` e non ancora liquidata | **Deciso:** prima si ri-attribuiscono le partecipazioni dei capi trasferiti, poi il gruppo non viene pagato; importi degli altri invariati e somma non erogata al residuo (D-24) |

### 10.1 Verifiche pendenti

Non sono decisioni, ma controlli da fare prima o durante l'implementazione.

| # | Verifica | Quando |
| --- | --- | --- |
| V-1 | Il socio 1690974, presente nelle autorizzazioni di E3471 (15/01/2026) e E1681 (08/05/2026): trasferimento o servizio in due gruppi? Solo il CSV anagrafico lo stabilisce | Caso di test naturale per M3 |
| V-2 | La mappatura `H1`/`M1` → maschile e `I1`/`N1` → femminile, dedotta dal campione 2026. In scrittura vale comunque `genere_unita` dal parser; la tabella serve solo come controllo di coerenza | Su una seconda annualità |
| V-3 | `zonahirpinia.org` è su Google Workspace o è una casella Gmail consumer? Determina quale provider email configurare (§ 8) | Prima del deploy |

### Impostazioni di piattaforma

A-5 introduce la necessità di un modello di configurazione a riga singola, sul pattern
`SiteConfig` di `Dashboard_Zona`:

```
ImpostazioniPiattaforma  (singleton, pk=1)
    causale_bonifico_default   Char
    tetto_partecipazione_default  Decimal   # valore proposto alle nuove campagne
    email_segreteria           Email
    manutenzione               Bool
```

Modificabile da `SEGRETERIA` in su, **esclusi i delegati** (coerente con D-11).

## 11. Riferimenti

- `django-agesci-campania-theme` — https://github.com/AGESCI-Campania/django-agesci-campania-theme
- `autorizzazioni-agesci` v1.0.1 — progetto di origine del parser PDF incorporato in
  `apps/anagrafica/parser/` (Andrea Bruno, MIT)
- *Manuale AGESCI Immagine coordinata 2011*, sez. 7 (colori)
- Progetto di riferimento per il deploy: **Plancia** (AGESCI Campania)
- Gmail API, invio messaggi — https://developers.google.com/gmail/api/guides/sending
- Google OAuth 2.0, scadenza dei refresh token — https://developers.google.com/identity/protocols/oauth2
- Microsoft Graph, `sendMail` — https://learn.microsoft.com/graph/api/user-sendmail
- Deprecazione Basic auth per SMTP AUTH in Exchange Online — https://techcommunity.microsoft.com/blog/exchange/updated-exchange-online-smtp-auth-basic-authentication-deprecation-timeline/4489835
