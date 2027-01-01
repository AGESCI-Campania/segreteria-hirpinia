"""Settings condivisi da dev, test e prod.

Ogni valore che dipende dall'ambiente si legge da variabile d'ambiente qui, una sola
volta: dev/test/prod differiscono solo per i *valori* (locali in ``.env``, iniettati da
CI, o passati dal container), non per la struttura.
"""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

from apps.core.email import DEFAULT_PROVIDER, configurazione_mailer

BASE_DIR = Path(__file__).resolve().parent.parent.parent

load_dotenv(BASE_DIR / ".env")


def _env_list(name: str) -> list[str]:
    return [v.strip() for v in os.environ.get(name, "").split(",") if v.strip()]


def _env_bool(name: str, default: bool = False) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


SECRET_KEY = os.environ["SECRET_KEY"]

ALLOWED_HOSTS = _env_list("ALLOWED_HOSTS")
CSRF_TRUSTED_ORIGINS = _env_list("CSRF_TRUSTED_ORIGINS")

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("POSTGRES_DB", "catello"),
        "USER": os.environ.get("POSTGRES_USER", "catello"),
        "PASSWORD": os.environ.get("POSTGRES_PASSWORD", ""),
        "HOST": os.environ.get("POSTGRES_HOST", "localhost"),
        "PORT": os.environ.get("POSTGRES_PORT", "5432"),
    }
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

AUTH_USER_MODEL = "accounts.Utente"

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Issue #10: mfa/webauthn/authenticator_list.html usa {% load humanize %}
    # (naturaltime sulla data di creazione/ultimo uso della passkey).
    "django.contrib.humanize",
    # Terze parti
    # agesci_theme PRIMA di allauth: i suoi override dei template allauth
    # sono trovati via APP_DIRS in ordine di INSTALLED_APPS, e vincono solo
    # se il tema è elencato prima delle app allauth (altrimenti i template
    # di default, non stilizzati, di allauth vengono trovati per primi).
    "agesci_theme",
    "django_bootstrap_icons",
    "allauth",
    "allauth.account",
    "allauth.mfa",
    # Solo per il model UserSession (issue #9): niente decodifica manuale di
    # django_session, il popolamento è automatico (segnale user_logged_in).
    # Le view/URL applicative sono nostre (apps/accounts/sessioni.py e
    # views.py), non quelle di default del pacchetto.
    "allauth.usersessions",
    "auditlog",
    "hijack",
    "axes",
    # App locali
    "apps.core",
    "apps.organizzazione",
    "apps.accounts",
    "apps.anagrafica",
    "apps.contributi",
    "apps.note_spese",
    "apps.assemblee",
    "apps.voto",
    "apps.pattuglie",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # Subito dopo l'autenticazione: permessi e registro dipendono dal ruolo in
    # uso (D-73).
    "apps.accounts.middleware.RuoloInUsoMiddleware",
    "allauth.account.middleware.AccountMiddleware",
    "allauth.usersessions.middleware.UserSessionsMiddleware",
    "apps.accounts.middleware.MFAEnforcementMiddleware",
    "apps.accounts.middleware.StatoUtenteMiddleware",
    "apps.accounts.audit.CatelloAuditlogMiddleware",
    "hijack.middleware.HijackUserMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "apps.core.middleware.CaratteriNulliMiddleware",
    "apps.pattuglie.middleware.ModuloPattuglieMiddleware",
    "apps.core.middleware.ModuliSpentiMiddleware",
    # Dopo MessageMiddleware: usa messages.info() per avvisare l'utente
    # disconnesso, quindi richiede request._messages già inizializzato.
    "apps.accounts.middleware.SessionInactivityMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "axes.middleware.AxesMiddleware",
]

AUTHENTICATION_BACKENDS = [
    "axes.backends.AxesStandaloneBackend",
    "django.contrib.auth.backends.ModelBackend",
    "allauth.account.auth_backends.AuthenticationBackend",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "agesci_theme.context_processors.agesci_theme",
                "apps.core.context_processors.tema_branca",
                "apps.core.context_processors.aggiornamento",
                "apps.core.context_processors.menu_principale",
                "apps.core.context_processors.breadcrumb",
            ],
        },
    },
]

FORM_RENDERER = "agesci_theme.forms.AgesciFormRenderer"

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

LANGUAGE_CODE = "it-it"
TIME_ZONE = "Europe/Rome"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = Path(os.environ.get("STATIC_ROOT", BASE_DIR / "staticfiles"))
STATICFILES_DIRS = [BASE_DIR / "static"]

# django-bootstrap-icons (extra [icons] del tema): cache locale delle icone
# SVG scaricate, per non richiederle ad ogni render.
BS_ICONS_CACHE = BASE_DIR / ".bs-icons-cache"

MEDIA_URL = "/media/"
MEDIA_ROOT = Path(os.environ.get("MEDIA_ROOT", BASE_DIR / "media"))

# D-59 (Nota Spese): storage "primario" configurabile via django-storages —
# oggi resta il filesystem locale (`Allegato.file` in apps/note_spese/models.py
# usa questo alias, mai lo storage "default" del progetto), ma il backend è
# sostituibile con una sola variabile d'ambiente, senza toccare il codice. La
# replica su Google Drive (D-59) è un compito distinto (task Celery che copia
# i file, non questo storage) e resta fuori scopo finché non si arriva a F9.
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    "note_spese_allegati": {
        "BACKEND": os.environ.get(
            "NOTA_SPESE_ALLEGATI_STORAGE_BACKEND",
            "django.core.files.storage.FileSystemStorage",
        )
    },
}

# ─── Email (§ 8 del documento di progettazione) ────────────────────────────────
EMAIL_PROVIDER = os.environ.get("EMAIL_PROVIDER", DEFAULT_PROVIDER)
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "")

if _env_bool("EMAIL_USE_TLS") and _env_bool("EMAIL_USE_SSL"):
    raise ImproperlyConfigured("EMAIL_USE_TLS e EMAIL_USE_SSL non possono essere entrambi attivi.")

# Django 6.1: il trasporto si configura con MAILERS, e con MAILERS definito le
# vecchie impostazioni EMAIL_BACKEND/EMAIL_HOST/EMAIL_PORT/EMAIL_TIMEOUT… sono
# vietate (ImproperlyConfigured all'avvio). Le variabili d'ambiente mantengono
# i nomi di prima: qui diventano le OPTIONS del mailer "default", filtrate per
# provider da configurazione_mailer() (apps/core/email/__init__.py).
MAILERS = {
    "default": configurazione_mailer(
        EMAIL_PROVIDER,
        {
            "host": os.environ.get("EMAIL_HOST", ""),
            "port": int(os.environ.get("EMAIL_PORT", "587")),
            "username": os.environ.get("EMAIL_HOST_USER", ""),
            "password": os.environ.get("EMAIL_HOST_PASSWORD", ""),
            "use_tls": _env_bool("EMAIL_USE_TLS", default=True),
            "use_ssl": _env_bool("EMAIL_USE_SSL", default=False),
            "timeout": int(os.environ.get("EMAIL_TIMEOUT", "20")),
        },
    )
}

# Endpoint di un Mailpit raggiungibile solo dal container, usato esclusivamente
# da apps.core.email.override.MailpitOverridableBackend (solo
# config.settings.prod, vedi docs/email/mailpit-override-produzione.md). Non è
# un provider selezionabile con EMAIL_PROVIDER: l'interruttore è un campo di
# ImpostazioniPiattaforma, letto a ogni invio, non una scelta fatta all'avvio.
EMAIL_MAILPIT_HOST = os.environ.get("EMAIL_MAILPIT_HOST", "")
EMAIL_MAILPIT_PORT = int(os.environ.get("EMAIL_MAILPIT_PORT", "1025"))
# Indirizzo dell'API web dello stesso Mailpit sulla rete interna (es.
# http://mailpit:8025), letta solo da apps/core/email/mailpit_api.py per
# mostrare ai gestori le email delle assemblee di prova «solo Mailpit»
# (docs/plan_preparazione_assemblea.md, D28). Mai esposta pubblicamente.
EMAIL_MAILPIT_API_URL = os.environ.get("EMAIL_MAILPIT_API_URL", "")

# --- Google Calendar della Zona (D-72) ---------------------------------------
# Vedi docs/calendar/service-account.md. CALENDAR_ID vuoto = nessuna copia.
CALENDAR_ID = os.environ.get("CALENDAR_ID", "")
CALENDAR_SERVICE_ACCOUNT_JSON = os.environ.get("CALENDAR_SERVICE_ACCOUNT_JSON", "")
CALENDAR_SERVICE_ACCOUNT_FILE = os.environ.get("CALENDAR_SERVICE_ACCOUNT_FILE", "")

# --- Gruppi Google delle mailing list (D-74) ----------------------------------
# Vedi docs/mailing-list/google-workspace.md. Senza chiave nessuna lista si può
# accendere. Variabili proprie, senza ripiego sulle altre chiavi: sviluppo e test
# non le hanno mai, così non toccano i gruppi veri.
GRUPPI_SERVICE_ACCOUNT_JSON = os.environ.get("GRUPPI_SERVICE_ACCOUNT_JSON", "")
GRUPPI_SERVICE_ACCOUNT_FILE = os.environ.get("GRUPPI_SERVICE_ACCOUNT_FILE", "")

# Gli invii del modulo Pattuglie partono in un thread, per non far attendere la
# pagina (apps.pattuglie.avvisi_email, apps.pattuglie.mailing_list,
# apps.accounts.registrazione_capo).
EMAIL_IN_THREAD = True

# --- gmail_service_account / gmail_oauth (apps.core.email.gmail) -------------
# Vedi docs/email/gmail-service-account.md e docs/email/gmail-oauth.md.
GMAIL_SERVICE_ACCOUNT_JSON = os.environ.get("GMAIL_SERVICE_ACCOUNT_JSON", "")
GMAIL_SERVICE_ACCOUNT_FILE = os.environ.get("GMAIL_SERVICE_ACCOUNT_FILE", "")
GMAIL_MITTENTE = os.environ.get("GMAIL_MITTENTE", "")
GMAIL_CLIENT_ID = os.environ.get("GMAIL_CLIENT_ID", "")
GMAIL_CLIENT_SECRET = os.environ.get("GMAIL_CLIENT_SECRET", "")
GMAIL_REFRESH_TOKEN = os.environ.get("GMAIL_REFRESH_TOKEN", "")

# --- Replica su Google Drive dei giustificativi/PDF (D-59, F9) --------------
# Vedi docs/drive/service-account.md. Stesso pattern del service account
# Gmail sopra, ma con lo scope Drive. DRIVE_SHARED_DRIVE_ID/DRIVE_FOLDER_ID
# vuoti = replica disattivata (apps.note_spese.drive::replica_configurata()):
# condizione attesa finché il Drive condiviso non è configurato (V-8).
DRIVE_SERVICE_ACCOUNT_JSON = os.environ.get("DRIVE_SERVICE_ACCOUNT_JSON", "")
DRIVE_SERVICE_ACCOUNT_FILE = os.environ.get("DRIVE_SERVICE_ACCOUNT_FILE", "")
DRIVE_SHARED_DRIVE_ID = os.environ.get("DRIVE_SHARED_DRIVE_ID", "")
DRIVE_FOLDER_ID = os.environ.get("DRIVE_FOLDER_ID", "")

# ─── Parametri applicativi, usati a partire da M1+ ─────────────────────────────
DOMINI_RUOLI_EFFETTIVI = _env_list("DOMINI_RUOLI_EFFETTIVI")
EMAIL_SEGRETERIA = os.environ.get("EMAIL_SEGRETERIA", "")
CAUSALE_BONIFICO_DEFAULT = os.environ.get(
    "CAUSALE_BONIFICO_DEFAULT", "Contributo FoCa {anno} - AGESCI Zona Hirpinia"
)

# ─── Autenticazione (D-05, D-20, D-26, D-27) ───────────────────────────────────
ACCOUNT_LOGIN_METHODS = {"email"}
ACCOUNT_SIGNUP_FIELDS = ["email*", "password1*", "password2*"]
ACCOUNT_EMAIL_VERIFICATION = "mandatory"
ACCOUNT_UNIQUE_EMAIL = True
ACCOUNT_ADAPTER = "apps.accounts.adapters.CatelloAccountAdapter"
ACCOUNT_USER_MODEL_USERNAME_FIELD = "username"

MFA_ADAPTER = "apps.accounts.adapters.CatelloMFAAdapter"
MFA_SUPPORTED_TYPES = ["totp", "webauthn", "recovery_codes"]
# Issue #10: login diretto con passkey, senza password. Richiede un contesto
# sicuro (HTTPS) lato browser: nessun impatto sui default TLS del reverse
# proxy in prod.py, che restano una configurazione separata.
MFA_PASSKEY_LOGIN_ENABLED = True

# Issue #9: senza tracciamento, "ultima attività" coinciderebbe sempre con
# "accesso effettuato il", rendendo la pagina sessioni poco utile.
USERSESSIONS_TRACK_ACTIVITY = True

AXES_FAILURE_LIMIT = 5
AXES_COOLOFF_TIME = 1  # ore
AXES_LOCKOUT_PARAMETERS = ["username", "ip_address"]
AXES_RESET_COOL_OFF_ON_FAILURE = False

HIJACK_PERMISSION_CHECK = "apps.accounts.permessi.puo_impersonare"
HIJACK_LOGIN_REDIRECT_URL = "/"
HIJACK_LOGOUT_REDIRECT_URL = "/"

# Banner di impersonificazione (`position: sticky`) come primo elemento del
# `<body>`, prima dell'header del tema: inserito subito prima di `</body>`
# (default del pacchetto) finirebbe dopo l'area scorrevole `.ag-scroll-area`
# e resterebbe invisibile nel layout a viewport fisso del tema (>= 1024px).
# Hijack inserisce prima dell'ULTIMA occorrenza: `<header>` compare una sola
# volta, in agesci_theme/base.html.
HIJACK_INSERT_BEFORE = "<header>"

LOGIN_URL = "account_login"
LOGIN_REDIRECT_URL = "core:home"
LOGOUT_REDIRECT_URL = "core:home"

# D-05 impone la MFA per ADMIN/SEGRETERIA; D-20 la estende esplicitamente a RDZ
# all'attivazione dell'account: non e' una deviazione, e' la sintesi delle due
# decisioni.
RUOLI_MFA_OBBLIGATORIA = {"ADMIN", "SEGRETERIA", "RDZ"}

# Issue #10: per ADMIN/SEGRETERIA una passkey (WebAuthn) soddisfa da sola
# l'obbligo MFA, in sostituzione del TOTP. RDZ e' un incarico di funzione (non
# personale come gli altri due) e resta vincolato al solo TOTP anche quando lo
# stesso utente ha anche ADMIN/SEGRETERIA diretti: se l'utente ha uno di questi
# due ruoli, quello vince comunque (si veda apps.accounts.mfa.tipi_mfa_accettati).
RUOLI_MFA_ACCETTA_PASSKEY = {"ADMIN", "SEGRETERIA"}

# D-35 (Nota Spese): gli RdZ sono account funzionali distinti per genere (uno
# alla volta per casella, mai condivisi). Il genere si determina per email
# esatta, non per prefisso, così un cambio di dominio richiede solo di
# aggiornare queste due variabili, non il codice.
NOTA_SPESE_RDZ_EMAIL_MASCHILE = os.environ.get(
    "NOTA_SPESE_RDZ_EMAIL_MASCHILE", "rzm.zonahirpinia@campania.agesci.it"
)
NOTA_SPESE_RDZ_EMAIL_FEMMINILE = os.environ.get(
    "NOTA_SPESE_RDZ_EMAIL_FEMMINILE", "rzf.zonahirpinia@campania.agesci.it"
)

# D-55 (Nota Spese): backend di routing per il calcolo del rimborso
# chilometrico, dietro un'astrazione (apps.note_spese.routing) — non un
# provider selezionabile allo stesso modo di EMAIL_PROVIDER perché oggi
# esiste solo un'implementazione (confermata da Andrea), ma il nome resta
# comunque una variabile per non legare il codice a un solo backend.
NOTA_SPESE_ROUTING_BACKEND = os.environ.get("NOTA_SPESE_ROUTING_BACKEND", "openrouteservice")
NOTA_SPESE_OPENROUTESERVICE_API_KEY = os.environ.get("NOTA_SPESE_OPENROUTESERVICE_API_KEY", "")

# D-26: numero massimo di deleghe attive per uno stesso ruolo.
MAX_DELEGHE_ATTIVE_PER_RUOLO = 3

# Usato per costruire link assoluti nelle email (attivazione, recupero OTP):
# niente framework Sites, un solo valore letto dall'ambiente.
SITE_URL = os.environ.get("SITE_URL", "http://localhost:8000")

# Manuali dell'assemblea su Read the Docs, versione stable (ultima release):
# i link nelle email di nomina (apps/assemblee/nomina.py).
MANUALI_ASSEMBLEA_URL = os.environ.get(
    "MANUALI_ASSEMBLEA_URL",
    "https://segreteria-hirpinia.readthedocs.io/it/stable/assemblea/",
)

# ─── Tema (D-15) ────────────────────────────────────────────────────────────────
AGESCI_THEME_BRANCA = "capi"
AGESCI_THEME_NOME = "Zona Hirpinia"
AGESCI_THEME_LOGO_NAVBAR = "agesci_theme/img/zone/CAMPANIA_HIRPINIA.png"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": "WARNING",
    },
    "loggers": {
        "django": {
            "handlers": ["console"],
            "level": "WARNING",
            "propagate": False,
        },
        "apps": {
            "handlers": ["console"],
            "level": "INFO",
            "propagate": False,
        },
    },
}
