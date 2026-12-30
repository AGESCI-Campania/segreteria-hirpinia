# Docker — installazione, configurazione ed esecuzione

Guida operativa per eseguire Catello con Docker, sia in sviluppo che in produzione. Per
le decisioni architetturali dietro queste scelte (perché solo il database gira sempre
in sviluppo, perché il reverse proxy è selezionabile, perché `createcachetable` non è
nell'entrypoint) la fonte di verità resta
[`docs/Catello_Progettazione.md`](Catello_Progettazione.md) § D-17/D-18; questa guida è
il "come fare".

## Panoramica

Catello usa Docker in due modi diversi, non intercambiabili:

| | Sviluppo | Produzione |
| --- | --- | --- |
| File compose | `compose.yaml` | `compose.prod.yaml` (+ `compose.prod.nginx.yaml` opzionale) |
| Cosa gira in Docker | PostgreSQL (sempre) + Mailpit (opzionale, solo se avviato esplicitamente) | PostgreSQL + applicazione (Gunicorn) + pulizia periodica delle sessioni scadute + Mailpit (opzionale, profilo `mailpit`), reverse proxy incluso solo con l'opzione `nginx-docker` |
| Cosa gira sull'host | Django (`manage.py runserver`), via `uv`/`mise` | Nulla, salvo eventualmente il reverse proxy (`nginx-host`/`apache-host`) |
| Server applicativo | `runserver` (autoreload, debug toolbar) | `gunicorn` |
| Immagine applicativa | Non costruita | Costruita da `docker/Dockerfile` |

Mailpit non è un provider email in più: è un catcher SMTP usato **tramite il provider
`smtp` già esistente**, puntato su `localhost:1025` invece che su un server reale — vedi
[`docs/email/sviluppo-e-test.md`](email/sviluppo-e-test.md). In produzione lo stesso
container serve invece da destinazione per l'interruttore "Invia le email su Mailpit" in
Impostazioni — vedi
[`docs/email/mailpit-override-produzione.md`](email/mailpit-override-produzione.md).

Non esiste un solo `docker-compose.yml`: usare il file giusto per l'ambiente giusto è
essenziale, altrimenti si finisce per costruire un'immagine di produzione mentre si
lavora in locale, o viceversa.

## Prerequisiti

- **Sviluppo**: Docker Engine + plugin Compose (`docker compose version`), [`uv`
  ](https://github.com/astral-sh/uv), [`mise`](https://mise.jdx.dev/), Python ≥ 3.14
  (installato da `mise`, non serve installarlo a parte).
- **Produzione**: solo Docker Engine + plugin Compose sul server. Non serve Python, `uv`
  né `mise` sull'host: tutto vive dentro l'immagine costruita da `docker/Dockerfile`.

Verifica rapida:

```bash
docker compose version   # richiede il plugin "compose", non il vecchio docker-compose standalone
```

---

## Sviluppo

In sviluppo **PostgreSQL gira sempre in Docker**; Django gira sull'host per avere
autoreload, debug toolbar e un ciclo di modifica/verifica rapido. Mailpit (cattura email
locale) è nello stesso `compose.yaml` ma **opzionale**: va avviato esplicitamente, non
parte con `mise run db-up`.

### 1. Clona e installa i tool

```bash
git clone https://github.com/AGESCI-Campania/catello-hirpinia.git
cd catello-hirpinia

mise install   # installa Python 3.14 e uv alla versione richiesta da .mise.toml
uv sync        # crea .venv e installa le dipendenze (mai pip install diretto)
```

### 2. Configura l'ambiente

```bash
cp .env.example .env
```

Per lo sviluppo i valori di default in `.env.example` funzionano quasi tutti così come
sono (`DEBUG=True`, `EMAIL_PROVIDER=console`, credenziali PostgreSQL locali). Da
personalizzare comunque:

- `SECRET_KEY` — qualunque stringa casuale va bene in locale, ma **non riusare mai** il
  valore di sviluppo in produzione.
- `DOMINI_RUOLI_EFFETTIVI` ed `EMAIL_SEGRETERIA` se si vuole testare l'attivazione
  account con domini reali.

Il resto delle variabili (email, provider Gmail/Microsoft) è documentato in
[`docs/email/README.md`](email/README.md); in sviluppo il default `EMAIL_PROVIDER=console`
non richiede altro.

### 3. Avvia PostgreSQL in Docker

```bash
mise run db-up        # equivalente a: docker compose up -d db
```

`compose.yaml` espone PostgreSQL su `localhost:5432` con le credenziali lette da `.env`
(default `catello`/`catello` se non impostate), e persiste i dati nel volume Docker
`postgres_data` — sopravvive a `docker compose down`, non a `docker compose down -v`.

```bash
mise run db-down       # ferma il container, i dati restano nel volume
docker compose down -v # ATTENZIONE: cancella anche il volume, quindi tutti i dati
```

### 4. Migrazioni e superuser

```bash
mise run migrate
uv run python manage.py createsuperuser
```

### 5. Avvia il server

```bash
mise run dev
```

Applicazione su `http://127.0.0.1:8000/`. La debug toolbar di Django è attiva
automaticamente in `config/settings/dev.py` (limitata a `INTERNAL_IPS = ["127.0.0.1"]`).

### Task `mise` disponibili

| Comando | Descrizione |
| --- | --- |
| `mise run dev` | Server di sviluppo (`manage.py runserver`) |
| `mise run migrate` | Applica le migrazioni |
| `mise run makemigrations` | Genera le migrazioni |
| `mise run shell` | Shell Django (`manage.py shell`) |
| `mise run test` | Suite di test (`pytest`, richiede PostgreSQL attivo) |
| `mise run lint` | ruff + black --check + mypy |
| `mise run format` | ruff --fix + black |
| `mise run db-up` / `mise run db-down` | Avvia/ferma PostgreSQL in Docker |
| `mise run mailpit-up` / `mise run mailpit-down` | Avvia/ferma Mailpit in Docker (opzionale) |

### Mailpit (opzionale): leggere le email senza inviarle davvero

Alternativa a `EMAIL_PROVIDER=console` quando serve un'interfaccia web invece del
terminale/file di log, o per verificare che un'email costruita da `TemplateEmail` (M8)
si veda correttamente come la vedrebbe un client di posta reale.

```bash
mise run mailpit-up     # equivalente a: docker compose up -d mailpit
```

Poi in `.env`:

```bash
EMAIL_PROVIDER=smtp
EMAIL_HOST=localhost
EMAIL_PORT=1025
EMAIL_USE_TLS=False
EMAIL_USE_SSL=False
```

Le email inviate dall'app si leggono su `http://localhost:8025`, mai consegnate
davvero. `mise run mailpit-down` ferma il container (i messaggi in memoria si perdono,
Mailpit non li persiste su disco per default). Dettagli in
[`docs/email/sviluppo-e-test.md`](email/sviluppo-e-test.md).

### Reset completo del database di sviluppo

```bash
mise run db-down
docker compose down -v   # rimuove anche il volume postgres_data
mise run db-up
mise run migrate
```

### Eseguire i test

I test richiedono PostgreSQL attivo (`mise run db-up`), non un database separato: pytest
crea e distrugge un database di test a ogni esecuzione.

```bash
mise run test
```

I test che toccano il report PDF (WeasyPrint) richiedono le librerie native
Pango/Cairo/GObject nel percorso di link dinamico. Su macOS/Homebrew, se non sono nel
percorso di default:

```bash
DYLD_LIBRARY_PATH=/opt/homebrew/lib mise run test
```

In Docker (sia in CI sia in produzione) non serve: `docker/Dockerfile` installa quelle
librerie di sistema e il percorso è già quello standard.

---

## Produzione

In produzione **tutto gira in Docker tranne, facoltativamente, il reverse proxy**:
PostgreSQL, l'applicazione (Gunicorn) e — solo con l'opzione `nginx-docker` — anche
nginx.

### Requisiti del server

- Docker Engine + plugin Compose.
- Un dominio che punta al server (per Catello: `segreteria.agescihirpinia.it`, con
  `catello.agescihirpinia.it` come alias).
- Directory sul filesystem host per i dati persistenti dell'applicazione:

  ```bash
  sudo mkdir -p /srv/segreteriahirpinia/{static,media,log}
  ```

  `compose.prod.yaml` monta questi percorsi come bind mount nel container; se non
  esistono, Docker li crea automaticamente al primo avvio ma di proprietà di `root`
  (il container gira come `root`, quindi funziona comunque) — crearli prima è solo più
  chiaro da amministrare.

### 1. Clona il repository sul server

```bash
git clone https://github.com/AGESCI-Campania/segreteria-hirpinia.git /opt/segreteriahirpinia
cd /opt/segreteriahirpinia
```

(o il percorso che si preferisce: nessuno script assume una posizione fissa).

### 2. Configura `.env` di produzione

```bash
cp .env.example .env
```

Variabili **da cambiare rispetto al default di sviluppo** prima di avviare qualunque
container:

| Variabile | Valore atteso in produzione |
| --- | --- |
| `SECRET_KEY` | Stringa casuale lunga, generata una tantum, mai riusata da sviluppo (`python -c "import secrets; print(secrets.token_urlsafe(50))"`) |
| `DEBUG` | `False` — in realtà ignorato: `config/settings/prod.py` forza `DEBUG = False` a prescindere da questa variabile, ma è comunque buona norma allinearla |
| `ALLOWED_HOSTS` | I domini reali, es. `segreteria.agescihirpinia.it,catello.agescihirpinia.it` |
| `CSRF_TRUSTED_ORIGINS` | Gli stessi domini con schema, es. `https://segreteria.agescihirpinia.it,https://catello.agescihirpinia.it` |
| `POSTGRES_PASSWORD` | Password reale, non `cambiami` |
| `POSTGRES_HOST` | **Non serve impostarlo**: `compose.prod.yaml` lo forza a `db` (il nome del servizio PostgreSQL nella rete Docker interna), sovrascrivendo qualunque valore in `.env` |
| `DJANGO_SETTINGS_MODULE` | **Non serve impostarlo**: `compose.prod.yaml` lo forza a `config.settings.prod` allo stesso modo |
| `EMAIL_PROVIDER` e le variabili del provider scelto | Vedi [`docs/email/README.md`](email/README.md) — `console`/`locmem` **non si avviano proprio**: `config/settings/prod.py` solleva `ImproperlyConfigured` all'avvio del container se sono impostati (non solo raccomandato, imposto) |
| `MANUALI_ASSEMBLEA_URL` | Facoltativa: indirizzo dei manuali dell'assemblea nelle email di nomina. Se assente vale `https://segreteria-hirpinia.readthedocs.io/it/stable/assemblea/` (Read the Docs, ultima release). |
| `SITE_URL` | `https://segreteria.agescihirpinia.it` — **non presente in `.env.example`**, va aggiunta a mano: usata per costruire i link assoluti nelle email (attivazione, recupero OTP). Se assente, `config/settings/base.py` la fa cadere su `http://localhost:8000`, che produce link rotti nelle email reali. |

Variabili opzionali, lette solo da `config/settings/prod.py` o dall'entrypoint, anch'esse
assenti da `.env.example` (aggiungerle solo se serve cambiare il default):

| Variabile | Default | Effetto |
| --- | --- | --- |
| `DJANGO_SECURE_SSL_REDIRECT` | `False` | Redirect forzato HTTP→HTTPS. **Attivare solo dopo** aver messo un reverse proxy TLS reale davanti all'app: altrimenti l'health check e ogni accesso diretto vanno in loop di redirect |
| `DJANGO_SESSION_COOKIE_SECURE` | `False` | Cookie di sessione solo su HTTPS — stessa avvertenza |
| `DJANGO_CSRF_COOKIE_SECURE` | `False` | Cookie CSRF solo su HTTPS — stessa avvertenza |
| `WEB_PORT` | `8000` | Porta host su cui `compose.prod.yaml` pubblica il servizio `web` (`127.0.0.1:${WEB_PORT}:8000`). Cambiarla solo se la 8000 è già occupata da un'altra applicazione sullo stesso host (es. server condiviso con più progetti): il reverse proxy va allineato alla stessa porta |
| `GUNICORN_WORKERS` | `3` | Numero di worker Gunicorn (`docker/entrypoint.sh`) |
| `GUNICORN_THREADS` | `1` | Thread per worker: con un valore maggiore di 1 Gunicorn usa i worker `gthread`. Per le assemblee con il voto elettronico si consiglia `4` (prova di carico in D-71) |
| `GUNICORN_TIMEOUT` | `120` | Timeout per richiesta, in secondi |
| `EMAIL_MAILPIT_HOST` / `EMAIL_MAILPIT_PORT` | Vuoto / `1025` | Endpoint di un Mailpit interno usato **solo** quando l'interruttore "Invia le email su Mailpit" in Impostazioni è attivo, o per le assemblee di prova «solo Mailpit» — vedi [`docs/email/mailpit-override-produzione.md`](email/mailpit-override-produzione.md) |
| `EMAIL_MAILPIT_API_URL` | Vuoto | API web dello stesso Mailpit sulla rete interna (`http://mailpit:8025`): Catello la legge per mostrare ai gestori le email delle assemblee di prova. Mai esposta |
| `DJANGO_ADMINS` | Vuoto | Destinatari della mail di errore 500 (`AdminEmailHandler` su `django.request`, livello `ERROR`), formato `Nome:email`, più voci separate da virgola (es. `Segreteria:segreteria@zonahirpinia.org,RDZ:rdz@zonahirpinia.org`). Vuoto = nessuna mail di errore inviata. Se "Invia le email su Mailpit" è attivo in Impostazioni, anche questa mail finisce su Mailpit come tutte le altre |
| `CALENDAR_ID`, `CALENDAR_SERVICE_ACCOUNT_JSON` / `CALENDAR_SERVICE_ACCOUNT_FILE` | Vuoto | Copia del Calendario di Zona su Google Calendar — vedi [`docs/calendar/service-account.md`](calendar/service-account.md). `CALENDAR_ID` vuoto = nessuna copia |
| `CALENDAR_EXTRA` | Vuoto | **Build-time**: `calendar` per installare le librerie di Google, usate da Google Calendar e dalle mailing list. Stesso meccanismo di `EMAIL_EXTRA` |
| `GRUPPI_SERVICE_ACCOUNT_JSON` / `GRUPPI_SERVICE_ACCOUNT_FILE` | Vuoto | Account di servizio per le mailing list su Google Workspace — vedi [`docs/mailing-list/google-workspace.md`](mailing-list/google-workspace.md). Serve anche `CALENDAR_EXTRA=calendar`. Vuoto = nessuna lista si può accendere |
| `EMAIL_EXTRA` | Vuoto | **Build-time**, non basta un `restart`/`up -d`: extra `uv` da installare nell'immagine in base a `EMAIL_PROVIDER` (`gmail` per `gmail_service_account`/`gmail_oauth`, `microsoft` per `microsoft_graph`). Vuoto per `console`/`locmem`/`smtp`: un deploy SMTP non deve installare `google-auth`/`msal`. Cambiarlo richiede `docker compose -f compose.prod.yaml up -d --build` |

### 3. Scegli il reverse proxy

```bash
./configure-prod.sh
```

Lo script è **idempotente e non esegue mai comandi con privilegi elevati** (niente
`sudo`/`systemctl`/`apt`): genera solo file di configurazione, mai azioni di sistema.
Richiede che `.env` esista già (fallisce con un messaggio chiaro altrimenti). Propone tre
opzioni:

- **`nginx-docker`** — genera `docker/nginx/catello.conf` e `compose.prod.nginx.yaml`
  (override che aggiunge il servizio `nginx` a `compose.prod.yaml`). Da avviare con:

  ```bash
  docker compose -f compose.prod.yaml -f compose.prod.nginx.yaml up -d
  ```

- **`nginx-host`** — genera `deploy/nginx.conf.example`: un vhost nginx per un host che
  gestisce il reverse proxy **fuori** da Docker. Va copiato manualmente in
  `/etc/nginx/sites-available/`, abilitato, verificato (`nginx -t`) e ricaricato — lo
  script non lo fa, solo genera il file. `compose.prod.yaml` (senza override) espone
  comunque l'app su `127.0.0.1:8000`, pronta per essere raggiunta dal proxy sull'host.

- **`apache-host`** — stesso principio di `nginx-host`, ma genera
  `deploy/apache.conf.example` (richiede `mod_proxy`/`mod_proxy_http` abilitati:
  `a2enmod proxy proxy_http`).

La scelta fatta si salva in `.deploy-config` (non versionato). Per cambiarla:

```bash
./configure-prod.sh --force
# oppure, senza il menu interattivo:
./configure-prod.sh --proxy=nginx-docker --force
```

**Nessuna delle tre opzioni configura TLS**: sono tutte bozze HTTP semplici, da
completare con un certificato reale (es. certbot) prima di un go-live. Solo dopo aver
verificato che HTTPS funziona attivare `DJANGO_SECURE_SSL_REDIRECT` e i cookie `*_SECURE`
in `.env`.

### 4. Costruisci e avvia i container

Con `nginx-docker`:

```bash
docker compose -f compose.prod.yaml -f compose.prod.nginx.yaml up -d --build
```

Con `nginx-host`/`apache-host` (o senza reverse proxy in Docker):

```bash
docker compose -f compose.prod.yaml up -d --build
```

Nessuno dei due comandi avvia Mailpit: è dietro il profilo Compose `mailpit`, va aggiunto
esplicitamente (`docker compose -f compose.prod.yaml up -d mailpit`) solo se si intende
usare l'interruttore "Invia le email su Mailpit" in Impostazioni — vedi
[`docs/email/mailpit-override-produzione.md`](email/mailpit-override-produzione.md).

Al primo avvio, `docker/entrypoint.sh` esegue automaticamente, in quest'ordine:

1. `manage.py migrate --noinput`
2. `manage.py collectstatic --noinput`
3. Avvio di `gunicorn` su `0.0.0.0:8000`, con `GUNICORN_WORKERS`/`GUNICORN_THREADS`/`GUNICORN_TIMEOUT`

Nessuno di questi tre passi va eseguito a mano: succede ad ogni avvio del container,
migrazioni comprese (idempotenti per costruzione).

Lo stesso comando avvia anche `pulizia-sessioni`: un servizio che riusa la stessa
immagine di `web` (nessun build proprio) per eseguire periodicamente
`manage.py clearsessions`, l'unico modo per rimuovere dalla tabella `django_session`
le sessioni scadute — Django non lo fa mai da solo. A differenza di Mailpit non è
dietro un profilo Compose: è manutenzione sempre necessaria, non una funzionalità
opzionale. Verifica dei log:

```bash
docker compose -f compose.prod.yaml logs pulizia-sessioni
```

Stesso comando avvia anche `note-spese-promemoria` (D-63, F7): stesso pattern di
`pulizia-sessioni`, esegue una volta al giorno `manage.py note_spese_promemoria`, che
decide da solo se oggi è un giorno di promemoria (settimanale di norma, giornaliero
negli ultimi 15 giorni prima della chiusura dell'anno associativo) — mai Celery/Redis,
decisione confermata il 2026-09-24 (D-17 in CLAUDE.md resta valido). Verifica dei log:

```bash
docker compose -f compose.prod.yaml logs note-spese-promemoria
```

Stesso comando avvia anche `note-spese-report-gestori` (D-64, F7): stesso pattern, ma
un loop ogni 5 minuti invece che una volta al giorno, perché va rispettato un orario di
invio configurato da interfaccia (Impostazioni → Nota spese) — `manage.py
note_spese_report_gestori` si protegge da solo contro i doppi invii nello stesso giorno.
Verifica dei log:

```bash
docker compose -f compose.prod.yaml logs note-spese-report-gestori
```

Stesso comando avvia anche `note-spese-drive-riconcilia` (D-59, F9): loop ogni 10
minuti, esegue `manage.py note_spese_drive_riconcilia` — mette in coda e ritenta le
copie su Google Drive dei giustificativi/PDF alla liquidazione. **No-op finché
`DRIVE_SHARED_DRIVE_ID`/`DRIVE_FOLDER_ID` non sono configurati** (il Drive condiviso
va creato a mano, vedi [`docs/drive/service-account.md`](drive/service-account.md)):
il container gira comunque, senza fare nulla. Con la replica attiva serve anche
l'extra `drive` nell'immagine (`DRIVE_EXTRA=drive` in `.env`, stesso meccanismo di
`EMAIL_EXTRA`). Verifica dei log:

```bash
docker compose -f compose.prod.yaml logs note-spese-drive-riconcilia
```

Stesso comando avvia anche `pattuglie-periodico` (D-72): ogni ora esegue `manage.py
pattuglie_periodico`, che aggiorna i componenti di pattuglie e Consiglio, chiude i ruoli
delle nomine finite, invia i promemoria delle riunioni (fra le 8 e le 20) e le email
rimaste in coda, riprova la copia su Google Calendar e aggiorna le mailing list. **Senza questo servizio i
promemoria non partono.** Finché il modulo è spento in Impostazioni (è così in una nuova
installazione) il comando non fa nulla. Ogni passo è idempotente: si può lanciare anche a mano. Verifica
dei log:

```bash
docker compose -f compose.prod.yaml logs pattuglie-periodico
```

I servizi periodici aspettano che `web` abbia applicato le migrazioni: nei log si legge «In attesa
delle migrazioni». Se il messaggio non smette, guardare i log di `web`.

### 5. Passi manuali del primo deploy

Due operazioni **non** sono nell'entrypoint perché non idempotenti o perché richiedono
interazione, e vanno eseguite una sola volta a mano dopo il primo `up -d`:

```bash
# Tabella della cache (backend "db" in produzione): fallisce se rieseguita, per
# questo NON è nell'entrypoint — altrimenti romperebbe ogni riavvio successivo.
docker compose -f compose.prod.yaml exec web python manage.py createcachetable

# Primo account amministratore
docker compose -f compose.prod.yaml exec web python manage.py createsuperuser
```

### 6. Verifica

```bash
docker compose -f compose.prod.yaml ps        # tutti i servizi "healthy"/"running"
docker compose -f compose.prod.yaml logs -f web
curl -I http://127.0.0.1:8000/                # dall'host, se non c'è ancora un proxy davanti
```

---

## Operazioni ricorrenti in produzione

### Redeploy di una nuova versione

```bash
cd /opt/segreteriahirpinia
git pull
docker compose -f compose.prod.yaml up -d --build
```

Non serve fermare i container prima (`up -d --build` ricostruisce l'immagine e
ricrea `web` e `pulizia-sessioni`, che la riusano; `db` resta invariato) né rieseguire i
passi manuali del punto 5: sono one-shot, non per-versione. Le migrazioni della nuova
versione partono da sole nell'entrypoint.

### Backup e restore di PostgreSQL

**Ogni notte**: `scripts/backup_db.sh`, da cron dell'utente che gestisce Docker. Salva database e
allegati in `~/backup-catello/notturni`, rilegge i file e solo dopo elimina i più vecchi, tenendone
14 (`BACKUP_DA_TENERE`). Con un'urna aperta salta la notte: la copia conserverebbe l'ordine delle
schede (D-71).

```cron
30 3 * * * /opt/segreteriahirpinia/scripts/backup_db.sh
```

Se fallisce non elimina nulla e avvisa per email l'indirizzo scritto sul server in
`~/.config/catello-backup.conf` (`BACKUP_AVVISA=nome@example.org`). L'avviso usa la posta della
piattaforma: non parte se `web` è fermo, e con Mailpit acceso finisce lì.

**Copia fuori dal server**: `scripts/backup_copia.sh <host ssh>` gira su un altro computer e viene a
prendersi i file, così il server non ha modo di entrarvi. Ne tiene 30 (`BACKUP_COPIA_DA_TENERE`) in
`~/backup-catello-server`. Se da due giorni non trova backup nuovi fa partire l'avviso; se è la copia
a fermarsi da tre giorni, avvisa il server. Copie e originali contengono dati personali: cartelle
leggibili solo dal proprietario, mai in git.

```bash
# Backup a mano
docker compose -f compose.prod.yaml exec -T db \
  sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > catello_$(date +%F).dump

# Restore, prima in un database di prova
docker compose -f compose.prod.yaml exec -T db sh -c 'createdb -U "$POSTGRES_USER" prova' < /dev/null
docker compose -f compose.prod.yaml exec -T db \
  sh -c 'pg_restore -U "$POSTGRES_USER" -d prova --exit-on-error' < catello-20261230-033000.dump

# Allegati
tar -C /srv/segreteriahirpinia/media -xzf catello-20261230-033000-allegati.tar.gz
```

I dati di PostgreSQL vivono nel volume Docker `postgres_data`, non in un bind mount: un
`docker compose down` (senza `-v`) non li tocca; solo `-v` li cancella. Non eseguire mai
`docker compose down -v` in produzione senza un backup verificato.

### Log

```bash
docker compose -f compose.prod.yaml logs -f web      # stdout/stderr del container
tail -f /srv/segreteriahirpinia/log/catello.log                  # log applicativo su file (rotazione automatica, 5×10MB)
```

Tutti i log dell'applicazione finiscono nella stessa directory `log/` (`BASE_DIR/log`
nel container, montata su `/srv/segreteriahirpinia/log` sull'host): oltre a `catello.log`, anche
`email-console.log` — il file scritto dal backend email `console` — condivide questo
percorso. In produzione non lo si vedrà mai comparire: `config/settings/prod.py`
impedisce l'avvio del container se `EMAIL_PROVIDER` è `console` o `locmem` (vedi la
tabella delle variabili sopra), quindi quel backend non gira mai in un container di
produzione. `email-console.log` compare solo in sviluppo, dove l'app gira sull'host e
scrive in `log/` alla radice del repository — già escluso da `.gitignore` (`*.log` e
`/log/`), non va mai versionato.

### Riavvio / arresto

```bash
docker compose -f compose.prod.yaml restart web   # riavvia il processo, NON rilegge .env
docker compose -f compose.prod.yaml up -d          # ricrea i container con .env aggiornato
docker compose -f compose.prod.yaml down           # ferma tutto, il volume postgres_data resta
```

**`restart` non rilegge `env_file`**: riavvia lo stesso container con l'ambiente con cui
era stato creato, non quello attuale di `.env`. Dopo una modifica a `.env` serve `up -d`
(ricrea solo i servizi il cui `env_file` risulta cambiato, senza toccare i volumi):
verificato direttamente in produzione attivando `DJANGO_SECURE_SSL_REDIRECT` e i cookie
`*_SECURE`, dove un `restart` non aveva alcun effetto sulle variabili nel processo.

### Avvio automatico al riavvio del sistema (systemd)

Il `restart: unless-stopped` di ogni servizio in `compose.prod.yaml` fa già ripartire i
container quando il demone Docker si riavvia (e `docker.service` è abilitato di
default). Il file [`deploy/segreteriahirpinia.service`](../deploy/segreteriahirpinia.service)
aggiunge sopra un'interfaccia `systemctl` uniforme — stesso pattern già in uso sullo
stesso host di produzione per altri progetti (`plancia.service`,
`dashboard-zona.service`):

```bash
sudo cp deploy/segreteriahirpinia.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now segreteriahirpinia
```

```bash
sudo systemctl start|stop|restart|reload segreteriahirpinia
sudo systemctl status segreteriahirpinia
sudo journalctl -u segreteriahirpinia -f
```

`reload` esegue `up -d` (non un vero e proprio segnale di reload dei singoli processi):
è il modo corretto per applicare un `.env` cambiato, per lo stesso motivo spiegato sopra
su `restart`. `stop`/`start` mappano su `down`/`up -d --no-build` — nessun build
implicito: un redeploy con codice nuovo resta un passo esplicito (vedi sotto).

---

## Risoluzione problemi comuni

| Sintomo | Causa probabile |
| --- | --- |
| `docker compose` non trovato / `docker-compose: command not found` | Serve il plugin Compose v2 (`docker compose`), non il binario standalone `docker-compose` v1 |
| `mise run db-up` fallisce con la porta 5432 occupata | Un altro PostgreSQL (locale o un'altra istanza Docker) sta già ascoltando su 5432; fermalo o cambia la porta esposta in `compose.yaml` |
| L'app in produzione risponde ma reindirizza in loop su HTTPS | `DJANGO_SECURE_SSL_REDIRECT=True` senza un reverse proxy TLS reale davanti: disattivarlo finché TLS non è configurato |
| Il container `web` non parte, log con `ImproperlyConfigured: EMAIL_PROVIDER=...` | `EMAIL_PROVIDER` è ancora su `console`/`locmem` in `.env`: bloccato di proposito da `config/settings/prod.py`, impostare un provider reale — vedi [`docs/email/README.md`](email/README.md) |
| Le email non partono in produzione (container avviato) | Librerie `gmail`/`microsoft` mancanti nell'immagine, o credenziali del provider errate — vedi [`docs/email/README.md`](email/README.md) |
| `createcachetable` fallisce con "la tabella esiste già" | È già stato eseguito: comando non idempotente per natura, va lanciato una sola volta per installazione, non ad ogni deploy |
| I file statici non si vedono (404 su `/static/...`) dietro `nginx-docker` | `docker/nginx/catello.conf` punta a `/srv/segreteriahirpinia/static/`: verificare che la directory sul host esista e coincida con il volume montato in `compose.prod.yaml` |
| I test locali su macOS falliscono sul rendering PDF | Librerie WeasyPrint (Pango/Cairo) non nel percorso di link dinamico di Homebrew: eseguire con `DYLD_LIBRARY_PATH=/opt/homebrew/lib`, non serve in Docker/CI |
