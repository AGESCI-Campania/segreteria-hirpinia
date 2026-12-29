"""Resa delle pagine del modulo sul telefono: conferme, tabelle e grafici."""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

from django.conf import settings

from apps.pattuglie import statistiche
from apps.pattuglie.statistiche import Conteggio

from .test_statistiche import _quadro_mesi

CARTELLA = Path(settings.BASE_DIR) / "templates" / "pattuglie"

# Pulsanti che tolgono, chiudono o spediscono senza una casella o una pagina di conferma.
CON_CONFERMA = {
    "_iscritti_lista.html": ["Escludi "],
    "_nomina.html": ["Rimanda l'invito"],
    "_passa_delega.html": ['value="passa"', 'value="chiudi"'],
    "_verbale.html": ["Riporta in bozza<", "Pubblica il verbale<", ">Elimina<"],
    "appuntamento.html": [">Annulla {{", "Invia la convocazione ai componenti"],
    "calendario_link.html": ['name="crea"', 'name="revoca"'],
    "componenti.html": [">Esce<"],
    "mailing_list_lista.html": [">Spegni<", ">Togli<"],
    "organo.html": [">Revoca<"],
    "persona.html": ['value="mandato_togli"', 'value="tutor_chiudi"'],
}


def test_le_azioni_pesanti_chiedono_conferma():
    senza = []
    for nome, segni in CON_CONFERMA.items():
        testo = (CARTELLA / nome).read_text()
        # I tag di Django contengono virgolette e «>»: si tolgono prima di cercare i pulsanti.
        pulsanti = re.findall(r"<button(?:\{%.*?%\}|\{\{.*?\}\}|\"[^\"]*\"|[^>\"])*>[^\n]*", testo)
        for segno in segni:
            trovati = [p for p in pulsanti if segno in p]
            if not trovati or not all("data-conferma=" in p for p in trovati):
                senza.append(f"{nome}: {segno}")
    assert senza == []


def test_nel_corpo_delle_tabelle_non_ci_sono_intestazioni_di_riga():
    """Sul telefono ogni riga diventa una scheda: servono solo celle `<td>`."""
    colpevoli = [p.name for p in CARTELLA.glob("*.html") if 'scope="row"' in p.read_text()]
    assert colpevoli == []


def test_il_grafico_mensile_per_il_telefono_e_stretto():
    quadro = _quadro_mesi((10, 50, 60), (11, 70, 80))
    largo = statistiche.grafico_mesi(quadro)
    stretto = statistiche.grafico_mesi(quadro, stretto=True)
    assert largo is not None and stretto is not None
    assert stretto.larghezza == statistiche.LARGHEZZA_STRETTA < largo.larghezza
    assert stretto.x_fine < stretto.larghezza
    assert max(x for x, _ in stretto.mesi) <= stretto.x_fine


def test_il_grafico_delle_pattuglie_per_il_telefono_sta_nello_schermo():
    colonna = SimpleNamespace(
        organo=SimpleNamespace(nome="Pattuglia Eventi"),
        propri=Conteggio(100, 100),
        zona=Conteggio(100, 100),
    )
    quadro = SimpleNamespace(colonne=[colonna, colonna], confronto=True)
    grafico = statistiche.grafico_pattuglie(quadro, stretto=True)  # type: ignore[arg-type]
    assert grafico is not None and grafico.larghezza == statistiche.LARGHEZZA_STRETTA
    for barra in grafico.barre:
        assert grafico.x_inizio + barra.larghezza <= grafico.x_valori < grafico.larghezza
        assert barra.y_nome > 0 and barra.y + 14 <= grafico.altezza
