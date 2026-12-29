"""Componenti comuni dell'interfaccia: paginazione, percorso, campo data, richiesta di conferma."""

from __future__ import annotations

import datetime
import re
from pathlib import Path

import pytest
from django import forms
from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.core.paginator import Paginator
from django.template.loader import render_to_string
from django.test import RequestFactory
from django.urls import get_resolver, resolve

from apps.accounts.models import Ruolo, StatoUtente, TipoUtente, Utente
from apps.core.context_processors import breadcrumb
from apps.core.widgets import DataInput

TEMPLATE = [
    p
    for cartella in (settings.BASE_DIR / "templates", settings.BASE_DIR / "apps")
    for p in Path(cartella).rglob("*.html")
]


def _pagina(numero: int, indirizzo: str = "/x/", **contesto) -> str:
    richiesta = RequestFactory().get(indirizzo)
    richiesta.user = AnonymousUser()
    pagina = Paginator(range(45), 20).page(numero)
    return render_to_string(
        "partials/paginazione.html", {"page_obj": pagina, **contesto}, request=richiesta
    )


@pytest.mark.django_db
def test_paginazione_conserva_la_ricerca():
    html = _pagina(2, "/x/?q=rossi&page=2")
    assert "Pagina 2 di 3 (45 in tutto)" in html
    assert 'href="?q=rossi&amp;page=1"' in html and 'href="?q=rossi&amp;page=3"' in html


@pytest.mark.django_db
def test_paginazione_con_un_altro_parametro():
    assert 'href="?pagina=2"' in _pagina(1, parametro="pagina")


def test_ogni_lista_paginata_mostra_le_altre_pagine():
    """Una ListView con `paginate_by` e senza paginazione nella pagina taglia l'elenco in silenzio."""
    mancanti = []

    def viste(resolver):
        for p in resolver.url_patterns:
            if hasattr(p, "url_patterns"):
                yield from viste(p)
            elif classe := getattr(p.callback, "view_class", None):
                yield classe

    for vista in set(viste(get_resolver())):
        if not vista.__module__.startswith("apps.") or not getattr(vista, "paginate_by", None):
            continue
        testo = next(p for p in TEMPLATE if str(p).endswith(vista.template_name)).read_text()
        if "partials/paginazione.html" not in testo:
            mancanti.append(vista.__name__)
    assert mancanti == []


def test_campo_data_scrive_il_valore_come_lo_legge_il_browser():
    class Modulo(forms.Form):
        giorno = forms.DateField(widget=DataInput())

    html = str(Modulo(initial={"giorno": datetime.date(2026, 12, 29)})["giorno"])
    assert 'type="date"' in html and 'value="2026-12-29"' in html


def test_nessun_form_usa_il_campo_data_di_django():
    colpevoli = [
        str(p)
        for p in (settings.BASE_DIR / "apps").rglob("*.py")
        if "tests" not in p.parts and p.name != "widgets.py" and "forms.DateInput" in p.read_text()
    ]
    assert colpevoli == []


def test_le_intestazioni_vanno_a_capo_sul_telefono():
    """Senza `flex-wrap` i pulsanti accanto al titolo escono dallo schermo e non si raggiungono."""
    colpevoli = [
        f"{p.name}: {classi}"
        for p in TEMPLATE
        if "pdf" not in p.name
        for classi in re.findall(r'class="([^"]*)"', p.read_text())
        if {"d-flex", "justify-content-between"} <= set(classi.split())
        and not {"flex-wrap", "flex-column"} & set(classi.split())
    ]
    assert colpevoli == []


@pytest.mark.django_db
def test_percorso_sul_telefono_torna_alla_voce_precedente_con_un_indirizzo():
    utente = Utente.objects.create(
        username="u", email="u@example.it", tipo=TipoUtente.PERSONA, stato=StatoUtente.ATTIVO
    )
    Ruolo.objects.create(utente=utente, tipo=Ruolo.Tipo.ADMIN)
    richiesta = RequestFactory().get("/impostazioni/")
    richiesta.user = utente
    richiesta.resolver_match = resolve("/impostazioni/")
    contesto = breadcrumb(richiesta)
    assert contesto["breadcrumb_indietro"]["label"] == "Home"
    html = render_to_string("agesci_theme/partials/breadcrumb.html", contesto)
    # «Amministrazione» non ha una pagina: resta nel percorso, ma non è un link.
    assert 'href=""' not in html and "Amministrazione" in html


def test_nessuna_classe_di_visualizzazione_inesistente():
    """`sm:table-cell` non esiste (è `sm:d-table-cell`): con `d-none` accanto la cella sparisce e i
    valori finiscono sotto la colonna sbagliata."""
    sbagliata = re.compile(
        r"(?<![\w:-])(?:sm|md|lg|xl|2xl):(?:none|block|inline|inline-block|flex|table-cell|grid)(?![\w-])"
    )
    trovate = {p.name: sbagliata.findall(p.read_text()) for p in TEMPLATE}
    assert not {nome: classi for nome, classi in trovate.items() if classi}
