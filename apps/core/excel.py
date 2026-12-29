"""Utilità comuni alle esportazioni Excel."""

from __future__ import annotations


def testo_innocuo(valore: str) -> str:
    """Un testo che inizia come una formula non deve diventarlo aprendo il file."""
    return f"'{valore}" if valore[:1] in ("=", "+", "-", "@") else valore
