"""Quanto dura un incarico di Zona: la fine da proporre e gli anni già fatti in
continuità. Decisioni di Andrea del 29/12/2026.

- Un mandato dura al massimo 4 anni, e in continuità si arriva a 6: la fine
  proposta è quanto manca a 6 anni, con un massimo di 4.
- C'è continuità se il periodo prima è finito da meno di 6 mesi.
- Per RdZ e membri eletti del Comitato gli anni si sommano fra loro, compresi i
  mandati di prima della piattaforma (`MandatoPassato`). Oltre i 6 c'è un avviso.
- L'Assistente Ecclesiastico ha mandati di 3 anni, rinnovabili senza limiti.
- Per la delega di chi è in Comitato si propone la fine del suo mandato e, in
  alternativa, la durata della delega come se il mandato non ci fosse: può finire
  anche dopo.

Qui si propone e si avvisa soltanto: chi nomina può scegliere altre date."""

from __future__ import annotations

import calendar
import datetime
from collections.abc import Iterable
from dataclasses import dataclass

from apps.anagrafica.models import Capo

from .models import AreaIncarico, IncaricoZona, MandatoPassato, NominaZona, RuoloInZona

MESI_MANDATO = 48
MESI_MASSIMI = 72
MESI_ASSISTENTE = 36
MESI_CONTINUITA = 6
RUOLI_CHE_SI_SOMMANO = (RuoloInZona.RDZ, RuoloInZona.MCZ)

Date = tuple[datetime.date, datetime.date]
UN_GIORNO = datetime.timedelta(days=1)


@dataclass(frozen=True)
class Durata:
    mesi: int = 0
    giorni: int = 0

    def __bool__(self) -> bool:
        return bool(self.mesi or self.giorni)

    def __add__(self, altra: Durata) -> Durata:
        return Durata(self.mesi + altra.mesi, self.giorni + altra.giorni)

    def __str__(self) -> str:
        mesi = self.mesi + self.giorni // 30
        anni, mesi = divmod(mesi, 12)
        parti = []
        if anni:
            parti.append("1 anno" if anni == 1 else f"{anni} anni")
        if mesi:
            parti.append("1 mese" if mesi == 1 else f"{mesi} mesi")
        return " e ".join(parti) or "meno di un mese"


@dataclass(frozen=True)
class Proposta:
    fine: datetime.date | None
    nota: str = ""
    # Le date fra cui scegliere, ognuna con il suo motivo, se sono più di una.
    scelte: tuple[tuple[str, datetime.date], ...] = ()


def sposta(data: datetime.date, mesi: int) -> datetime.date:
    """Lo stesso giorno dopo `mesi` mesi; il 29 febbraio diventa 28 se non c'è."""
    anno, mese = divmod(data.year * 12 + data.month - 1 + mesi, 12)
    if anno > datetime.MAXYEAR:
        return datetime.date.max
    giorno = min(data.day, calendar.monthrange(anno, mese + 1)[1])
    return datetime.date(anno, mese + 1, giorno)


def _fra(inizio: datetime.date, fine: datetime.date) -> Durata:
    mesi = (fine.year - inizio.year) * 12 + fine.month - inizio.month
    if sposta(inizio, mesi) > fine:
        mesi -= 1
    return Durata(mesi, (fine - sposta(inizio, mesi)).days)


def si_somma(incarico: IncaricoZona) -> bool:
    return incarico.ruolo_tipo in RUOLI_CHE_SI_SOMMANO


def _periodi(capo: Capo, incarico: IncaricoZona) -> list[Date]:
    """Quando il capo ha avuto questo incarico, in qualunque anno associativo."""
    nomine = NominaZona.objects.filter(capo=capo)
    passati: Iterable[MandatoPassato] = ()
    if si_somma(incarico):
        nomine = nomine.filter(incarico__ruolo_tipo__in=RUOLI_CHE_SI_SOMMANO)
        passati = MandatoPassato.objects.filter(capo=capo)
    else:
        nomine = nomine.filter(incarico__in=incarico.in_ogni_anno())
    periodi = [
        (n.data_inizio, min(n.data_fine, n.cessata_il or n.data_fine))
        for n in nomine
        if not n.mai_iniziata
    ]
    return sorted(periodi + [(m.dal, m.al) for m in passati])


def _uniti(periodi: Iterable[Date]) -> list[Date]:
    """Senza sovrapposizioni: la stessa nomina riportata nell'anno dopo, o due
    incarichi insieme, contano una volta sola."""
    uniti: list[Date] = []
    for inizio, fine in periodi:
        if uniti and inizio <= uniti[-1][1]:
            uniti[-1] = (uniti[-1][0], max(uniti[-1][1], fine))
        else:
            uniti.append((inizio, fine))
    return uniti


def gia_fatto(capo: Capo, incarico: IncaricoZona, inizio: datetime.date) -> Durata:
    """Gli anni in continuità con un incarico che parte il giorno `inizio`."""
    # L'ultimo giorno è compreso: il periodo arriva fino al giorno dopo.
    prima = [
        (dal, min(al + UN_GIORNO, inizio)) for dal, al in _periodi(capo, incarico) if dal < inizio
    ]
    totale, seguente = Durata(), inizio
    for dal, dopo in reversed(_uniti(prima)):
        if sposta(dopo - UN_GIORNO, MESI_CONTINUITA) <= seguente:
            break
        totale += _fra(dal, dopo)
        seguente = dal
    return totale


def _limite(inizio: datetime.date, fatto: Durata) -> datetime.date:
    """Il giorno in cui si arriva a 6 anni."""
    return sposta(inizio, MESI_MASSIMI - fatto.mesi) - datetime.timedelta(days=fatto.giorni)


def fine_mandato(
    capo: Capo, giorno: datetime.date, *, escluse: Iterable[int] = ()
) -> datetime.date | None:
    """L'ultimo giorno in Comitato di chi ne fa parte il giorno `giorno`, contando
    anche il mandato che segue senza interruzioni. `None` se non è in Comitato."""
    nomine = NominaZona.objects.filter(
        capo=capo, incarico__area=AreaIncarico.COMITATO, cessata_il__isnull=True
    ).exclude(pk__in=list(escluse))
    fine = None
    for n in nomine.order_by("data_inizio"):
        if (
            n.data_inizio <= (giorno if fine is None else fine + UN_GIORNO)
            and n.data_fine >= giorno
        ):
            fine = max(fine or n.data_fine, n.data_fine)
    return fine


def proposta(incarico: IncaricoZona, capo: Capo | None, inizio: datetime.date) -> Proposta:
    if incarico.ruolo_tipo == RuoloInZona.AEZ:
        return Proposta(sposta(inizio, MESI_ASSISTENTE))
    if capo is None:
        return Proposta(sposta(inizio, MESI_MANDATO))
    da_sola = _proposta_da_sola(incarico, capo, inizio)
    if incarico.area != AreaIncarico.DELEGHE:
        return da_sola
    mandato = fine_mandato(capo, inizio)
    if mandato is None:
        return da_sola
    nota = f"Il suo mandato in Comitato finisce il {mandato:%d/%m/%Y}. {da_sola.nota}".strip()
    if da_sola.fine is None or da_sola.fine == mandato:
        return Proposta(mandato, nota)
    return Proposta(
        mandato,
        nota,
        (("Con il mandato in Comitato", mandato), ("Con la durata della delega", da_sola.fine)),
    )


def _proposta_da_sola(incarico: IncaricoZona, capo: Capo, inizio: datetime.date) -> Proposta:
    """4 anni, e 6 in continuità, senza guardare gli altri incarichi."""
    fatto = gia_fatto(capo, incarico, inizio)
    if not fatto:
        return Proposta(sposta(inizio, MESI_MANDATO))
    limite = _limite(inizio, fatto)
    if limite <= inizio:
        return Proposta(None, f"In continuità ha già fatto {fatto}: scegli tu la fine.")
    return Proposta(
        min(sposta(inizio, MESI_MANDATO), limite),
        f"In continuità ha già fatto {fatto}: il massimo è 4 anni per mandato e 6 in tutto.",
    )


def avvisi(
    incarico: IncaricoZona, capo: Capo, inizio: datetime.date, fine: datetime.date
) -> list[str]:
    if not si_somma(incarico) or fine < inizio:
        return []
    testi = []
    if fine > sposta(inizio, MESI_MANDATO):
        testi.append("Il mandato dura più di 4 anni.")
    fatto = gia_fatto(capo, incarico, inizio)
    if fine > _limite(inizio, fatto):
        testi.append(
            f"Con questa nomina arriva a {fatto + _fra(inizio, fine)} in continuità, sommando "
            "Comitato e Responsabile di Zona: il massimo è 6 anni."
        )
    return testi
