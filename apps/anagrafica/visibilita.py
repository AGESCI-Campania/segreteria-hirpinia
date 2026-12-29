"""Perimetro dei capi visibili (D-34): funzione simmetrica a
`apps.accounts.permessi.gruppi_visibili()`, che resta l'unico punto che
risolve il perimetro sui gruppi. Un gruppo vede i capi censiti presso di sé
E quelli che vi prestano servizio pur essendo censiti altrove — le due
relazioni vanno considerate entrambe, mai una sola. I capi disattivati non si
vedono qui: stanno solo nell'archivio (D-75)."""

from __future__ import annotations

from django.db.models import Q, QuerySet

from apps.accounts.models import Utente
from apps.accounts.permessi import gruppi_visibili
from apps.organizzazione.models import anno_scout_corrente

from .models import CensimentoCapo
from .presenza import senza_incarichi


def capi_visibili(utente: Utente, anno: int) -> QuerySet[CensimentoCapo]:
    gruppi = {g.codice for g in gruppi_visibili(utente, anno)}
    return (
        CensimentoCapo.objects.filter(anno_scout=anno, capo__attivo=True)
        .filter(
            Q(gruppo__codice__in=gruppi)
            | Q(
                capo__incarichi__anno_scout=anno,
                capo__incarichi__cessato_il__isnull=True,
                capo__incarichi__gruppo_servizio__codice__in=gruppi,
            )
        )
        .distinct()
    )


def capi_senza_incarichi(utente: Utente) -> QuerySet[CensimentoCapo]:
    """«Senza incarichi» nel perimetro dell'utente (D-75). Chi può vederlo lo
    decide il chiamante, dal ruolo."""
    anno = anno_scout_corrente()
    return senza_incarichi([g.codice for g in gruppi_visibili(utente, anno)], anno)
