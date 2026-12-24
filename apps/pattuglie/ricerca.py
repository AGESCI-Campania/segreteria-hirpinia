"""Ricerca dei capi da nominare (D-72): **quinto perimetro** di ricerca soci, da
non unificare con gli altri (CLAUDE.md). Tutti i capi attivi della Zona, Comitato
compreso, con l'ultimo censimento disponibile: a inizio anno quasi nessun gruppo
ha già importato. Solo per chi gestisce l'organigramma; mai recapiti."""

from __future__ import annotations

from django.db.models import F, Q

from apps.anagrafica.models import CensimentoCapo

LIMITE_RISULTATI = 15
MINIMO_CARATTERI = 2


def cerca_capi(testo: str, anno: int) -> list[dict[str, str]]:
    testo = testo.strip()
    if len(testo) < MINIMO_CARATTERI:
        return []
    ultimi = (
        CensimentoCapo.objects.filter(anno_scout__lte=anno, capo__attivo=True)
        .order_by("capo_id", "-anno_scout")
        .distinct("capo_id")
        .values("pk")
    )
    censimenti = (
        CensimentoCapo.objects.filter(pk__in=ultimi)
        .filter(
            Q(capo__nome__icontains=testo)
            | Q(capo__cognome__icontains=testo)
            | Q(capo__codice_socio__icontains=testo)
            | Q(gruppo__nome__icontains=testo)
        )
        .annotate(cognome=F("capo__cognome"), nome=F("capo__nome"))
        .select_related("gruppo")
        .order_by("cognome", "nome")[:LIMITE_RISULTATI]
    )
    return [
        {
            "codice_socio": c.capo_id,
            "nome": c.nome,
            "cognome": c.cognome,
            "gruppo": c.gruppo.nome,
            "gruppo_codice": c.gruppo_id,
        }
        for c in censimenti
    ]
