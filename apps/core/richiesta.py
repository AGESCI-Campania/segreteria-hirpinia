"""Lettura dei valori che arrivano da `request.POST`/`request.GET` senza un form.

Un form di Django rifiuta da sé i valori impossibili. Chi legge a mano deve
farlo qui: altrimenti un id non numerico, un testo troppo lungo o con un
carattere NUL arriva al database e diventa una pagina di errore."""

from __future__ import annotations

from collections.abc import Iterable

from django.core.exceptions import ValidationError
from django.http import Http404

# Il massimo di una chiave primaria (bigint).
ID_MASSIMO = 2**63 - 1


def intero_o_nulla(valore: str | None) -> int | None:
    """L'id scritto in `valore`, `None` se non è un id. `isdecimal()` da solo
    accetta anche le cifre di altri alfabeti; il limite di lunghezza evita di
    convertire numeri che nessuna colonna può contenere."""
    if not valore or not (valore.isascii() and valore.isdecimal()) or len(valore) > 19:
        return None
    numero = int(valore)
    return numero if numero <= ID_MASSIMO else None


def id_o_404(valore: str | None) -> int:
    numero = intero_o_nulla(valore)
    if numero is None:
        raise Http404("Identificativo non valido.")
    return numero


def codice_o_404(valore: str | None) -> str:
    """Una chiave scritta a mano (codice socio, codice del gruppo)."""
    if not valore or "\x00" in valore:
        raise Http404("Identificativo non valido.")
    return valore


def interi_validi(valori: Iterable[str]) -> list[int]:
    """Gli id di una selezione multipla; ciò che non è un id non seleziona nulla."""
    return [n for n in map(intero_o_nulla, valori) if n is not None]


def verifica_testo(testo: str, massimo: int, *, campo: str) -> None:
    """Testo libero scritto fuori da un form. Il messaggio non riporta mai il
    testo, che può essere un dato personale."""
    if "\x00" in testo:
        raise ValidationError(f"{campo}: c'è un carattere non ammesso.")
    if len(testo) > massimo:
        raise ValidationError(
            f"{campo}: al massimo {massimo} caratteri, ne hai scritti {len(testo)}."
        )
