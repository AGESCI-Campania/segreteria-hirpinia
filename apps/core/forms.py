import re

from django import forms
from django.conf import settings
from django.core.exceptions import NON_FIELD_ERRORS

from apps.note_spese.forms import ImpostazioniNoteSpeseForm

from . import moduli
from .invio_email import problemi_corpi
from .models import ImpostazioniPiattaforma, TemplateEmail
from .template_email import VARIABILE_PREFISSO_OGGETTO

_RE_PREFISSO_IN_OGGETTO = re.compile(r"\{\{\s*" + VARIABILE_PREFISSO_OGGETTO + r"\s*\}\}")
# A modulo Organi di Zona spento non si mostrano.
CAMPI_MAILING_LIST = (
    "mailing_list_dominio",
    "mailing_list_proprietario",
    "mailing_list_caselle",
    "mailing_list_caselle_solo_invio",
)


_TESTO_MODULO_SPENTO = (
    "Quando è spento nessuno vede il modulo e non partono promemoria. I dati restano: li "
    "ritrovi riaccendendolo."
)


class _SezionePiattaformaForm(forms.ModelForm):
    """Base dei form di `/impostazioni/`: ognuno ha solo i campi della sua sezione."""

    def _update_errors(self, errors):
        # Il modello controlla tutte le impostazioni insieme: un problema in un'altra
        # sezione non deve impedire di salvare questa, che non ne scrive i campi.
        if hasattr(errors, "error_dict"):
            qui = {
                campo: errore
                for campo, errore in errors.error_dict.items()
                if campo == NON_FIELD_ERRORS or campo in self.fields
            }
            errors = forms.ValidationError(qui)
        super()._update_errors(errors)


class ImpostazioniGeneraliForm(_SezionePiattaformaForm):
    class Meta:
        model = ImpostazioniPiattaforma
        fields = ["branca_tema_default", "durata_inattivita_minuti"]
        labels = {
            "branca_tema_default": "Colori predefiniti",
            "durata_inattivita_minuti": "Disconnessione per inattività (minuti)",
        }
        help_texts = {
            "branca_tema_default": (
                "Valgono per chi non ha scelto i propri. Se non scegli nulla si usano "
                "quelli di partenza del tema."
            ),
            "durata_inattivita_minuti": (
                "Chi non usa la piattaforma per questo tempo viene disconnesso e deve "
                "accedere di nuovo."
            ),
        }


class ImpostazioniEmailForm(_SezionePiattaformaForm):
    class Meta:
        model = ImpostazioniPiattaforma
        fields = ["prefisso_oggetto_email", "firma_html", "firma_testo", "email_su_mailpit"]
        widgets = {
            "firma_html": forms.Textarea(attrs={"rows": 8}),
            "firma_testo": forms.Textarea(attrs={"rows": 5}),
        }
        labels = {
            "prefisso_oggetto_email": "Prefisso dell'oggetto",
            "firma_testo": "Firma (solo testo)",
            "email_su_mailpit": "Manda tutte le email su Mailpit invece che ai destinatari",
        }
        help_texts = {
            "prefisso_oggetto_email": (
                "Compare davanti all'oggetto di ogni email, seguito da un trattino. Nel corpo "
                "e nella firma si può richiamare con {{ subjectPrefix }}."
            ),
            "firma_html": "Aggiunta in fondo a ogni email.",
            "firma_testo": "Per i programmi di posta che mostrano solo il testo.",
            "email_su_mailpit": (
                "Serve solo per le prove: mentre è acceso nessuna email raggiunge i "
                "destinatari, compresi inviti, notifiche e recupero della password. "
                "Ricordati di spegnerlo."
            ),
        }

    def clean_email_su_mailpit(self):
        attivo = self.cleaned_data["email_su_mailpit"]
        if attivo and not settings.EMAIL_MAILPIT_HOST:
            raise forms.ValidationError(
                "EMAIL_MAILPIT_HOST non è configurato: impossibile attivare l'invio su Mailpit."
            )
        return attivo


class ImpostazioniContributoForm(_SezionePiattaformaForm):
    class Meta:
        model = ImpostazioniPiattaforma
        fields = ["modulo_contributo_attivo", "causale_bonifico_default"]
        labels = {"causale_bonifico_default": "Causale predefinita del bonifico"}
        help_texts = {
            "modulo_contributo_attivo": (
                "Campagne, partecipazioni e bonifici. " + _TESTO_MODULO_SPENTO
            ),
            "causale_bonifico_default": (
                "Proposta quando si preparano i bonifici. Se è vuota si propone una causale "
                "standard con l'anno della campagna."
            ),
        }


class ImpostazioniAssembleeForm(_SezionePiattaformaForm):
    class Meta:
        model = ImpostazioniPiattaforma
        fields = ["modulo_assemblee_attivo"]
        help_texts = {
            "modulo_assemblee_attivo": (
                "Assemblee, statistiche e pagine del voto. " + _TESTO_MODULO_SPENTO
            ),
        }


class ImpostazioniNotaSpeseForm(ImpostazioniNoteSpeseForm):
    """Le impostazioni del modulo più il suo interruttore, che sta altrove
    (`ImpostazioniPiattaforma`) e ha permessi diversi."""

    modulo_note_spese_attivo = forms.BooleanField(
        label="Modulo Nota Spese attivo",
        required=False,
        help_text="Note spese, eventi, verifica e report. " + _TESTO_MODULO_SPENTO,
    )
    field_order = ["modulo_note_spese_attivo"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.initial["modulo_note_spese_attivo"] = moduli.NOTE_SPESE.attivo()


class ImpostazioniPattuglieForm(_SezionePiattaformaForm):
    class Meta:
        model = ImpostazioniPiattaforma
        fields = ["modulo_pattuglie_attivo", *CAMPI_MAILING_LIST]
        widgets = {
            "mailing_list_caselle": forms.Textarea(attrs={"rows": 3}),
            "mailing_list_caselle_solo_invio": forms.Textarea(attrs={"rows": 3}),
        }
        help_texts = {
            "modulo_pattuglie_attivo": (
                "Organigramma e nomine, pattuglie, Consiglio e Comitato, riunioni, verbali e "
                "calendario. Quando è spento nessuno vede il modulo, non partono email né "
                "promemoria, i link al calendario e la registrazione con codice socio non "
                "funzionano. I dati restano: li ritrovi riaccendendolo."
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.modulo_pattuglie_attivo:
            for campo in CAMPI_MAILING_LIST:
                del self.fields[campo]


class TemplateEmailForm(forms.ModelForm):
    """`codice` non è mai incluso: è la chiave stabile del template,
    assegnata solo alla creazione (dalla data migration di M8), mai
    modificabile da qui."""

    class Meta:
        model = TemplateEmail
        fields = ["oggetto", "corpo_html", "corpo_testo"]
        widgets = {
            "corpo_html": forms.Textarea(attrs={"id": "id_corpo_html", "rows": 15}),
            "corpo_testo": forms.Textarea(attrs={"id": "id_corpo_testo", "rows": 10}),
        }
        labels = {"corpo_html": "Corpo (HTML)", "corpo_testo": "Corpo (solo testo)"}

    def clean_oggetto(self):
        oggetto = self.cleaned_data["oggetto"]
        if _RE_PREFISSO_IN_OGGETTO.search(oggetto):
            raise forms.ValidationError(
                f"Il prefisso è già aggiunto automaticamente all'oggetto: non usare "
                f"{{{{ {VARIABILE_PREFISSO_OGGETTO} }}}} qui (puoi usarlo nel corpo o "
                f"nella firma)."
            )
        return oggetto

    def clean(self):
        dati = super().clean()
        problemi = problemi_corpi(
            self.instance.codice, dati.get("corpo_testo", ""), dati.get("corpo_html", "")
        )
        if problemi:
            raise forms.ValidationError(
                "Senza questi segnaposto l'email non serve al suo scopo: "
                + "; ".join(problemi)
                + "."
            )
        return dati


class CaricaImmagineTemplateEmailForm(forms.Form):
    """`forms.ImageField` (non il campo modello) è ciò che verifica
    davvero il contenuto con Pillow: `Model.full_clean()` da solo non lo fa
    (il controllo vive solo nel form field di Django)."""

    file = forms.ImageField()
