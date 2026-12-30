"""Incarichi esterni a zona o regione (D-78): un capo censito in Zona che presta
servizio in un gruppo che qui non esiste. Unico punto che li scrive.

Tolgono la persona da «Senza incarichi» e si vedono in anagrafica, nient'altro:
nessun ruolo, nessuna pattuglia, nessuna mailing list. Valgono per l'anno
associativo; l'anno dopo si confermano di nuovo."""

from __future__ import annotations

from collections.abc import Collection

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone

from apps.accounts.models import Utente
from apps.accounts.permessi import gruppi_visibili, tipi_ruolo_effettivi
from apps.organizzazione.models import anno_scout_corrente

from .derivazioni import ricalcola_derivati_capo
from .incarichi import FUNZIONI_CON_BRANCA_OBBLIGATORIA, RUOLI_ASSEGNAZIONE_INCARICHI
from .models import Capo, CensimentoCapo, IncaricoEsterno
from .presenza import ultimi_censimenti


def _censimenti_gestibili(utente: Utente) -> QuerySet[CensimentoCapo]:
    """I capi attivi censiti nei gruppi su cui l'utente opera: conta il
    censimento, perché il gruppo di servizio non è della Zona."""
    if not tipi_ruolo_effettivi(utente) & RUOLI_ASSEGNAZIONE_INCARICHI:
        return CensimentoCapo.objects.none()
    anno = anno_scout_corrente()
    return ultimi_censimenti(anno).filter(gruppo__in=gruppi_visibili(utente, anno))


def capo_gestibile(utente: Utente, codice_socio: str) -> Capo | None:
    censimento = (
        _censimenti_gestibili(utente).filter(capo_id=codice_socio).select_related("capo").first()
    )
    return censimento.capo if censimento is not None else None


def elenco(utente: Utente) -> QuerySet[IncaricoEsterno]:
    """Gli incarichi esterni di quest'anno nel perimetro dell'utente."""
    return (
        IncaricoEsterno.objects.in_vigore(anno_scout_corrente())
        .filter(capo_id__in=_censimenti_gestibili(utente).values("capo_id"))
        .select_related("capo")
        .order_by("capo__cognome", "capo__nome", "pk")
    )


def da_confermare(codici: Collection[str]) -> dict[str, list[IncaricoEsterno]]:
    """Per ogni capo, gli incarichi ancora aperti dell'anno scorso, se
    quest'anno non ne ha."""
    anno = anno_scout_corrente()
    gia = set(
        IncaricoEsterno.objects.in_vigore(anno)
        .filter(capo_id__in=codici)
        .values_list("capo_id", flat=True)
    )
    per_capo: dict[str, list[IncaricoEsterno]] = {}
    for incarico in IncaricoEsterno.objects.in_vigore(anno - 1).filter(
        capo_id__in=set(codici) - gia
    ):
        per_capo.setdefault(incarico.capo_id, []).append(incarico)
    return per_capo


def _blocca(utente: Utente, codice_socio: str) -> Capo:
    """Serializza le azioni sulla stessa persona e ricontrolla il perimetro."""
    list(Capo.objects.select_for_update().filter(pk=codice_socio))
    capo = capo_gestibile(utente, codice_socio)
    if capo is None:
        raise PermissionDenied("Questa persona non è censita in un gruppo che gestisci.")
    return capo


def _crea(
    utente: Utente, capo: Capo, *, gruppo: str, zona_regione: str, branca: str, funzione: str
) -> IncaricoEsterno:
    incarico = IncaricoEsterno(
        capo=capo,
        anno_scout=anno_scout_corrente(),
        gruppo=" ".join(gruppo.split()),
        zona_regione=" ".join(zona_regione.split()),
        branca=branca,
        funzione=funzione,
        creato_da=utente,
    )
    incarico.full_clean()
    incarico.save()
    return incarico


@transaction.atomic
def registra(
    utente: Utente,
    codice_socio: str,
    *,
    gruppo: str,
    zona_regione: str,
    branca: str,
    funzione: str,
) -> IncaricoEsterno:
    capo = _blocca(utente, codice_socio)
    if funzione in FUNZIONI_CON_BRANCA_OBBLIGATORIA and not branca:
        raise ValidationError({"branca": "Per Capo unità e Aiuto capo unità indica la branca."})
    incarico = _crea(
        utente, capo, gruppo=gruppo, zona_regione=zona_regione, branca=branca, funzione=funzione
    )
    ricalcola_derivati_capo(capo.pk, incarico.anno_scout)
    return incarico


@transaction.atomic
def conferma_anno(utente: Utente, codice_socio: str) -> list[IncaricoEsterno]:
    """Riporta a quest'anno gli incarichi esterni dell'anno scorso."""
    capo = _blocca(utente, codice_socio)
    precedenti = da_confermare([capo.pk]).get(capo.pk, [])
    if not precedenti:
        raise ValidationError("Non c'è un incarico esterno dell'anno scorso da confermare.")
    nuovi = [
        _crea(
            utente,
            capo,
            gruppo=p.gruppo,
            zona_regione=p.zona_regione,
            branca=p.branca,
            funzione=p.funzione,
        )
        for p in precedenti
    ]
    ricalcola_derivati_capo(capo.pk, anno_scout_corrente())
    return nuovi


@transaction.atomic
def chiudi(utente: Utente, incarico: IncaricoEsterno) -> None:
    _blocca(utente, incarico.capo_id)
    attuale = IncaricoEsterno.objects.select_for_update().get(pk=incarico.pk)
    if attuale.chiuso_il is not None:
        raise ValidationError("Incarico esterno già chiuso.")
    attuale.chiuso_il = timezone.now()
    attuale.chiuso_da = utente
    attuale.save(update_fields=["chiuso_il", "chiuso_da"])
    ricalcola_derivati_capo(attuale.capo_id, attuale.anno_scout)
