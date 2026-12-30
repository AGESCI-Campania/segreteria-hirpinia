"""Chi è presente in un gruppo e con quale incarico, a cavallo fra due anni (D-75).

Autorizzazione e ricerca soci arrivano in momenti diversi: per ogni gruppo vale
l'ultimo anno per cui è arrivata un'autorizzazione, per ogni capo l'ultimo
censimento disponibile, provvisorio compreso."""

from __future__ import annotations

from collections.abc import Collection, Iterable

from django.db.models import Max, QuerySet

from apps.organizzazione.models import anno_scout_corrente

from .models import (
    CensimentoCapo,
    FunzioneIncarico,
    IncaricoEsterno,
    IncaricoUnita,
    OrigineIncarico,
)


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


def ultimi_censimenti(anno: int) -> QuerySet[CensimentoCapo]:
    """L'ultimo censimento, fino ad `anno`, di ogni capo attivo."""
    ultimi = (
        CensimentoCapo.objects.filter(anno_scout__lte=anno, capo__attivo=True)
        .order_by("capo_id", "-anno_scout")
        .distinct("capo_id")
        .values("pk")
    )
    return CensimentoCapo.objects.filter(pk__in=ultimi)


def incarichi_in_vigore(codici: Collection[str], anno: int) -> dict[str, list[IncaricoUnita]]:
    """Per ogni capo indicato, gli incarichi che valgono ancora, in un gruppo
    qualunque (D-34), in ordine di unità."""
    incarichi = list(
        IncaricoUnita.objects.filter(
            capo_id__in=codici, anno_scout__lte=anno, cessato_il__isnull=True
        )
        .select_related("gruppo_servizio")
        .order_by("capo_id", "codice_unita", "-anno_scout")
    )
    riferimento = anni_di_riferimento({i.gruppo_servizio_id for i in incarichi}, anno)
    per_capo: dict[str, list[IncaricoUnita]] = {}
    for i in incarichi:
        if i.anno_scout >= riferimento.get(i.gruppo_servizio_id, anno):
            per_capo.setdefault(i.capo_id, []).append(i)
    return per_capo


class GruppiSecondoAutorizzazioni:
    """A parità di anno, per il gruppo di un capo l'autorizzazione vale più della
    ricerca soci, che si aggiorna dopo (D-34, corretta da Andrea il 2026-12-29).

    Il capo cambia gruppo solo se l'autorizzazione del gruppo in cui risulta è
    arrivata e non lo elenca, e lo elenca quella di un solo altro gruppo. Finché
    quella del suo gruppo manca può essere solo servizio altrove; il Comitato di
    Zona non ne ha una, quindi chi è censito lì non si sposta mai.

    `elencati`: codici socio per gruppo delle autorizzazioni che si stanno
    importando; sostituiscono gli incarichi già presenti di quei gruppi."""

    def __init__(self, anno: int, elencati: dict[str, set[str]] | None = None) -> None:
        elencati = elencati or {}
        dell_anno = IncaricoUnita.objects.filter(anno_scout=anno).order_by()
        self._con_autorizzazione = set(elencati) | set(
            dell_anno.filter(origine=OrigineIncarico.IMPORT).values_list(
                "gruppo_servizio_id", flat=True
            )
        )
        self._servizio: dict[str, set[str]] = {}
        self._autorizzati: dict[str, set[str]] = {}
        for capo, gruppo, origine in (
            dell_anno.filter(cessato_il__isnull=True)
            .exclude(gruppo_servizio_id__in=elencati)
            .values_list("capo_id", "gruppo_servizio_id", "origine")
        ):
            self._servizio.setdefault(capo, set()).add(gruppo)
            if origine == OrigineIncarico.IMPORT:
                self._autorizzati.setdefault(capo, set()).add(gruppo)
        for gruppo, codici in elencati.items():
            for capo in codici:
                self._servizio.setdefault(capo, set()).add(gruppo)
                self._autorizzati.setdefault(capo, set()).add(gruppo)

    def altri_gruppi(self, capo_id: str, gruppo: str) -> list[str]:
        """I gruppi in cui il capo risulta al posto di `gruppo`. Uno solo: è il
        suo. Più d'uno: non si può decidere. Nessuno: resta dov'è."""
        if gruppo not in self._con_autorizzazione or gruppo in self._servizio.get(capo_id, ()):
            return []
        return sorted(self._autorizzati.get(capo_id, ()))


def _con_incarico(anno: int, gruppi_esclusi: Collection[str] = ()) -> set[str]:
    """Capi con un incarico che vale ancora, in un gruppo qualunque (D-34), anche
    di un'altra zona o regione (D-78)."""
    incarichi = list(
        IncaricoUnita.objects.filter(anno_scout__lte=anno, cessato_il__isnull=True)
        .exclude(gruppo_servizio_id__in=gruppi_esclusi)
        .order_by()
        .values_list("capo_id", "gruppo_servizio_id", "anno_scout")
    )
    riferimento = anni_di_riferimento({g for _c, g, _a in incarichi}, anno)
    esterni = IncaricoEsterno.objects.in_vigore(anno).values_list("capo_id", flat=True)
    return {c for c, g, a in incarichi if a >= riferimento.get(g, anno)} | set(esterni)


def senza_incarichi(gruppi: Iterable[str], anno: int) -> QuerySet[CensimentoCapo]:
    """Capi attivi dei gruppi indicati che non compaiono con un incarico
    nell'ultima autorizzazione. Un gruppo che non ne ha mai importata una non
    conta: di nessuno si sa ancora l'incarico. Comitato di Zona escluso."""
    con_autorizzazione = anni_di_riferimento(gruppi, anno).keys()
    return (
        ultimi_censimenti(anno)
        .filter(gruppo_id__in=con_autorizzazione, gruppo__is_comitato_zona=False)
        .exclude(capo_id__in=_con_incarico(anno))
        .select_related("capo", "gruppo")
        .order_by("gruppo__nome", "capo__cognome", "capo__nome")
    )


def resteranno_senza_incarichi(
    codici_per_gruppo: dict[str, set[str]], anno: int
) -> list[CensimentoCapo]:
    """Per l'anteprima: chi finirebbe in «Senza incarichi» applicando
    autorizzazioni che elencano, gruppo per gruppo, questi codici socio."""
    nei_pdf = {c for codici in codici_per_gruppo.values() for c in codici}
    return list(
        ultimi_censimenti(anno)
        .filter(gruppo_id__in=codici_per_gruppo, gruppo__is_comitato_zona=False)
        .exclude(capo_id__in=nei_pdf | _con_incarico(anno, codici_per_gruppo.keys()))
        .select_related("capo", "gruppo")
        .order_by("gruppo__nome", "capo__cognome", "capo__nome")
    )


def gruppi_da_capogruppo(capo_id: str) -> frozenset[str]:
    """Gruppi per cui il capo ha oggi il ruolo CG (D-30): quelli dell'anno in corso
    o, finché il suo gruppo non ha importato la nuova autorizzazione, quelli
    dell'ultima. Mai insieme: un capogruppo ha un solo gruppo (D-35)."""
    anno = anno_scout_corrente()
    incarichi = list(
        IncaricoUnita.objects.filter(
            capo_id=capo_id,
            anno_scout__lte=anno,
            funzione=FunzioneIncarico.CAPO_GRUPPO,
            cessato_il__isnull=True,
        )
        .order_by()
        .values_list("gruppo_servizio_id", "anno_scout")
    )
    riferimento = anni_di_riferimento({g for g, _a in incarichi}, anno)
    validi = [(g, a) for g, a in incarichi if a >= riferimento.get(g, anno)]
    piu_recente = max((a for _g, a in validi), default=0)
    return frozenset(g for g, a in validi if a == piu_recente)
