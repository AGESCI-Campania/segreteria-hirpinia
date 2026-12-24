"""Incarichi dell'organigramma di Zona (D-72): creazione, modifica, copia da un
anno all'altro e lettura per la pagina."""

from __future__ import annotations

import datetime
from collections.abc import Iterable
from dataclasses import dataclass, field

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.accounts.audit import vieta_in_impersonificazione
from apps.anagrafica.foca import BREVETTO
from apps.organizzazione.models import AnnoAssociativo, Gruppo

from .models import (
    AreaIncarico,
    IncaricoZona,
    NominaZona,
    Organo,
    PattugliaIncarico,
    Posto,
    TipoOrgano,
)
from .nomine import controlla_livello, verifica_gestore
from .ruoli import allinea_ruoli


@dataclass
class PostoOrganigramma:
    posto: Posto
    nomina: NominaZona | None
    prossime: list[NominaZona] = field(default_factory=list)


@dataclass
class CasellaOrganigramma:
    incarico: IncaricoZona
    posti: list[PostoOrganigramma]


@dataclass
class AreaOrganigramma:
    area: AreaIncarico
    caselle: list[CasellaOrganigramma]


def _giorno_da_mostrare(incarico: IncaricoZona) -> datetime.date:
    """Oggi, riportato dentro l'anno dell'incarico: la chiusura per un anno
    finito, il primo giorno per uno che deve iniziare."""
    anno = AnnoAssociativo(anno=incarico.anno_scout)
    return min(max(timezone.localdate(), anno.data_inizio), anno.data_fine)


def casella(incarico: IncaricoZona, *, anche_future: bool = True) -> CasellaOrganigramma:
    """Chi ricopre ogni posto nel giorno da mostrare e, con `anche_future`, chi è
    già stato nominato per dopo."""
    giorno = _giorno_da_mostrare(incarico)
    finito = giorno == AnnoAssociativo(anno=incarico.anno_scout).data_fine
    posti = {p: PostoOrganigramma(p, None) for p in incarico.posti}
    for n in sorted(incarico.nomine.all(), key=lambda n: n.data_inizio):
        posto = posti.get(Posto(n.posto))
        if posto is None or n.data_fine < giorno or (n.futura and not anche_future):
            continue
        if n.data_inizio > giorno:
            if n.cessata_il is None:
                posto.prossime.append(n)
        elif n.cessata_il is None or (finito and n.cessata_il >= giorno):
            posto.nomina = n
    return CasellaOrganigramma(incarico, list(posti.values()))


def organigramma(anno: int, *, anche_future: bool = False) -> list[AreaOrganigramma]:
    """Le nomine preparate e non ancora iniziate solo con `anche_future`: le
    vede chi gestisce l'organigramma."""
    incarichi = list(
        IncaricoZona.objects.filter(anno_scout=anno)
        .prefetch_related("gruppi_tutoraggio", "nomine__capo")
        .order_by("ordine", "nome")
    )
    return [
        AreaOrganigramma(
            area,
            [casella(i, anche_future=anche_future) for i in incarichi if i.area == area],
        )
        for area in AreaIncarico
    ]


def _pattuglia_dell_incarico(incarico: IncaricoZona, attuale: Organo | None) -> Organo | None:
    """La pattuglia che spetta all'incarico. Quella di branca è una sola e
    permanente; quella di incarico nasce qui e si riconosce dal nome, così chi
    ricrea l'incarico in un altro anno ritrova la stessa, con le sue riunioni."""
    if incarico.pattuglia == PattugliaIncarico.AUTORIZZAZIONI:
        return Organo.objects.get(tipo=TipoOrgano.BRANCA, branca=incarico.ruolo_branca)
    if incarico.pattuglia == PattugliaIncarico.NESSUNA:
        return None
    nome = incarico.nome_pattuglia
    omonima = Organo.objects.filter(tipo=TipoOrgano.INCARICO, nome=nome).first()
    if attuale is None or attuale.tipo != TipoOrgano.INCARICO or attuale == omonima:
        return omonima or Organo.objects.create(tipo=TipoOrgano.INCARICO, nome=nome)
    if omonima is not None:
        raise ValidationError({"nome_pattuglia": "C'è già una pattuglia con questo nome."})
    attuale.nome = nome
    attuale.save(update_fields=["nome"])
    return attuale


def _aggiorna_pattuglie_attive() -> None:
    """Una pattuglia di incarico senza più incarichi resta consultabile, ma non
    si propone più fra quelle in attività."""
    pattuglie = Organo.objects.filter(tipo=TipoOrgano.INCARICO)
    pattuglie.filter(incarichi__isnull=False).update(attivo=True)
    pattuglie.filter(incarichi__isnull=True).update(attivo=False)


@vieta_in_impersonificazione("nomina_zona")
@transaction.atomic
def salva_incarico(
    request, incarico: IncaricoZona, gruppi_tutoraggio: Iterable[Gruppo]
) -> IncaricoZona:
    """Crea o modifica un incarico. Con qualcuno in carica le regole valgono
    anche per lui: la diarchia non cambia e nel Comitato serve il livello 5."""
    verifica_gestore(request.user)
    if incarico.area == AreaIncarico.COMITATO:
        incarico.livello_foca_minimo = BREVETTO
    if incarico.pattuglia != PattugliaIncarico.MANUALE:
        incarico.nome_pattuglia = ""
    elif not incarico.nome_pattuglia:
        incarico.nome_pattuglia = f"Pattuglia {incarico.nome}"[:120]
    incarico.full_clean()

    attuale: Organo | None = None
    in_carica: list[NominaZona] = []
    if incarico.pk:
        precedente = IncaricoZona.objects.select_for_update().get(pk=incarico.pk)
        attuale = precedente.organo
        if incarico.anno_scout != precedente.anno_scout:
            raise ValidationError("L'anno di un incarico non si cambia.")
        in_carica = list(
            incarico.nomine.filter(cessata_il__isnull=True).select_related("capo__utente")
        )
        if in_carica and incarico.diarchia != precedente.diarchia:
            raise ValidationError(
                {"diarchia": "Per cambiarla, cessa prima l'incarico di chi lo ricopre."}
            )
        for n in in_carica:
            messaggio, blocca = controlla_livello(incarico, n.livello_foca_alla_nomina)
            if blocca:
                raise ValidationError(f"{n.capo.nome} {n.capo.cognome}: {messaggio}")

    incarico.organo = _pattuglia_dell_incarico(incarico, attuale)
    incarico.save()
    _aggiorna_pattuglie_attive()
    incarico.gruppi_tutoraggio.set(gruppi_tutoraggio)
    for n in in_carica:
        allinea_ruoli(n.capo, assegnato_da=request.user)
    return incarico


@vieta_in_impersonificazione("cancellazione")
@transaction.atomic
def elimina_incarico(request, incarico: IncaricoZona) -> None:
    """Solo un incarico inserito per errore, mai ricoperto da nessuno: le nomine
    sono storia e non si cancellano."""
    verifica_gestore(request.user)
    if incarico.nomine.exists():
        raise ValidationError("L'incarico ha già avuto una nomina: non si può eliminare.")
    incarico.delete()
    _aggiorna_pattuglie_attive()


def anno_da_copiare(anno: int) -> int | None:
    """Ultimo anno con un organigramma, se quello di `anno` è ancora vuoto."""
    if IncaricoZona.objects.filter(anno_scout=anno).exists():
        return None
    return (
        IncaricoZona.objects.filter(anno_scout__lt=anno)
        .order_by("-anno_scout")
        .values_list("anno_scout", flat=True)
        .first()
    )


@vieta_in_impersonificazione("nomina_zona")
@transaction.atomic
def duplica_anno(request, anno: int) -> int:
    """Copia gli incarichi dell'ultimo organigramma in `anno`, ancora vuoto. Le
    persone non si copiano, tranne chi ha un mandato che continua nel nuovo
    anno: la sua nomina prosegue con la stessa scadenza e il ruolo non si
    interrompe. Restituisce il numero di incarichi copiati."""
    verifica_gestore(request.user)
    origine = anno_da_copiare(anno)
    if origine is None:
        raise ValidationError(
            "L'organigramma di questo anno non è vuoto, o non c'è da dove copiare."
        )
    inizio = AnnoAssociativo(anno=anno).data_inizio
    incarichi = list(IncaricoZona.objects.filter(anno_scout=origine))
    for incarico in incarichi:
        gruppi = list(incarico.gruppi_tutoraggio.all())
        proseguono = list(incarico.nomine.filter(cessata_il__isnull=True, data_fine__gte=inizio))
        incarico.pk = None
        incarico._state.adding = True
        incarico.anno_scout = anno
        incarico.save()
        incarico.gruppi_tutoraggio.set(gruppi)
        for n in proseguono:
            NominaZona.objects.create(
                incarico=incarico,
                capo_id=n.capo_id,
                posto=n.posto,
                data_inizio=n.data_inizio,
                data_fine=n.data_fine,
                livello_foca_alla_nomina=n.livello_foca_alla_nomina,
                motivo_deroga=n.motivo_deroga,
                nominato_da=request.user,
                riportata_da=n,
            )
    return len(incarichi)
