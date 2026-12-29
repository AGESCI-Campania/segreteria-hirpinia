"""Pagine di anagrafica, account e gruppi: conferme, tabelle da telefono, niente script nei template."""

from __future__ import annotations

import re

import pytest
from django.conf import settings
from django.template.loader import render_to_string

CARTELLE = (
    "templates/anagrafica",
    "templates/accounts",
    "apps/accounts/templates",
    "apps/organizzazione/templates",
)
PAGINE = [
    p
    for cartella in CARTELLE
    for p in sorted((settings.BASE_DIR / cartella).rglob("*.html"))
    if not p.name.endswith("_pdf.html")
]
# La pagina stessa è la richiesta di conferma.
PAGINE_DI_CONFERMA = {"allowlist_elimina.html", "gruppo_disattiva.html"}
# Coppie nome-valore di una sola riga di testo: stanno già in un telefono.
TABELLE_STRETTE = {"ricerca_capo.html"}


@pytest.mark.parametrize("pagina", PAGINE, ids=lambda p: p.name)
class TestTemplate:
    def test_niente_javascript_nel_template(self, pagina):
        testo = pagina.read_text()
        assert "<script>" not in testo
        assert not re.search(r'\son\w+="', testo)

    def test_le_azioni_distruttive_chiedono_conferma(self, pagina):
        if pagina.name in PAGINE_DI_CONFERMA:
            return
        pulsanti = re.findall(
            r'<button type="submit"[^>]*theme-danger.*?</button>', pagina.read_text(), re.S
        )
        assert [p for p in pulsanti if "data-conferma=" not in p] == []

    def test_tabelle_leggibili_dal_telefono(self, pagina):
        testo = pagina.read_text()
        tabelle = re.findall(r"<table[^>]*>.*?</table>", testo, re.S)
        assert testo.count("table-responsive") == len(tabelle)
        if pagina.name in TABELLE_STRETTE:
            return
        # Senza intestazione sono coppie nome-valore (i conteggi di un'importazione).
        larghe = [t for t in tabelle if "<thead>" in t]
        assert [t[:80] for t in larghe if "sm:table-stacked" not in t] == []


def _allowlist(**contesto) -> str:
    return render_to_string("organizzazione/allowlist_lista.html", contesto)


def test_allowlist_caselle_con_etichetta_e_seleziona_tutti_fuori_dalla_tabella():
    voce = {"pk": 7, "email": "a@example.org", "mai_effettuato_accesso": True}
    html = _allowlist(voci=[voce], numero_candidati=1)
    assert '<label for="voce-7"' in html and '<label for="seleziona-tutti">' in html
    assert html.index('id="seleziona-tutti"') < html.index("<table")
    assert "data-conferma=" in html


def test_allowlist_senza_nessuno_da_invitare():
    voce = {"pk": 7, "email": "a@example.org", "mai_effettuato_accesso": False}
    html = _allowlist(voci=[voce], numero_candidati=0)
    assert 'type="checkbox"' not in html and "Invia inviti selezionati" not in html
