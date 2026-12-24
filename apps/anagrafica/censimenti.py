"""Censimento di riferimento di un capo per un anno (D-72)."""

from __future__ import annotations

from .models import Capo, CensimentoCapo


def ultimo_censimento(capo: Capo, anno: int) -> CensimentoCapo | None:
    """Censimento dell'anno o, se manca (a inizio anno i gruppi non hanno ancora
    importato), l'ultimo precedente. Mai uno successivo."""
    return (
        CensimentoCapo.objects.filter(capo=capo, anno_scout__lte=anno)
        .select_related("gruppo")
        .order_by("-anno_scout")
        .first()
    )
