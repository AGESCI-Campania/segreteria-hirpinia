"""«Da sapere»: le poche novità che chiedono di fare qualcosa, o cambiano molto.

Compaiono dopo l'accesso a chi riguardano, finché non preme «Ho capito». Non sono l'elenco
delle novità di una versione (quello è il CHANGELOG): testo e destinatari si decidono con
Andrea a ogni release, e si aggiungono a `NOVITA`."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date

from django.http import HttpRequest
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Utente
from apps.accounts.permessi import tipi_ruolo_effettivi

from .models import NovitaLetta


@dataclass(frozen=True)
class Novita:
    # Mai cambiato né riusato: è ciò che `NovitaLetta` ricorda.
    codice: str
    # Il giorno della release: chi ha l'account da quel giorno in poi non la vede.
    dal: date
    titolo: str
    testo: str
    destinatari: Callable[[Utente], bool]
    # Nome dell'indirizzo di una pagina che tutti i destinatari possono aprire.
    nome_pagina: str = ""
    testo_pulsante: str = "Apri"


def con_ruolo(*tipi: str) -> Callable[[Utente], bool]:
    """Chi sta operando con uno di questi ruoli."""
    return lambda utente: not tipi_ruolo_effettivi(utente).isdisjoint(tipi)


NOVITA: tuple[Novita, ...] = ()


def _per(utente: Utente, candidate: Iterable[Novita]) -> list[Novita]:
    account_dal = timezone.localdate(utente.date_joined)
    return [n for n in candidate if account_dal < n.dal and n.destinatari(utente)]


def da_leggere(utente: Utente) -> list[Novita]:
    """Dalla più vecchia: chi ha saltato più versioni le vede insieme."""
    if not NOVITA:
        return []
    lette = set(NovitaLetta.objects.filter(utente=utente).values_list("codice", flat=True))
    sue = _per(utente, (n for n in NOVITA if n.codice not in lette))
    return sorted(sue, key=lambda n: n.dal)


def da_mostrare(request: HttpRequest) -> list[Novita]:
    """Nulla a chi impersona un altro (le novità sono sue) e nelle pagine dell'accesso."""
    utente = request.user
    if (
        not isinstance(utente, Utente)
        or getattr(utente, "is_hijacked", False)
        or request.path.startswith("/accounts/")
    ):
        return []
    return da_leggere(utente)


def segna_lette(utente: Utente, codici: Iterable[str]) -> None:
    """Un codice sconosciuto o non destinato a questa persona non conta."""
    if getattr(utente, "is_hijacked", False):
        return
    codici = set(codici)
    NovitaLetta.objects.bulk_create(
        [
            NovitaLetta(utente=utente, codice=n.codice)
            for n in _per(utente, (n for n in NOVITA if n.codice in codici))
        ],
        ignore_conflicts=True,
    )


def pagina(utente: Utente, codice: str) -> str:
    """L'indirizzo della pagina collegata, vuoto se non c'è."""
    for n in _per(utente, (n for n in NOVITA if n.codice == codice and n.nome_pagina)):
        return reverse(n.nome_pagina)
    return ""
