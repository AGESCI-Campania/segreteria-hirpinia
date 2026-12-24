"""Livello Fo.Ca. per esteso, secondo la scala di BuonaStrada (D-72). Unico punto
che traduce il numero del censimento in un testo per l'utente."""

from __future__ import annotations

LIVELLI_FOCA: dict[int, str] = {
    1: "Nulla",
    2: "Tirocinio",
    3: "CFM",
    4: "CFA",
    5: "Brevetto Nomina a Capo",
}
BREVETTO = 5

SCELTE_LIVELLO_FOCA = [(n, f"{n} - {nome}") for n, nome in LIVELLI_FOCA.items()]


def livello_noto(livello: int | None) -> bool:
    """Un valore fuori scala non si interpreta: vale come non noto."""
    return livello in LIVELLI_FOCA


def etichetta_livello(livello: int | None) -> str:
    """«3 - CFM». Un valore fuori scala si mostra com'è, mai normalizzato."""
    if livello is None:
        return "Non indicato"
    if livello not in LIVELLI_FOCA:
        return str(livello)
    return f"{livello} - {LIVELLI_FOCA[livello]}"
