from django import forms

from apps.core.validatori import (
    ANNO_MASSIMO,
    ANNO_MINIMO,
    EMAIL_ACCOUNT_MASSIMA,
    FormatoSeCambiatoMixin,
    valida_cap,
    valida_codice_fiscale,
    valida_provincia,
)

from .iban import IBAN_NON_VALIDO, iban_da_correggere
from .models import CODICE_ORDINALE_VALIDATOR, Gruppo


class GruppoCreaForm(forms.Form):
    codice = forms.CharField(
        label="Codice ordinale", max_length=8, validators=[CODICE_ORDINALE_VALIDATOR]
    )
    nome = forms.CharField(label="Nome", max_length=100)
    email_istituzionale = forms.EmailField(
        label="Email istituzionale", max_length=EMAIL_ACCOUNT_MASSIMA
    )


class IbanSeCambiatoMixin(forms.ModelForm):
    """L'IBAN si controlla solo se è cambiato: un vecchio valore non valido non
    deve impedire di salvare il resto. Il controllo sta tutto in `clean_iban()`:
    quello del modello guarderebbe anche il valore vecchio, e il suo messaggio
    contiene l'IBAN (CLAUDE.md: mai l'IBAN nei messaggi di errore)."""

    def clean_iban(self):
        iban = self.cleaned_data.get("iban", "")
        if "iban" in self.changed_data and iban_da_correggere(iban):
            raise forms.ValidationError(IBAN_NON_VALIDO)
        return iban

    def _get_validation_exclusions(self):
        return super()._get_validation_exclusions() | {"iban"}


class GruppoModificaForm(IbanSeCambiatoMixin, FormatoSeCambiatoMixin, forms.ModelForm):
    """`email_istituzionale` non è mai incluso: arriva solo da import (D-35).
    `iban`/`intestazione_conto`: dato bancario sensibile (CLAUDE.md), mai in
    log/messaggi di errore/export generici/viste di elenco — qui solo nel
    form di modifica, tracciato da django-auditlog (`Gruppo` già registrato,
    `apps/organizzazione/apps.py`)."""

    formati = {
        "cap": valida_cap,
        "provincia": valida_provincia,
        "codice_fiscale": valida_codice_fiscale,
    }

    class Meta:
        model = Gruppo
        fields = [
            "email_alternativa",
            "indirizzo",
            "civico",
            "cap",
            "comune",
            "provincia",
            "codice_fiscale",
            "iban",
            "intestazione_conto",
        ]


class GruppoAdminForm(IbanSeCambiatoMixin):
    """Per Django admin, che altrimenti userebbe il controllo del modello."""


class GruppoDisattivaForm(forms.Form):
    motivo = forms.CharField(label="Motivazione", widget=forms.Textarea, max_length=1000)


class GruppoRiattivaForm(forms.Form):
    anno_scout = forms.IntegerField(
        label="Anno associativo (anno di chiusura)",
        min_value=ANNO_MINIMO,
        max_value=ANNO_MASSIMO,
    )
    motivo = forms.CharField(label="Motivazione", widget=forms.Textarea, max_length=1000)


class AllowlistCreaForm(forms.Form):
    codice_gruppo = forms.CharField(
        label="Codice gruppo", max_length=8, validators=[CODICE_ORDINALE_VALIDATOR]
    )
    email = forms.EmailField(label="Email", max_length=EMAIL_ACCOUNT_MASSIMA)
