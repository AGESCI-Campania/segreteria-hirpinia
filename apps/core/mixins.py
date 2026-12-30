"""Estensione del breadcrumb per pagine "figlie" non presenti nel menu (es.
`gruppo_gestione/<codice>/`): `apps.core.context_processors.breadcrumb` legge
`breadcrumb_extra` da `request.resolver_match.func.view_class` quando il path
non combacia con nessuna voce di `sezioni_menu`. Non tocca il comportamento
delle altre pagine: senza questo mixin il breadcrumb resta invariato."""

from __future__ import annotations

from django.http import HttpRequest
from django.urls import reverse


class BreadcrumbExtraMixin:
    """Una vista che eredita da questo mixin implementa `breadcrumb_extra()`
    (classmethod, riceve la `request` per leggere `resolver_match.kwargs`)
    restituendo gli item da accodare dopo "Home" — mai un rimpiazzo completo,
    solo un'estensione."""

    @classmethod
    def breadcrumb_extra(cls, request: HttpRequest) -> list[dict]:
        raise NotImplementedError


def passo(etichetta: str, url_name: str = "", *args) -> dict:
    """Un passo del percorso. Senza `url_name` non è un link: una sezione, la
    pagina corrente o una pagina che chi guarda non può aprire."""
    voce = {"label": etichetta}
    if url_name:
        voce["url"] = reverse(url_name, args=args)
    return voce


class PercorsoMixin(BreadcrumbExtraMixin):
    """Percorso fisso: in `percorso` i passi, ciascuno `(etichetta,)` oppure
    `(etichetta, nome_url)`."""

    percorso: tuple[tuple[str, ...], ...] = ()

    @classmethod
    def breadcrumb_extra(cls, request: HttpRequest) -> list[dict]:
        return [passo(*voce) for voce in cls.percorso]
