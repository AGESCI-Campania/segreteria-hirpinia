"""Deleghe, gruppi in tutoraggio e mandati passati di chi è in Comitato: la sua
scheda e la revisione annuale. Decisioni di Andrea del 29/12/2026.

Le deleghe restano nomine: si scrivono solo con `nomine.nomina()` e `nomine.cessa()`.
I tutoraggi sono informativi, non aprono accessi, e finiscono al più tardi con il
mandato in Comitato (li accorcia `nomine.cessa()`)."""

from __future__ import annotations

import datetime
from collections.abc import Iterable
from dataclasses import dataclass, field

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from apps.accounts.audit import vieta_in_impersonificazione
from apps.anagrafica.models import Capo
from apps.anagrafica.sesso import sesso_da_capo
from apps.organizzazione.models import Gruppo, anno_scout_corrente

from . import durata, nomine
from .models import (
    AreaIncarico,
    IncaricoZona,
    MandatoPassato,
    NominaZona,
    Posto,
    Tutoraggio,
)

UN_GIORNO = datetime.timedelta(days=1)


# --- Lettura ---------------------------------------------------------------


@dataclass
class MembroComitato:
    capo: Capo
    mandati: list[NominaZona] = field(default_factory=list)
    deleghe: list[NominaZona] = field(default_factory=list)
    tutoraggi: list[Tutoraggio] = field(default_factory=list)


def _aperte(area: AreaIncarico):
    """In corso o future, una volta sola: di quelle riportate da un anno all'altro
    vale la riga dell'anno in corso."""
    anno = anno_scout_corrente()
    una_volta = (
        Q(incarico__anno_scout=anno)
        | Q(incarico__anno_scout__gt=anno, riportata_da__isnull=True)
        | Q(incarico__anno_scout__lt=anno, riportata_in__isnull=True)
    )
    return (
        NominaZona.objects.aperte()
        .filter(una_volta, incarico__area=area)
        .select_related("incarico", "capo")
        .order_by("data_inizio", "incarico__ordine", "incarico__nome")
    )


def _tutoraggi_aperti():
    """In corso o futuri. Di uno annullato prima di iniziare `al` precede `dal`."""
    return Tutoraggio.objects.filter(
        Q(al__gte=F("dal")), al__gte=timezone.localdate()
    ).select_related("capo", "gruppo")


def gruppi_seguibili() -> list[Gruppo]:
    attivi = Gruppo.objects.attivi(anno_scout_corrente())  # type: ignore[attr-defined]
    return list(attivi.filter(is_comitato_zona=False).order_by("nome"))


def comitato() -> list[MembroComitato]:
    """Chi è in Comitato oggi, con le sue deleghe e i gruppi che segue."""
    oggi = timezone.localdate()
    membri: dict[str, MembroComitato] = {}
    for n in _aperte(AreaIncarico.COMITATO).filter(data_inizio__lte=oggi):
        membri.setdefault(n.capo_id, MembroComitato(n.capo)).mandati.append(n)
    for n in _aperte(AreaIncarico.DELEGHE).filter(capo__in=list(membri)):
        membri[n.capo_id].deleghe.append(n)
    for t in _tutoraggi_aperti().filter(capo__in=list(membri)):
        membri[t.capo_id].tutoraggi.append(t)
    return sorted(membri.values(), key=lambda m: (m.capo.cognome.lower(), m.capo.nome.lower()))


def deleghe_di_altri(membri: Iterable[MembroComitato]) -> list[NominaZona]:
    """Le deleghe di chi non è in Comitato: nella revisione si vedono anche loro."""
    return list(_aperte(AreaIncarico.DELEGHE).exclude(capo__in=[m.capo.pk for m in membri]))


def tutor_dei_gruppi() -> list[tuple[Gruppo, list[Tutoraggio]]]:
    """Ogni gruppo attivo con chi lo segue, o lo seguirà: vuoto se non ha un tutor."""
    per_gruppo: dict[str, list[Tutoraggio]] = {}
    for t in _tutoraggi_aperti():
        per_gruppo.setdefault(t.gruppo_id, []).append(t)
    return [(g, per_gruppo.get(g.pk, [])) for g in gruppi_seguibili()]


@dataclass
class Scheda:
    capo: Capo
    mandati: list[NominaZona]
    passati: list[MandatoPassato]
    deleghe: list[NominaZona]
    tutoraggi: list[Tutoraggio]
    fine_mandato: datetime.date | None


def scheda(capo: Capo) -> Scheda:
    oggi = timezone.localdate()
    return Scheda(
        capo=capo,
        mandati=list(_aperte(AreaIncarico.COMITATO).filter(capo=capo)),
        passati=list(capo.mandati_passati.all()),
        deleghe=list(_aperte(AreaIncarico.DELEGHE).filter(capo=capo)),
        tutoraggi=list(_tutoraggi_aperti().filter(capo=capo)),
        fine_mandato=durata.fine_mandato(capo, oggi),
    )


def deleghe_libere(capo: Capo) -> list[tuple[IncaricoZona, Posto]]:
    """Le deleghe di quest'anno con un posto libero oggi per questa persona."""
    oggi = timezone.localdate()
    sesso = sesso_da_capo(capo)
    libere = []
    deleghe = IncaricoZona.objects.filter(
        area=AreaIncarico.DELEGHE, anno_scout=anno_scout_corrente()
    )
    for delega in deleghe.order_by("ordine", "nome"):
        aperte = list(delega.nomine.aperte().filter(data_inizio__lte=oggi))
        if any(n.capo_id == capo.pk for n in aperte):
            continue
        occupati = {n.posto for n in aperte if n.posto != Posto.VARI}
        for posto in delega.posti:
            if posto in occupati or (posto in ("M", "F") and sesso and sesso != posto):
                continue
            libere.append((delega, posto))
    return libere


# --- Gruppi in tutoraggio --------------------------------------------------


@vieta_in_impersonificazione("nomina_zona")
@transaction.atomic
def assegna_tutor(
    request,
    capo: Capo,
    gruppo: Gruppo,
    dal: datetime.date,
    al: datetime.date | None = None,
    *,
    al_posto_di_altri: bool = False,
) -> Tutoraggio:
    """Senza `al` dura fino alla fine del mandato. Con `al_posto_di_altri` chi
    segue già il gruppo smette il giorno prima."""
    nomine.verifica_gestore(request.user)
    gruppo = Gruppo.objects.select_for_update().get(pk=gruppo.pk)
    if gruppo.is_comitato_zona:
        raise ValidationError("Il Comitato di Zona non ha un tutor.")
    mandato = durata.fine_mandato(capo, dal)
    if mandato is None:
        raise ValidationError(
            f"Il {dal:%d/%m/%Y} {capo.nome} {capo.cognome} non è in Comitato: un gruppo lo segue "
            "chi ne fa parte."
        )
    al = al or mandato
    if al < dal:
        raise ValidationError("La fine viene prima dell'inizio.")
    if al > mandato:
        raise ValidationError(f"Il suo mandato in Comitato finisce il {mandato:%d/%m/%Y}.")
    in_corso = list(gruppo.tutoraggi.filter(Q(al__gte=F("dal")), al__gte=dal, dal__lte=al))
    if any(t.capo_id == capo.pk for t in in_corso):
        raise ValidationError(f"{capo.nome} {capo.cognome} segue già {gruppo.nome}.")
    if al_posto_di_altri:
        for t in in_corso:
            t.al = dal - UN_GIORNO
            t.save(update_fields=["al"])
    return Tutoraggio.objects.create(
        capo=capo, gruppo=gruppo, dal=dal, al=al, assegnato_da=request.user
    )


@vieta_in_impersonificazione("nomina_zona")
@transaction.atomic
def chiudi_tutor(request, tutoraggio: Tutoraggio) -> None:
    """Da oggi non segue più il gruppo."""
    nomine.verifica_gestore(request.user)
    oggi = timezone.localdate()
    if tutoraggio.al < oggi:
        raise ValidationError("Il tutoraggio è già finito.")
    tutoraggio.al = oggi - UN_GIORNO
    tutoraggio.save(update_fields=["al"])


# --- Mandati passati -------------------------------------------------------


@vieta_in_impersonificazione("nomina_zona")
@transaction.atomic
def aggiungi_mandato(
    request, capo: Capo, tipo: str, dal: datetime.date, al: datetime.date
) -> MandatoPassato:
    nomine.verifica_gestore(request.user)
    if al < dal:
        raise ValidationError("La fine del mandato viene prima dell'inizio.")
    if al >= timezone.localdate():
        raise ValidationError(
            "Qui si inseriscono solo i mandati già finiti: per uno in corso usa la nomina "
            "nell'organigramma, con la sua data di inizio."
        )
    if capo.mandati_passati.filter(dal__lte=al, al__gte=dal).exists():
        raise ValidationError("C'è già un mandato passato in quelle date.")
    mandato = MandatoPassato(capo=capo, tipo=tipo, dal=dal, al=al, inserito_da=request.user)
    mandato.full_clean()
    mandato.save()
    return mandato


@vieta_in_impersonificazione("nomina_zona")
def togli_mandato(request, mandato: MandatoPassato) -> None:
    nomine.verifica_gestore(request.user)
    mandato.delete()


# --- Passaggio di una delega ------------------------------------------------


@vieta_in_impersonificazione("nomina_zona")
@transaction.atomic
def passa_delega(request, nomina_zona: NominaZona, capo: Capo, dal: datetime.date) -> NominaZona:
    """La delega passa a un'altra persona dal giorno `dal`: tutto o niente. Chi la
    lascia finisce il giorno prima; la fine per chi la riceve è quella proposta."""
    nomine.verifica_gestore(request.user)
    nomina_zona = (
        NominaZona.objects.select_for_update(of=("self",))
        .select_related("incarico", "capo__utente")
        .get(pk=nomina_zona.pk)
    )
    oggi = timezone.localdate()
    if nomina_zona.incarico.area != AreaIncarico.DELEGHE:
        raise ValidationError("Si passano così solo le deleghe.")
    if nomina_zona.cessata_il is not None or nomina_zona.futura:
        raise ValidationError("La delega non è in corso.")
    if capo.pk == nomina_zona.capo_id:
        raise ValidationError("Scegli una persona diversa.")
    if dal < oggi:
        raise ValidationError("Il passaggio parte da oggi o da un giorno futuro.")
    fine = durata.proposta(nomina_zona.incarico, capo, dal).fine
    if fine is None:
        raise ValidationError(
            "In continuità ha già raggiunto 6 anni in questa delega: nominalo dalla pagina "
            "della delega, scegliendo la fine."
        )
    if dal <= nomina_zona.data_fine:
        nomine.cessa(request, nomina_zona, oggi if dal == oggi else dal - UN_GIORNO)
    return nomine.nomina(
        request,
        incarico=nomina_zona.incarico,
        capo=capo,
        posto=nomina_zona.posto,
        data_inizio=dal,
        data_fine=fine,
    )
