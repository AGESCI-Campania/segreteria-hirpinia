"""Chi fa parte di pattuglie, Consiglio, Comitato e Comitato Allargato (D-72): unico punto per
calcolarlo, a qualunque data, e per scriverne lo storico.

- Pattuglia di branca e, in Consiglio, capigruppo e assistenti di gruppo: dalle
  autorizzazioni, con `ricalcola()`, che chiude e apre righe datate.
- Pattuglia di incarico: componenti scelti a mano (`aggiungi()`, `togli()`).
- Incaricati, Comitato e invitati: dalle nomine dell'organigramma, che hanno già
  le loro date, senza righe proprie."""

from __future__ import annotations

import datetime
from collections.abc import Iterable
from dataclasses import dataclass, field

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Max, Q
from django.utils import timezone

from apps.accounts.models import Utente
from apps.anagrafica.models import (
    Capo,
    CensimentoCapo,
    FunzioneIncarico,
    IncaricoUnita,
    OrigineIncarico,
    TrasferimentoCapo,
)
from apps.anagrafica.parser.buonacaccia import AVVISO, AnomaliaRiga
from apps.organizzazione.models import AnnoAssociativo, Gruppo, anno_scout_corrente

from . import modulo
from .models import (
    ComponenteOrgano,
    NominaZona,
    Organo,
    OrigineComponente,
    Partecipazione,
    Qualifica,
    SegretarioOrgano,
    SpostamentoManuale,
    TipoOrgano,
    VersoSpostamento,
)

# Primo anno del modulo: la composizione precedente non esiste, quindi chi
# risulta dalla prima lettura di un gruppo vale dall'inizio di quell'anno
# (data convenzionale, decisa con Andrea). Dopo vale il giorno dell'import.
ANNO_AVVIO = 2027

_QUALIFICHE = {
    FunzioneIncarico.CAPO_GRUPPO: Qualifica.CAPOGRUPPO,
    FunzioneIncarico.AE_GRUPPO: Qualifica.AE_GRUPPO,
}

# (capo, origine, gruppo di servizio, qualifica): i campi del vincolo di
# unicità delle righe aperte.
Chiave = tuple[str, str, str | None, str]


# --- Lettura --------------------------------------------------------------


@dataclass
class Componente:
    capo: Capo
    motivi: list[str] = field(default_factory=list)
    gruppi: list[Gruppo] = field(default_factory=list)
    incaricato: bool = False
    con_voto: bool = True
    capogruppo_di: set[str] = field(default_factory=set)
    # In Consiglio soltanto come Assistente di gruppo: la mailing list lo esclude.
    solo_ae_gruppo: bool = False


def _nomine_dell_organo(organo: Organo, giorno: datetime.date):
    nomine = NominaZona.objects.alla(giorno).select_related("capo", "incarico")
    if organo.tipo == TipoOrgano.CONSIGLIO:
        return nomine.exclude(incarico__partecipa_consiglio=Partecipazione.NO)
    if organo.tipo == TipoOrgano.COMITATO:
        return nomine.exclude(incarico__partecipa_comitato=Partecipazione.NO)
    if organo.tipo == TipoOrgano.ALLARGATO:
        return nomine.filter(
            ~Q(incarico__partecipa_comitato=Partecipazione.NO)
            | Q(incarico__invitato_allargato=True)
        )
    return nomine.filter(incarico__organo=organo)


def componenti_al(organo: Organo, giorno: datetime.date) -> list[Componente]:
    """Una voce per persona, con tutti i motivi per cui ne fa parte. In Consiglio
    e in Comitato ha voto chi ne ha diritto per almeno un motivo. Nell'Allargato
    vale il voto del Comitato: chi è solo invitato non vota."""
    per_capo: dict[str, Componente] = {}
    voti: dict[str, bool] = {}
    per_altro: set[str] = set()

    for n in _nomine_dell_organo(organo, giorno):
        c = per_capo.setdefault(n.capo_id, Componente(n.capo))
        per_altro.add(n.capo_id)
        if n.incarico.nome not in c.motivi:
            c.motivi.append(n.incarico.nome)
        c.incaricato = c.incaricato or organo.e_pattuglia
        partecipa = (
            n.incarico.partecipa_consiglio
            if organo.tipo == TipoOrgano.CONSIGLIO
            else n.incarico.partecipa_comitato
        )
        voti[n.capo_id] = voti.get(n.capo_id, False) or partecipa == Partecipazione.CON_VOTO

    righe = organo.righe.alla(giorno).select_related("capo", "gruppo_servizio")
    for r in righe.order_by("capo", "gruppo_servizio__nome"):
        c = per_capo.setdefault(r.capo_id, Componente(r.capo))
        voti[r.capo_id] = True
        if r.qualifica != Qualifica.AE_GRUPPO:
            per_altro.add(r.capo_id)
        motivo = r.get_qualifica_display() if r.qualifica else ""
        if not motivo and r.origine != OrigineComponente.AUTORIZZAZIONE:
            motivo = r.get_origine_display()
        if r.gruppo_servizio is not None:
            motivo = f"{motivo} · {r.gruppo_servizio.nome}" if motivo else r.gruppo_servizio.nome
            c.gruppi.append(r.gruppo_servizio)
            if r.qualifica == Qualifica.CAPOGRUPPO:
                c.capogruppo_di.add(r.gruppo_servizio.codice)
        if motivo not in c.motivi:
            c.motivi.append(motivo)

    for codice, c in per_capo.items():
        c.con_voto = organo.e_pattuglia or voti[codice]
        c.solo_ae_gruppo = codice not in per_altro
    return sorted(
        per_capo.values(),
        key=lambda c: (not c.incaricato, c.capo.cognome.lower(), c.capo.nome.lower()),
    )


def e_componente(organo: Organo, capo: Capo, giorno: datetime.date) -> bool:
    return (
        organo.righe.alla(giorno).filter(capo=capo).exists()
        or _nomine_dell_organo(organo, giorno).filter(capo=capo).exists()
    )


# --- Calcolo dalle autorizzazioni -----------------------------------------


def anni_di_riferimento(codici: Iterable[str], anno: int) -> dict[str, int]:
    """Regola di inizio anno: per ogni gruppo, l'ultimo anno per cui ha importato
    un'autorizzazione. Contano anche gli incarichi poi cessati: dicono comunque
    che l'autorizzazione di quell'anno è arrivata."""
    return dict(
        IncaricoUnita.objects.filter(
            gruppo_servizio_id__in=codici, anno_scout__lte=anno, origine=OrigineIncarico.IMPORT
        )
        .order_by()
        .values_list("gruppo_servizio_id")
        .annotate(ultimo=Max("anno_scout"))
    )


def _incarichi_validi(anno: int, codici: list[str]) -> list[IncaricoUnita]:
    """Incarichi attivi dell'anno di riferimento di ogni gruppo, più quelli
    manuali successivi. Restano fuori i capi disattivati (D-22) e chi si è poi
    trasferito via da quel gruppo (D-29)."""
    riferimento = anni_di_riferimento(codici, anno)
    trasferiti = {
        (t.capo_id, t.gruppo_origine_id, t.anno_scout)
        for t in TrasferimentoCapo.objects.filter(anno_scout__lte=anno)
    }
    ultimo_trasferimento: dict[tuple[str, str], int] = {}
    for capo_id, gruppo_id, quando in trasferiti:
        chiave = (capo_id, gruppo_id)
        ultimo_trasferimento[chiave] = max(quando, ultimo_trasferimento.get(chiave, 0))

    validi = []
    for i in IncaricoUnita.objects.filter(
        gruppo_servizio_id__in=codici,
        anno_scout__lte=anno,
        cessato_il__isnull=True,
        capo__attivo=True,
    ):
        ultimo = riferimento.get(i.gruppo_servizio_id)
        if i.anno_scout < (ultimo if ultimo is not None else anno):
            continue
        if i.anno_scout < ultimo_trasferimento.get((i.capo_id, i.gruppo_servizio_id), 0):
            continue
        validi.append(i)
    return validi


def capi_dei_gruppi(gruppi: Iterable[str]) -> dict[str, set[str]]:
    """I capi «propri» di uno o più gruppi, con il perché: `censito`, `in servizio`
    o entrambi. Vale l'ultimo censimento disponibile di ogni capo."""
    codici = list(gruppi)
    anno = anno_scout_corrente()
    ultimi = (
        CensimentoCapo.objects.filter(anno_scout__lte=anno, capo__attivo=True)
        .order_by("capo_id", "-anno_scout")
        .distinct("capo_id")
        .values("pk")
    )
    perche: dict[str, set[str]] = {}
    for capo_id in CensimentoCapo.objects.filter(pk__in=ultimi, gruppo_id__in=codici).values_list(
        "capo_id", flat=True
    ):
        perche.setdefault(capo_id, set()).add("censito")
    for incarico in _incarichi_validi(anno, codici):
        perche.setdefault(incarico.capo_id, set()).add("in servizio")
    return perche


def _attesi(organo: Organo) -> set[Chiave]:
    anno = anno_scout_corrente()
    codici = list(
        Gruppo.objects.attivi(anno).filter(is_comitato_zona=False).values_list("codice", flat=True)
    )
    incarichi = _incarichi_validi(anno, codici)
    origine = OrigineComponente.AUTORIZZAZIONE.value

    if organo.tipo == TipoOrgano.CONSIGLIO:
        return {
            (i.capo_id, origine, i.gruppo_servizio_id, _QUALIFICHE[i.funzione].value)  # type: ignore[index]
            for i in incarichi
            if i.funzione in _QUALIFICHE
        }

    attesi: set[Chiave] = {
        (i.capo_id, origine, i.gruppo_servizio_id, "")
        for i in incarichi
        if i.branca == organo.branca
    }
    for s in SpostamentoManuale.objects.filter(
        organo=organo,
        sostituito_il__isnull=True,
        capo__attivo=True,
        gruppo_servizio_id__in=codici,
    ):
        chiave = (s.capo_id, origine, s.gruppo_servizio_id, "")
        if s.verso == VersoSpostamento.ESCE:
            attesi.discard(chiave)
        elif chiave not in attesi:
            attesi.add((s.capo_id, OrigineComponente.SPOSTAMENTO.value, s.gruppo_servizio_id, ""))
    return attesi


def _ingressi_convenzionali() -> dict[str, datetime.date]:
    """Data di ingresso dei gruppi letti per la prima volta, solo nell'anno di
    avvio: gli altri entrano il giorno in cui la composizione cambia."""
    avvio = AnnoAssociativo(anno=ANNO_AVVIO)
    if not avvio.data_inizio <= timezone.localdate() <= avvio.data_fine:
        return {}
    gia_letti = set(ComponenteOrgano.objects.values_list("gruppo_servizio_id", flat=True))
    codici = Gruppo.objects.values_list("codice", flat=True)
    return {codice: avvio.data_inizio for codice in codici if codice not in gia_letti}


@transaction.atomic
def ricalcola(organo: Organo, ingressi: dict[str, datetime.date] | None = None) -> int:
    """Porta le righe aperte alla composizione attesa e restituisce quante ne ha
    cambiate. Idempotente: se nulla cambia non tocca niente, anche se l'import
    ha ricreato gli incarichi."""
    if organo.tipo not in (TipoOrgano.BRANCA, TipoOrgano.CONSIGLIO):
        return 0
    # Serializza due ricalcoli contemporanei.
    organo = Organo.objects.select_for_update().get(pk=organo.pk)
    oggi = timezone.localdate()
    attesi = _attesi(organo)
    aperte = {
        (r.capo_id, r.origine, r.gruppo_servizio_id, r.qualifica): r
        for r in organo.righe.filter(al__isnull=True)
    }
    ingressi = ingressi or {}

    da_chiudere = [aperte[k] for k in aperte.keys() - attesi]
    for riga in da_chiudere:
        riga.al = max(oggi, riga.dal)
        riga.save(update_fields=["al"])
    da_aprire = sorted(attesi - aperte.keys(), key=str)
    for capo_id, origine, gruppo_id, qualifica in da_aprire:
        ComponenteOrgano.objects.create(
            organo=organo,
            capo_id=capo_id,
            origine=origine,
            gruppo_servizio_id=gruppo_id,
            qualifica=qualifica,
            dal=ingressi.get(gruppo_id or "", oggi),
        )
    return len(da_chiudere) + len(da_aprire)


@transaction.atomic
def ricalcola_tutto() -> int:
    """Da chiamare dopo ogni modifica a incarichi, capi attivi o stato dei gruppi,
    nella stessa transazione. Lo rifà anche il comando periodico: l'inizio
    dell'anno associativo cambia la composizione senza che nessuno scriva. A
    modulo spento non fa nulla: si riparte da qui quando lo si accende."""
    if not modulo.attivo():
        return 0
    from . import mailing_list

    # Anche a composizione invariata: l'import può aver cambiato le email o i
    # capigruppo senza passare dai segnali.
    mailing_list.segnala()
    ingressi = _ingressi_convenzionali()
    return sum(
        ricalcola(o, ingressi)
        for o in Organo.objects.filter(tipo__in=[TipoOrgano.BRANCA, TipoOrgano.CONSIGLIO])
    )


def su_stato_gruppo(sender, **kwargs) -> None:
    """Segnale su `StatoGruppoAnno`: un gruppo disattivato o riattivato (D-24)
    esce o rientra subito. `organizzazione` non conosce questo modulo."""
    ricalcola_tutto()


# --- Spostamenti manuali di inizio anno -----------------------------------


def _solo_segreteria_e_rdz(utente: Utente) -> None:
    from .permessi import puo_gestire_organigramma

    if not puo_gestire_organigramma(utente):
        raise PermissionDenied("Solo Segreteria, RdZ e amministratori cambiano i componenti.")


@transaction.atomic
def registra_spostamento(
    utente: Utente, *, organo: Organo, capo: Capo, gruppo: Gruppo, verso: str
) -> SpostamentoManuale:
    _solo_segreteria_e_rdz(utente)
    if organo.tipo != TipoOrgano.BRANCA:
        raise ValidationError("Gli spostamenti valgono solo per le pattuglie di branca.")
    if gruppo.is_comitato_zona:
        raise ValidationError("Scegli il gruppo in cui la persona fa servizio.")
    oggi = timezone.localdate()
    presente = organo.righe.alla(oggi).filter(capo=capo, gruppo_servizio=gruppo).exists()
    if verso == VersoSpostamento.ENTRA and presente:
        raise ValidationError("La persona è già in pattuglia per questo gruppo.")
    if verso == VersoSpostamento.ESCE and not presente:
        raise ValidationError("La persona non è in pattuglia per questo gruppo.")
    if not capo.attivo:
        raise ValidationError("La persona non risulta più fra i capi della Zona.")

    aperto = SpostamentoManuale.objects.filter(
        organo=organo, capo=capo, gruppo_servizio=gruppo, sostituito_il__isnull=True
    ).first()
    if aperto is not None:
        aperto.sostituito_il = timezone.now()
        aperto.save(update_fields=["sostituito_il"])
        ricalcola(organo)
        if organo.righe.alla(oggi).filter(capo=capo, gruppo_servizio=gruppo).exists() == (
            verso == VersoSpostamento.ENTRA
        ):
            return aperto  # annullare quello di prima basta
    spostamento = SpostamentoManuale(
        organo=organo,
        capo=capo,
        gruppo_servizio=gruppo,
        verso=verso,
        anno_scout=anno_scout_corrente(),
        registrato_da=utente,
    )
    spostamento.full_clean()
    spostamento.save()
    ricalcola(organo)
    return spostamento


def _spostamenti_sostituiti(anni_per_gruppo: dict[str, int]) -> list[SpostamentoManuale]:
    return [
        s
        for s in SpostamentoManuale.objects.filter(
            gruppo_servizio_id__in=anni_per_gruppo, sostituito_il__isnull=True
        ).select_related("capo", "organo")
        if anni_per_gruppo[s.gruppo_servizio_id] >= s.anno_scout
    ]


def avvisi_spostamenti(anni_per_gruppo: dict[str, int]) -> list[AnomaliaRiga]:
    """Per l'anteprima dell'import: che cosa verrà sostituito (come D-32)."""
    if not modulo.attivo():
        return []
    return [
        AnomaliaRiga(
            0,
            AVVISO,
            "Pattuglia",
            f"{s.capo.nome} {s.capo.cognome}: lo spostamento registrato a mano "
            f"({s.get_verso_display().lower()}, {s.organo}) verrà sostituito "
            "dall'autorizzazione importata.",
            s.capo_id,
        )
        for s in _spostamenti_sostituiti(anni_per_gruppo)
    ]


def dopo_import_autorizzazioni(anni_per_gruppo: dict[str, int]) -> None:
    SpostamentoManuale.objects.filter(
        pk__in=[s.pk for s in _spostamenti_sostituiti(anni_per_gruppo)]
    ).update(sostituito_il=timezone.now())
    ricalcola_tutto()


# --- Pattuglie di incarico: componenti scelti a mano ----------------------


@transaction.atomic
def aggiungi(utente: Utente, organo: Organo, capo: Capo) -> ComponenteOrgano:
    _solo_segreteria_e_rdz(utente)
    if organo.automatico:
        raise ValidationError("I componenti di questa pattuglia si ricavano da soli.")
    if not capo.attivo:
        raise ValidationError("La persona non risulta più fra i capi della Zona.")
    if organo.righe.filter(capo=capo, al__isnull=True).exists():
        raise ValidationError("La persona è già in pattuglia.")
    return ComponenteOrgano.objects.create(
        organo=organo, capo=capo, origine=OrigineComponente.MANUALE, dal=timezone.localdate()
    )


@transaction.atomic
def togli(utente: Utente, organo: Organo, capo: Capo) -> None:
    _solo_segreteria_e_rdz(utente)
    if organo.automatico:
        raise ValidationError("I componenti di questa pattuglia si ricavano da soli.")
    riga = organo.righe.filter(capo=capo, al__isnull=True).first()
    if riga is None:
        raise ValidationError("La persona non è fra i componenti scelti a mano.")
    riga.al = timezone.localdate()
    riga.save(update_fields=["al"])


# --- Segretari ------------------------------------------------------------


def segretari_al(organo: Organo, giorno: datetime.date) -> list[SegretarioOrgano]:
    """Solo chi è ancora componente: uscendo dalla pattuglia si perde anche la
    segreteria, senza che nessuno debba toglierla."""
    dentro = {c.capo.pk for c in componenti_al(organo, giorno)}
    return [s for s in organo.segretari.alla(giorno).select_related("capo") if s.capo_id in dentro]


@transaction.atomic
def nomina_segretario(utente: Utente, organo: Organo, capo: Capo) -> SegretarioOrgano:
    from .permessi import puo_nominare_segretari

    if not puo_nominare_segretari(utente, organo):
        raise PermissionDenied("I segretari li nominano gli incaricati, gli RdZ e la Segreteria.")
    oggi = timezone.localdate()
    if not e_componente(organo, capo, oggi):
        raise ValidationError("Un segretario si sceglie fra i componenti.")
    esistente = organo.segretari.filter(capo=capo, al__isnull=True).first()
    if esistente is not None:
        raise ValidationError("È già segretario.")
    return SegretarioOrgano.objects.create(organo=organo, capo=capo, nominato_da=utente, dal=oggi)


def revoca_segretario(utente: Utente, segretario: SegretarioOrgano) -> None:
    from .permessi import puo_nominare_segretari

    if not puo_nominare_segretari(utente, segretario.organo):
        raise PermissionDenied("I segretari li nominano gli incaricati, gli RdZ e la Segreteria.")
    if segretario.al is None:
        segretario.al = timezone.localdate()
        segretario.save(update_fields=["al"])
