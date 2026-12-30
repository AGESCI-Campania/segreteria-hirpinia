"""Interruttori dei moduli Assemblee, Nota Spese e Contributo Fo.Ca. (D-79).

Da spento un modulo non esiste per nessuno: le sue pagine rispondono 404
(`middleware.ModuliSpentiMiddleware`), spariscono menu, «Da fare», testi delle email
e promemoria. I dati restano tutti. Non si spegne con qualcosa in sospeso.

Organi di Zona ha il suo interruttore (`apps/pattuglie/modulo.py`), che apre e chiude
anche i ruoli da nomina: qui si legge soltanto."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import HttpRequest

from .models import ImpostazioniPiattaforma


def _quanti(numero: int, uno: str, molti: str) -> str:
    return f"{numero} {uno if numero == 1 else molti}"


def _assemblee_in_sospeso() -> list[str]:
    from apps.assemblee.models import Seduta, Votazione

    motivi = []
    aperte = Seduta.objects.filter(aperta_il__isnull=False, chiusa_il__isnull=True)
    if n := aperte.count():
        motivi.append(_quanti(n, "seduta con i lavori aperti", "sedute con i lavori aperti"))
    if n := Votazione.objects.filter(chiusa_il__isnull=True).count():
        motivi.append(_quanti(n, "votazione aperta", "votazioni aperte"))
    return motivi


def _note_spese_in_sospeso() -> list[str]:
    """Le bozze non contano: una dimenticata impedirebbe per sempre di spegnere."""
    from apps.note_spese.models import NotaSpese, StatoNota

    n = (
        NotaSpese.objects.filter(eliminata_il__isnull=True)
        .exclude(
            stato__in=[
                StatoNota.BOZZA,
                StatoNota.LIQUIDATA,
                StatoNota.RESPINTA,
                StatoNota.ANNULLATA,
                StatoNota.DECADUTA,
            ]
        )
        .count()
    )
    return [_quanti(n, "nota spese ancora da chiudere", "note spese ancora da chiudere")] * bool(n)


def _contributo_in_sospeso() -> list[str]:
    from apps.contributi.models import Campagna, StatoCampagna

    n = Campagna.objects.exclude(stato=StatoCampagna.LIQUIDATA).count()
    return [_quanti(n, "campagna non ancora liquidata", "campagne non ancora liquidate")] * bool(n)


@dataclass(frozen=True)
class Modulo:
    """`campo` è l'interruttore in `ImpostazioniPiattaforma`, `pagine` i namespace
    dei suoi indirizzi, `email` l'inizio dei codici dei suoi testi."""

    titolo: str
    campo: str
    pagine: tuple[str, ...]
    email: tuple[str, ...]
    in_sospeso: Callable[[], list[str]]

    def attivo(self) -> bool:
        """Senza `corrente()`, che scriverebbe la riga a ogni richiesta."""
        return not ImpostazioniPiattaforma.objects.filter(pk=1, **{self.campo: False}).exists()


ASSEMBLEE = Modulo(
    titolo="Assemblee",
    campo="modulo_assemblee_attivo",
    pagine=("assemblee", "voto"),
    email=("codice_voto", "nomina_assemblea"),
    in_sospeso=_assemblee_in_sospeso,
)
NOTE_SPESE = Modulo(
    titolo="Nota Spese",
    campo="modulo_note_spese_attivo",
    pagine=("note_spese",),
    email=("nota_spese_",),
    in_sospeso=_note_spese_in_sospeso,
)
CONTRIBUTO = Modulo(
    titolo="Contributo Fo.Ca.",
    campo="modulo_contributo_attivo",
    pagine=("contributi",),
    email=("contributo_",),
    in_sospeso=_contributo_in_sospeso,
)
MODULI = (ASSEMBLEE, NOTE_SPESE, CONTRIBUTO)


def delle_pagine(namespace: str) -> Modulo | None:
    return next((m for m in MODULI if namespace in m.pagine), None)


def frase_in_sospeso(motivi: list[str]) -> str:
    return "Non si può spegnere finché c'è qualcosa in sospeso: " + ", ".join(motivi) + "."


@transaction.atomic
def imposta(request: HttpRequest, modulo: Modulo, *, acceso: bool) -> None:
    """Unico punto che cambia questi interruttori."""
    from .impostazioni import puo_gestire_piattaforma

    if not request.user.is_authenticated or not puo_gestire_piattaforma(request.user):
        raise PermissionDenied("Solo Segreteria, RdZ e amministratori accendono un modulo.")
    if not acceso and (motivi := modulo.in_sospeso()):
        raise ValidationError(frase_in_sospeso(motivi))
    impostazioni = ImpostazioniPiattaforma.corrente()
    setattr(impostazioni, modulo.campo, acceso)
    impostazioni.save(update_fields=[modulo.campo])
