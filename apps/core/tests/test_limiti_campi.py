"""Ogni campo di testo di un form dichiara il suo limite: è quello che lo script
`limiti-campi.js` mostra e che evita un errore del database."""

import importlib
import pkgutil

import pytest
from django import forms
from django.contrib.staticfiles import finders
from django.template.loader import get_template

import apps
from apps.core.validatori import EMAIL_MASSIMA

# Testi lunghi salvati in colonne senza limite: un limite aggiunto ora
# impedirebbe di salvare di nuovo ciò che è già stato scritto.
SENZA_LIMITE = {
    "apps.accounts.forms.AttivazioneForm.password1": "la controllano le regole delle password",
    "apps.accounts.forms.AttivazioneForm.password2": "la controllano le regole delle password",
    "apps.assemblee.forms.PuntoOdGForm.testo": "testo lungo del verbale",
    "apps.assemblee.forms.DiscussioneForm.testo": "testo lungo del verbale",
    "apps.assemblee.forms.VerbaleForm.note_finali": "testo lungo del verbale, in HTML",
    "apps.assemblee.forms.VariazioneRappresentanteForm.varie": "testo lungo del verbale",
    "apps.core.forms.TemplateEmailForm.corpo_html": "HTML con tabelle e immagini",
    "apps.core.forms.TemplateEmailForm.corpo_testo": "corpo di un'email",
    "apps.core.forms.ImpostazioniPiattaformaForm.firma_html": "HTML con immagini",
    "apps.core.forms.ImpostazioniPiattaformaForm.firma_testo": "firma di un'email",
    "apps.core.forms.ImpostazioniPiattaformaForm.mailing_list_caselle": "un indirizzo per riga",
    "apps.core.forms.ImpostazioniPiattaformaForm.mailing_list_caselle_solo_invio": (
        "un indirizzo per riga"
    ),
}
# Da decidere insieme al resto del modulo: a ogni limite aggiunto va tolta la riga.
DA_COMPLETARE = {
    "apps.pattuglie.forms.ComponenteForm.codice_socio",
    "apps.pattuglie.forms.EventoForm.descrizione",
    "apps.pattuglie.forms.NominaForm.codice_socio",
    "apps.pattuglie.forms.RiunioneForm.link",
    "apps.pattuglie.forms.RiunioneForm.ordine_del_giorno",
    "apps.pattuglie.forms.SpostamentoForm.codice_socio",
    "apps.pattuglie.forms.VerbaleForm.premessa",
    "apps.pattuglie.forms.VerbaleForm.varie_ed_eventuali",
}


def _form_del_progetto() -> set[type[forms.BaseForm]]:
    """Tutti i form di `apps`, ovunque siano definiti."""
    for modulo in pkgutil.walk_packages(apps.__path__, "apps."):
        if ".tests" not in modulo.name and ".migrations" not in modulo.name:
            importlib.import_module(modulo.name)
    trovati: set[type[forms.BaseForm]] = set()
    da_vedere = [forms.BaseForm]
    while da_vedere:
        for classe in da_vedere.pop().__subclasses__():
            da_vedere.append(classe)
            if classe.__module__.startswith("apps.") and ".tests" not in classe.__module__:
                trovati.add(classe)
    return trovati


def _senza_limite(classe) -> set[str]:
    nomi = set()
    for nome, campo in getattr(classe, "base_fields", {}).items():
        if not isinstance(campo, forms.CharField):
            continue
        # Senza un limite dichiarato Django ammette 320 caratteri per un'email,
        # più della colonna.
        massimo = EMAIL_MASSIMA if isinstance(campo, forms.EmailField) else float("inf")
        if campo.max_length is None or campo.max_length > massimo:
            nomi.add(f"{classe.__module__}.{classe.__name__}.{nome}")
    return nomi


def test_ogni_campo_di_testo_ha_un_limite():
    classi = _form_del_progetto()
    assert len(classi) > 70  # la ricerca dei form funziona
    trovati = set().union(*map(_senza_limite, classi))
    nuovi = trovati - set(SENZA_LIMITE) - DA_COMPLETARE
    assert not nuovi, f"Campi senza max_length: {sorted(nuovi)}"
    superati = set(SENZA_LIMITE) - trovati
    assert not superati, f"Eccezioni non più necessarie: {sorted(superati)}"


def test_un_campo_nuovo_senza_limite_viene_trovato():
    class NuovoForm(forms.Form):
        testo = forms.CharField()
        email = forms.EmailField()
        breve = forms.CharField(max_length=10)

    assert {n.rsplit(".", 1)[1] for n in _senza_limite(NuovoForm)} == {"testo", "email"}


@pytest.mark.django_db
def test_lo_script_dei_limiti_e_in_ogni_pagina_ma_non_nel_voto(client):
    assert finders.find("js/limiti-campi.js")
    assert "limiti-campi.js" in client.get("/privacy/", follow=True).content.decode()
    # Le pagine pubbliche del voto non caricano script nuovi (D-71).
    sorgente = get_template("voto/base_voto.html").template.source
    assert "limiti-campi" not in sorgente
    assert '{% extends "base.html" %}' not in sorgente
