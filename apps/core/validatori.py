"""Controlli di formato per i campi brevi dei form. Stanno nei form e non nei
modelli, e valgono solo se il valore è cambiato: un vecchio dato fuori formato
non deve impedire di salvare il resto della scheda. Nessuno corregge il valore,
che l'utente vede e sistema da sé."""

from __future__ import annotations

import datetime
from collections.abc import Callable
from typing import ClassVar

from django import forms
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator

# Anni associativi accettati da un form: fuori da qui è un errore di battitura.
ANNO_MINIMO = 2000
ANNO_MASSIMO = 2100
# Per le date scritte a mano: anche un mandato di molti anni fa.
PRIMA_DATA = datetime.date(1950, 1, 1)
ULTIMA_DATA = datetime.date(ANNO_MASSIMO, 12, 31)
# L'email di un account è anche il suo nome utente, che è più corto.
EMAIL_ACCOUNT_MASSIMA = 150
EMAIL_MASSIMA = 254

# `[0-9]` e non `\d`, che accetta anche le cifre di altri alfabeti; `\Z` e non
# `$`, che lascia passare un a capo finale.
valida_cap = RegexValidator(r"^[0-9]{5}\Z", "Il CAP è di 5 cifre, per esempio 83100.")
valida_provincia = RegexValidator(
    r"^[A-Za-z]{2}\Z", "Scrivi la sigla della provincia, di 2 lettere: per esempio AV."
)
valida_codice_fiscale = RegexValidator(
    r"^([A-Za-z0-9]{16}|[0-9]{11})\Z",
    "Il codice fiscale è di 16 lettere e cifre, oppure di 11 cifre per un ente; senza spazi.",
)


class FormatoSeCambiatoMixin(forms.BaseForm):
    """`formati` associa il nome di un campo al suo controllo di formato."""

    formati: ClassVar[dict[str, Callable[[str], None]]] = {}

    def clean(self):
        dati = super().clean()
        for campo, controllo in self.formati.items():
            valore = self.cleaned_data.get(campo)
            if valore and campo in self.changed_data:
                try:
                    controllo(valore)
                except ValidationError as errore:
                    self.add_error(campo, errore)
        return dati


def valida_data(giorno: datetime.date) -> None:
    """Un anno scritto a metà (0202) o impossibile: i calcoli sulle date, per
    esempio la fine di un mandato, non lo reggerebbero."""
    if not PRIMA_DATA <= giorno <= ULTIMA_DATA:
        raise ValidationError("Controlla l'anno della data.")
