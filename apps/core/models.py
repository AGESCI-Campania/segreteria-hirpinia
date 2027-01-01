"""Configurazione di piattaforma (A-5): modello singleton, pattern minimale
senza libreria esterna — `pk` fisso a 1, `corrente()` come unico punto di
accesso. Solo `causale_bonifico_default` per ora: gli altri campi descritti
nel documento di progettazione (`tetto_partecipazione_default`,
`email_segreteria`, `manutenzione`) non hanno ancora nessuna funzionalità
collegata in nessuna milestone del piano — verranno aggiunti quando servirà
davvero, non prima (CLAUDE.md: niente implementazioni a metà)."""

from __future__ import annotations

import re

from django.conf import settings
from django.core.validators import (
    MaxValueValidator,
    MinValueValidator,
    validate_domain_name,
)
from django.db import models

from .tema import SCELTE_BRANCA_TEMA


def elenco_indirizzi(testo: str) -> list[str]:
    """Gli indirizzi scritti uno per riga, o separati da virgole: minuscoli, senza doppi."""
    return list(dict.fromkeys(filter(None, re.split(r"[\s,;]+", testo.lower()))))


class CodiceTemplateEmail(models.TextChoices):
    """Chiave stabile per ciascuno dei flussi di invio esistenti (M8, F7 per
    i codici `NOTA_SPESE_*`): corrisponde 1:1 ai punti di invio in
    `apps/accounts/inviti.py`, `apps/accounts/deleghe.py`,
    `apps/accounts/signals.py`, `apps/anagrafica/incarichi.py`,
    `apps/note_spese/transizioni.py`, `apps/note_spese/promemoria.py`,
    `apps/note_spese/report_gestori.py`, `apps/contributi/avvisi_email.py`,
    `apps/voto/codici.py`,
    `apps/assemblee/nomina.py`, `apps/pattuglie/avvisi_email.py`,
    `apps/pattuglie/mailing_list.py`. Vocabolario chiuso: nessun valore
    va aggiunto senza collegarlo a un vero punto di invio."""

    INVITO_ATTIVAZIONE = "invito_attivazione", "Invito di attivazione"
    FINE_IMPERSONIFICAZIONE = "fine_impersonificazione", "Fine impersonificazione"
    DELEGA_CREATA = "delega_creata", "Delega creata"
    DELEGA_REVOCATA = "delega_revocata", "Delega revocata"
    INCARICO_ASSEGNATO = "incarico_assegnato", "Incarico assegnato"
    INCARICO_CESSATO = "incarico_cessato", "Incarico cessato"
    NOTA_SPESE_RILIEVO = "nota_spese_rilievo", "Nota spese — rilievo"
    NOTA_SPESE_APPROVATA = "nota_spese_approvata", "Nota spese — approvata"
    NOTA_SPESE_RESPINTA = "nota_spese_respinta", "Nota spese — respinta"
    NOTA_SPESE_LIQUIDATA = "nota_spese_liquidata", "Nota spese — liquidata"
    NOTA_SPESE_PROMEMORIA = "nota_spese_promemoria", "Nota spese — promemoria"
    NOTA_SPESE_REPORT_GESTORI = "nota_spese_report_gestori", "Nota spese — report gestori"
    CONTRIBUTO_DOCUMENTI = "contributo_documenti", "Contributo Fo.Ca. — documenti richiesti"
    CONTRIBUTO_RESPINTA = "contributo_respinta", "Contributo Fo.Ca. — partecipazione respinta"
    CODICE_VOTO = "codice_voto", "Assemblea — codice di voto"
    NOMINA_ASSEMBLEA = "nomina_assemblea", "Assemblea — nomina"
    PATTUGLIE_CONVOCAZIONE = "pattuglie_convocazione", "Organi di Zona — convocazione"
    PATTUGLIE_PROMEMORIA = "pattuglie_promemoria", "Organi di Zona — promemoria"
    PATTUGLIE_VERBALE = "pattuglie_verbale", "Organi di Zona — verbale pubblicato"
    PATTUGLIE_MAILING_LIST = (
        "pattuglie_mailing_list",
        "Organi di Zona — mailing list ferma",
    )


class TemplateEmail(models.Model):
    """Template email configurabile da interfaccia (M8): sostituisce il
    contenuto hardcoded degli invii esistenti. `corpo_html` è renderizzato
    con un motore di sostituzione ridotto (`apps/core/template_email.py`,
    solo placeholder `{{ variabile }}`, mai tag Django) e sanitizzato con
    bleach prima dell'invio — mai il motore template completo di Django, per
    non ampliare la superficie di attacco di un contenuto che ora arriva da
    un form invece che da un file sotto controllo di versione. `corpo_testo`
    è il fallback plain-text, sempre presente in ogni invio multipart."""

    codice = models.CharField(max_length=30, choices=CodiceTemplateEmail.choices, unique=True)
    oggetto = models.CharField(max_length=200)
    corpo_html = models.TextField(blank=True)
    corpo_testo = models.TextField(blank=True)

    class Meta:
        verbose_name = "Template email"
        verbose_name_plural = "Template email"
        ordering = ["codice"]

    def __str__(self) -> str:
        return self.get_codice_display()


CODICI_PATTUGLIE = frozenset(
    {
        CodiceTemplateEmail.PATTUGLIE_CONVOCAZIONE,
        CodiceTemplateEmail.PATTUGLIE_PROMEMORIA,
        CodiceTemplateEmail.PATTUGLIE_VERBALE,
        CodiceTemplateEmail.PATTUGLIE_MAILING_LIST,
    }
)


class ImmagineTemplateEmail(models.Model):
    """Libreria di immagini caricabili dall'editor Rich Text dei template
    email: a differenza delle altre `FileField` del progetto (import CSV/PDF,
    allegati partecipazioni), qui `.url` è pensato per essere pubblico — i
    client email dei destinatari devono poterla scaricare senza sessione
    Django. Nessun dato personale: solo contenuto scelto apposta
    dall'amministratore per comparire nelle email. Nessuna UI di elenco o
    cancellazione per ora (limite dichiarato, non un'omissione)."""

    file = models.ImageField(upload_to="template_email_immagini/%Y/")
    caricata_da = models.ForeignKey(
        "accounts.Utente", on_delete=models.SET_NULL, null=True, blank=True
    )
    caricata_il = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Immagine template email"
        verbose_name_plural = "Immagini template email"

    def __str__(self) -> str:
        return self.file.name or ""


DOMINIO_MAILING_LIST = "agescihirpinia.it"


class ImpostazioniPiattaforma(models.Model):
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    causale_bonifico_default = models.CharField(max_length=200, blank=True)
    prefisso_oggetto_email = models.CharField(
        max_length=50,
        blank=True,
        verbose_name="Prefisso oggetto email",
        help_text=(
            "Anteposto automaticamente all'oggetto di ogni email inviata (\"prefisso - "
            'oggetto"). Disponibile anche come {{ subjectPrefix }} nel corpo e nella '
            "firma, ma non nell'oggetto del singolo template: ci finirebbe due volte."
        ),
    )
    firma_html = models.TextField(
        blank=True,
        verbose_name="Firma (HTML)",
        help_text="Aggiunta in coda al corpo HTML di ogni email inviata tramite template.",
    )
    firma_testo = models.TextField(
        blank=True,
        verbose_name="Firma (testo)",
        help_text="Aggiunta in coda al corpo testuale di ogni email inviata tramite template.",
    )
    email_su_mailpit = models.BooleanField(
        default=False,
        verbose_name="Invia le email su Mailpit invece del provider configurato",
        help_text=(
            "Solo in produzione (apps.core.email.override.MailpitOverridableBackend): "
            "reindirizza ogni email verso Mailpit invece di consegnarla davvero. "
            "Richiede EMAIL_MAILPIT_HOST configurato."
        ),
    )
    branca_tema_default = models.CharField(
        max_length=10,
        blank=True,
        choices=SCELTE_BRANCA_TEMA,
        verbose_name="Schema colori di sistema",
        help_text=(
            "Vuoto = usa lo schema colori predefinito del tema. Non sovrascrive le "
            "preferenze personali già impostate dagli utenti."
        ),
    )
    durata_inattivita_minuti = models.PositiveIntegerField(
        default=60,
        validators=[MinValueValidator(5), MaxValueValidator(480)],
        verbose_name="Durata inattività prima della scadenza sessione (minuti)",
        help_text="Trascorsi questi minuti senza richieste, l'utente autenticato viene disconnesso.",
    )
    # Si cambia solo da `apps.pattuglie.modulo.imposta()`.
    modulo_pattuglie_attivo = models.BooleanField(
        default=False, verbose_name="Modulo Organi di Zona attivo"
    )
    # Si cambiano solo da `apps.core.moduli.imposta()`.
    modulo_assemblee_attivo = models.BooleanField(
        default=True, verbose_name="Modulo Assemblee attivo"
    )
    modulo_note_spese_attivo = models.BooleanField(
        default=True, verbose_name="Modulo Nota Spese attivo"
    )
    modulo_contributo_attivo = models.BooleanField(
        default=True, verbose_name="Modulo Contributo Fo.Ca. attivo"
    )
    mailing_list_dominio = models.CharField(
        max_length=100,
        blank=True,
        default=DOMINIO_MAILING_LIST,
        validators=[validate_domain_name],
        verbose_name="Dominio delle mailing list",
        help_text="Non si cambia finché c'è una lista accesa.",
    )
    mailing_list_proprietario = models.EmailField(
        blank=True,
        default="",
        verbose_name="Proprietario delle mailing list",
        help_text=(
            "La casella della Segreteria sul dominio delle mailing list. È proprietaria di "
            "ogni lista e può sempre approvare i messaggi, ma non ne riceve copia."
        ),
    )
    mailing_list_caselle = models.TextField(
        blank=True,
        default="",
        verbose_name="Caselle della Zona in tutte le mailing list",
        help_text="Scrivono a tutte le liste e ne ricevono i messaggi. Una per riga.",
    )
    mailing_list_caselle_solo_invio = models.TextField(
        blank=True,
        default="",
        verbose_name="Caselle della Zona che scrivono soltanto",
        help_text=(
            "Scrivono a tutte le liste ma non ne ricevono i messaggi: per esempio una casella "
            "condivisa. Una per riga."
        ),
    )

    class Meta:
        verbose_name = "Impostazioni piattaforma"
        verbose_name_plural = "Impostazioni piattaforma"

    def __str__(self) -> str:
        return "Impostazioni piattaforma"

    def save(self, *args, **kwargs) -> None:
        self.id = 1
        super().save(*args, **kwargs)

    def clean(self) -> None:
        super().clean()
        # Import locale: `pattuglie` dipende da `core`, non il contrario.
        from apps.pattuglie.mailing_list import verifica_impostazioni

        self.mailing_list_dominio = self.mailing_list_dominio.lower() or DOMINIO_MAILING_LIST
        self.mailing_list_proprietario = self.mailing_list_proprietario.lower()
        for campo in ("mailing_list_caselle", "mailing_list_caselle_solo_invio"):
            setattr(self, campo, "\n".join(elenco_indirizzi(getattr(self, campo))))
        verifica_impostazioni(self)

    @classmethod
    def corrente(cls) -> ImpostazioniPiattaforma:
        return cls.objects.get_or_create(pk=1)[0]


class NovitaLetta(models.Model):
    """Un «Ho capito» su una novità di `novita.py`: vale per la persona, su ogni dispositivo."""

    utente = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="novita_lette"
    )
    codice = models.CharField(max_length=60)
    letta_il = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Novità letta"
        verbose_name_plural = "Novità lette"
        constraints = [
            models.UniqueConstraint(fields=["utente", "codice"], name="novita_letta_una_volta")
        ]

    def __str__(self) -> str:
        return f"{self.utente} — {self.codice}"


__all__ = [
    "CODICI_PATTUGLIE",
    "CodiceTemplateEmail",
    "ImmagineTemplateEmail",
    "ImpostazioniPiattaforma",
    "NovitaLetta",
    "TemplateEmail",
]
