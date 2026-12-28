"""Presenze alle riunioni (D-72): chi era convocato, chi c'era e chi può saperlo."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q, QuerySet
from django.utils import timezone

from apps.accounts.models import Utente
from apps.anagrafica.models import Capo

from . import composizione
from .models import (
    Appuntamento,
    EsitoPresenza,
    NominaZona,
    Organo,
    Presenza,
    Qualifica,
    StatoAppuntamento,
    TipoOrgano,
)
from .permessi import (
    capo_collegato,
    gruppi_da_capogruppo,
    organi_di_un_altro_ruolo,
    puo_gestire,
    vede_tutta_la_zona,
)
from .riunioni import verifica_gestore


def convocati(riunione: Appuntamento) -> list[Capo]:
    """A riunione svolta, l'elenco registrato; prima, i componenti a quella data."""
    registrate = [p.capo for p in riunione.presenze.select_related("capo")]
    if registrate:
        return registrate
    componenti = composizione.componenti_al(riunione.organo, riunione.giorno)
    return sorted((c.capo for c in componenti), key=lambda c: (c.cognome.lower(), c.nome.lower()))


@transaction.atomic
def segna(utente: Utente, riunione: Appuntamento, esiti: dict[str, str]) -> None:
    """Registra presenti e assenti di tutti i convocati: la riunione è svolta."""
    verifica_gestore(utente, riunione.organo)
    riunione = Appuntamento.objects.select_for_update().get(pk=riunione.pk)
    if not riunione.e_riunione:
        raise ValidationError("Un evento non ha presenze.")
    if riunione.annullata:
        raise ValidationError("La riunione è annullata.")
    if riunione.giorno > timezone.localdate():
        raise ValidationError("La riunione non si è ancora svolta.")
    # Import locale: `verbali` serve a questa sola regola.
    from .verbali import verifica_modificabile

    verifica_modificabile(riunione)
    attesi = convocati(riunione)
    if not attesi:
        raise ValidationError("Nessun componente risulta convocato a questa riunione.")
    mancanti = [c for c in attesi if esiti.get(c.pk) not in EsitoPresenza.values]
    if mancanti:
        nomi = ", ".join(f"{c.nome} {c.cognome}" for c in mancanti[:5])
        altri = f" e altri {len(mancanti) - 5}" if len(mancanti) > 5 else ""
        raise ValidationError(f"Segna presente o assente per tutti. Mancano: {nomi}{altri}.")
    registrate = {p.capo_id: p for p in riunione.presenze.all()}
    for capo in attesi:
        presenza = registrate.get(capo.pk)
        if presenza is None:
            Presenza.objects.create(appuntamento=riunione, capo=capo, esito=esiti[capo.pk])
        elif presenza.esito != esiti[capo.pk]:
            presenza.esito = esiti[capo.pk]
            presenza.save(update_fields=["esito"])
    if not riunione.svolta:
        riunione.stato = StatoAppuntamento.SVOLTA
        riunione.save(update_fields=["stato"])


# --- Presenza effettiva: regola degli incaricati di branca ----------------


@dataclass(frozen=True)
class Effettiva:
    presenza: Presenza
    presente: bool
    # La pattuglia di cui è incaricato e in cui era presente negli stessi orari.
    come_incaricato_di: Organo | None = None

    @property
    def descrizione(self) -> str:
        if self.come_incaricato_di is not None:
            return f"Presente come IABZ della {self.come_incaricato_di}"
        return "Presente" if self.presente else "Assente"


def effettive(presenze: Iterable[Presenza]) -> list[Effettiva]:
    """Le pattuglie di branca si riuniscono in contemporanea: un IABZ assente
    alla pattuglia in cui fa servizio risulta presente se, negli stessi orari,
    era presente a quella di cui è incaricato. Sempre derivato, mai scritto: se
    l'altra riunione cambia, cambia anche questo."""
    presenze = list(presenze)
    assenti = [
        p
        for p in presenze
        if p.esito == EsitoPresenza.ASSENTE and p.appuntamento.organo.tipo == TipoOrgano.BRANCA
    ]
    altrove: dict[str, list[Presenza]] = defaultdict(list)
    incarichi: dict[str, list[NominaZona]] = defaultdict(list)
    if assenti:
        capi = {p.capo_id for p in assenti}
        for n in NominaZona.objects.filter(
            capo__in=capi, incarico__organo__tipo=TipoOrgano.BRANCA
        ).select_related("incarico__organo"):
            incarichi[n.capo_id].append(n)
        for p in Presenza.objects.filter(
            capo__in=list(incarichi),
            esito=EsitoPresenza.PRESENTE,
            appuntamento__stato=StatoAppuntamento.SVOLTA,
            appuntamento__organo__tipo=TipoOrgano.BRANCA,
        ).select_related("appuntamento__organo"):
            altrove[p.capo_id].append(p)

    def pattuglia_propria(assenza: Presenza) -> Organo | None:
        qui = assenza.appuntamento
        for p in altrove[assenza.capo_id]:
            la = p.appuntamento
            if la.organo_id == qui.organo_id or la.inizio >= qui.fine or la.fine <= qui.inizio:
                continue
            if any(
                n.incarico.organo_id == la.organo_id and n.in_carica_il(la.giorno)
                for n in incarichi[assenza.capo_id]
            ):
                return la.organo
        return None

    da_controllare = {p.pk for p in assenti}
    risultato = []
    for p in presenze:
        organo = pattuglia_propria(p) if p.pk in da_controllare else None
        risultato.append(
            Effettiva(p, p.esito == EsitoPresenza.PRESENTE or organo is not None, organo)
        )
    return risultato


# --- Chi vede le presenze di chi -------------------------------------------


def presenze_visibili(utente: Utente) -> QuerySet[Presenza]:
    """Comitato, Segreteria e RdZ: tutte. Chi gestisce una pattuglia: le sue. Un
    capogruppo: quelle dei propri capi e, in Consiglio, quelle dei capigruppo
    del suo gruppo. Gli altri: solo le proprie, meno quelle degli organi che si
    vedono con un altro ruolo (D-73)."""
    tutte = Presenza.objects.select_related("appuntamento__organo", "capo")
    if vede_tutta_la_zona(utente):
        return tutte
    filtro = Q(
        appuntamento__organo__in=[o.pk for o in Organo.objects.all() if puo_gestire(utente, o)]
    )
    capo = capo_collegato(utente)
    if capo is not None:
        filtro |= Q(capo=capo) & ~Q(appuntamento__organo__in=organi_di_un_altro_ruolo(utente))
    gruppi = gruppi_da_capogruppo(utente)
    if gruppi:
        propri = composizione.capi_dei_gruppi(gruppi)
        filtro |= Q(
            appuntamento__organo__tipo__in=[TipoOrgano.BRANCA, TipoOrgano.INCARICO],
            capo__in=list(propri),
        )
        filtro |= Q(
            appuntamento__organo__tipo=TipoOrgano.CONSIGLIO,
            capo__in=list(capigruppo(gruppi)),
        )
    return tutte.filter(filtro)


def capigruppo(gruppi: Iterable[str]) -> set[str]:
    """Capigruppo in carica: si ricavano dal Consiglio, non dall'utente, che può
    usare l'account del gruppo."""
    return set(
        Organo.objects.get(tipo=TipoOrgano.CONSIGLIO)
        .righe.alla(timezone.localdate())
        .filter(qualifica=Qualifica.CAPOGRUPPO, gruppo_servizio__in=list(gruppi))
        .values_list("capo_id", flat=True)
    )
