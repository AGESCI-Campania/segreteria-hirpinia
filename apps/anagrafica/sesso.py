"""Sesso di un capo dall'anagrafica: regola unica per Assemblee (D-70) e
organigramma di Zona (D-72)."""

from __future__ import annotations

from .models import Capo

SESSI_ATTESI = ("M", "F")


def sesso_da_capo(capo: Capo | None) -> str:
    """Sesso dell'anagrafica, solo se è un valore atteso («M»/«F»): un altro
    valore non si normalizza per somiglianza, resta non noto."""
    if capo is not None and capo.sesso in SESSI_ATTESI:
        return capo.sesso
    return ""
