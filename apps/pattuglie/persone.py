"""Deleghe, gruppi in tutoraggio e mandati passati di chi è in Comitato: la sua
scheda e la revisione annuale. Decisioni di Andrea del 29/12/2026.

Le deleghe restano nomine: si scrivono solo con `nomine.nomina()` e `nomine.cessa()`.
I tutoraggi sono informativi e non aprono accessi. Un gruppo ha un solo tutor alla
volta; finiscono con l'anno associativo, o prima con il mandato in Comitato (li
accorcia anche `nomine.cessa()`)."""

from __future__ import annotations

import datetime
import functools
from collections.abc import Iterable
from dataclasses import dataclass, field

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from apps.accounts.audit import vieta_in_impersonificazione
from apps.anagrafica.models import Capo
from apps.anagrafica.sesso import sesso_da_capo
from apps.organizzazione.models import (
    AnnoAssociativo,
    Gruppo,
    anno_scout_corrente,
    anno_scout_del,
)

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


def tutor_attuali() -> dict[str, Capo]:
    """Chi segue ogni gruppo in questo anno associativo, o comincerà a seguirlo."""
    fine = AnnoAssociativo(anno=anno_scout_corrente()).data_fine
    attuali: dict[str, Capo] = {}
    for t in _tutoraggi_aperti().filter(dal__lte=fine).order_by("dal", "pk"):
        attuali.setdefault(t.gruppo_id, t.capo)
    return attuali


def fine_tutoraggio(capo: Capo, dal: datetime.date) -> datetime.date | None:
    """L'ultimo giorno di un tutoraggio che parte il giorno `dal`: la chiusura
    dell'anno associativo, o la fine del mandato se viene prima. `None` se quel
    giorno la persona non è in Comitato."""
    mandato = durata.fine_mandato(capo, dal)
    if mandato is None:
        return None
    return min(mandato, AnnoAssociativo(anno=anno_scout_del(dal)).data_fine)


# --- Tabella dei tutor di un anno ------------------------------------------


def data_proposta(anno: int) -> datetime.date:
    return max(timezone.localdate(), AnnoAssociativo(anno=anno).data_inizio)


@dataclass
class RigaTutor:
    """Un gruppo nella tabella di un anno: il tutor salvato o, se non ne ha avuto
    nessuno, la proposta di confermare quello dell'anno prima."""

    gruppo: Gruppo
    dal: datetime.date
    al: datetime.date | None = None
    # In corso o futuri, in ordine di inizio: la riga mostra l'ultimo.
    aperti: list[Tutoraggio] = field(default_factory=list)
    proposta: Capo | None = None
    fine_mandato: bool = False

    @property
    def tutoraggio(self) -> Tutoraggio | None:
        return self.aperti[-1] if self.aperti else None

    @property
    def precedente(self) -> Tutoraggio | None:
        """Chi segue il gruppo finché non comincia quello della riga."""
        return self.aperti[-2] if len(self.aperti) > 1 else None

    @property
    def capo(self) -> Capo | None:
        return self.tutoraggio.capo if self.tutoraggio else self.proposta

    @property
    def visto(self) -> str:
        """Che cosa c'era di salvato quando la pagina è stata mostrata."""
        t = self.tutoraggio
        return f"{t.pk}:{t.capo_id}:{t.dal.isoformat()}" if t else ""


def tabella_tutor(anno: int) -> list[RigaTutor]:
    oggi = timezone.localdate()
    questo = AnnoAssociativo(anno=anno)
    per_gruppo: dict[str, list[Tutoraggio]] = {}
    tutoraggi = Tutoraggio.objects.filter(
        dal__range=(AnnoAssociativo(anno=anno - 1).data_inizio, questo.data_fine)
    ).select_related("capo", "gruppo")
    for t in tutoraggi.order_by("dal", "pk"):
        per_gruppo.setdefault(t.gruppo_id, []).append(t)

    # Una lettura del mandato per persona e data, non per gruppo.
    fine = functools.cache(fine_tutoraggio)
    mandato = functools.cache(durata.fine_mandato)
    righe = []
    for gruppo in gruppi_seguibili():
        tutti = per_gruppo.get(gruppo.pk, [])
        dell_anno = [t for t in tutti if t.dal >= questo.data_inizio]
        riga = RigaTutor(gruppo, data_proposta(anno))
        riga.aperti = [t for t in dell_anno if t.al >= t.dal and t.al >= oggi]
        if salvato := riga.tutoraggio:
            riga.dal, riga.al = salvato.dal, salvato.al
            limite = salvato.al
            riga.fine_mandato = (
                limite < questo.data_fine and mandato(salvato.capo, limite) == limite
            )
        elif not dell_anno:
            prima = [t for t in tutti if t.al >= t.dal]
            if prima and (al := fine(prima[-1].capo, riga.dal)):
                riga.proposta, riga.al = prima[-1].capo, al
                riga.fine_mandato = al < questo.data_fine
        righe.append(riga)
    return righe


def candidati_tutor(anno: int, righe: Iterable[RigaTutor]) -> list[Capo]:
    """Chi è in Comitato in qualche giorno dell'anno, da oggi in poi (se lo è alla
    data scelta lo controlla il salvataggio), più chi compare già in una riga."""
    in_comitato = NominaZona.objects.filter(
        incarico__area=AreaIncarico.COMITATO,
        cessata_il__isnull=True,
        data_inizio__lte=AnnoAssociativo(anno=anno).data_fine,
        data_fine__gte=data_proposta(anno),
    ).values("capo")
    capi = {c.pk: c for c in Capo.objects.filter(pk__in=in_comitato)}
    capi.update({r.capo.pk: r.capo for r in righe if r.capo})
    return sorted(capi.values(), key=lambda c: (c.cognome.lower(), c.nome.lower()))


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


def _sovrapposti(gruppo: Gruppo, dal: datetime.date, al: datetime.date):
    return gruppo.tutoraggi.filter(Q(al__gte=F("dal")), al__gte=dal, dal__lte=al)


def _fai_posto(tutoraggi: Iterable[Tutoraggio], dal: datetime.date) -> None:
    """Chi c'era smette il giorno prima di `dal`; chi doveva cominciare da quel
    giorno in poi è annullato (`al` prima di `dal`)."""
    for t in tutoraggi:
        t.al = max(t.dal, dal) - UN_GIORNO
        t.save(update_fields=["al"])


def _non_in_comitato(capo: Capo, giorno: datetime.date) -> ValidationError:
    return ValidationError(
        f"Il {giorno:%d/%m/%Y} {capo.nome} {capo.cognome} non è in Comitato: un gruppo lo segue "
        "chi ne fa parte."
    )


@vieta_in_impersonificazione("nomina_zona")
@transaction.atomic
def assegna_tutor(request, capo: Capo, gruppo: Gruppo, dal: datetime.date) -> Tutoraggio:
    """Dal giorno `dal` il gruppo lo segue `capo`, al posto di chiunque altro."""
    nomine.verifica_gestore(request.user)
    gruppo = Gruppo.objects.select_for_update().get(pk=gruppo.pk)
    if gruppo.is_comitato_zona:
        raise ValidationError("Il Comitato di Zona non ha un tutor.")
    al = fine_tutoraggio(capo, dal)
    if al is None:
        raise _non_in_comitato(capo, dal)
    sovrapposti = _sovrapposti(gruppo, dal, al)
    if sovrapposti.filter(capo=capo).exists():
        raise ValidationError(f"{capo.nome} {capo.cognome} segue già {gruppo.nome}.")
    _fai_posto(sovrapposti, dal)
    return Tutoraggio.objects.create(
        capo=capo, gruppo=gruppo, dal=dal, al=al, assegnato_da=request.user
    )


def _correggi_partenza(tutoraggio: Tutoraggio, dal: datetime.date) -> None:
    al = fine_tutoraggio(tutoraggio.capo, dal)
    if al is None:
        raise _non_in_comitato(tutoraggio.capo, dal)
    altri = _sovrapposti(tutoraggio.gruppo, dal, al).exclude(pk=tutoraggio.pk)
    _fai_posto(altri, dal)
    tutoraggio.dal, tutoraggio.al = dal, al
    tutoraggio.save(update_fields=["dal", "al"])


@dataclass(frozen=True)
class SceltaTutor:
    """Ciò che arriva da una riga della tabella. `visto` è `RigaTutor.visto`."""

    gruppo: Gruppo
    capo: Capo | None
    dal: datetime.date | None
    visto: str = ""

    @property
    def toccata(self) -> bool:
        if not self.visto:
            return self.capo is not None
        dal = self.dal.isoformat() if self.dal else ""
        return self.visto.split(":")[1:] != [self.capo.pk if self.capo else "", dal]


class ErroriTutor(Exception):
    def __init__(self, per_gruppo: dict[str, ValidationError]):
        super().__init__(per_gruppo)
        self.per_gruppo = per_gruppo


def _salva_riga(request, anno: int, riga: RigaTutor, scelta: SceltaTutor) -> bool:
    """`True` se ha cambiato qualcosa."""
    t, capo, dal = riga.tutoraggio, scelta.capo, scelta.dal
    if not scelta.toccata or (t is None and capo is None):
        return False
    if t and capo and (capo.pk, dal) == (t.capo_id, t.dal):
        return False
    if scelta.visto != riga.visto:
        ora = f"{t.capo.nome} {t.capo.cognome} dal {t.dal:%d/%m/%Y}" if t else "nessun tutor"
        raise ValidationError(
            f"Nel frattempo questa riga è cambiata: ora risulta {ora}. Controlla e salva di nuovo."
        )
    if capo is None:
        for aperto in riga.aperti:
            chiudi_tutor(request, aperto)
        return True
    if dal is None:
        raise ValidationError("Scegli la data di partenza.")
    if anno_scout_del(dal) != anno:
        questo = AnnoAssociativo(anno=anno)
        raise ValidationError(
            f"La data di partenza va dal {questo.data_inizio:%d/%m/%Y} al "
            f"{questo.data_fine:%d/%m/%Y}."
        )
    if t and t.capo_id == capo.pk:
        _correggi_partenza(t, dal)
    else:
        assegna_tutor(request, capo, riga.gruppo, dal)
    return True


@vieta_in_impersonificazione("nomina_zona")
@transaction.atomic
def salva_tutor(request, anno: int, scelte: Iterable[SceltaTutor]) -> int:
    """Salva la tabella di un anno: tutto o niente, solo le righe cambiate.
    Restituisce quante sono."""
    nomine.verifica_gestore(request.user)
    scelte = list(scelte)
    # Sempre nello stesso ordine, perché due salvataggi insieme non si blocchino.
    list(
        Gruppo.objects.select_for_update()
        .filter(pk__in=[s.gruppo.pk for s in scelte])
        .order_by("pk")
    )
    righe = {r.gruppo.pk: r for r in tabella_tutor(anno)}
    cambiate = 0
    errori: dict[str, ValidationError] = {}
    for scelta in scelte:
        try:
            with transaction.atomic():
                cambiate += _salva_riga(request, anno, righe[scelta.gruppo.pk], scelta)
        except ValidationError as errore:
            errori[scelta.gruppo.pk] = errore
    if errori:
        raise ErroriTutor(errori)
    return cambiate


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
