from django.http import HttpRequest
from django.urls import reverse

from apps.accounts.permessi import puo_impersonare_qualcuno
from apps.accounts.ruolo_in_uso import altre_scelte, scelta_in_uso

from . import novita
from .menu import sezione_account, sezione_della_pagina, sezioni_menu
from .models import ImpostazioniPiattaforma
from .versione import versione_app


def menu_principale(request: HttpRequest) -> dict:
    puo_impersonare = request.user.is_authenticated and puo_impersonare_qualcuno(request.user)
    sezioni = sezioni_menu(request.user)
    aperta = sezione_della_pagina(sezioni, request.path)
    altri_ruoli = altre_scelte(request)
    return {
        "sezioni_menu": sezioni,
        "sezione_account": sezione_account(request.user),
        "puo_impersonare": puo_impersonare,
        # La sezione della sidebar aperta al caricamento (le altre partono chiuse).
        "sezione_menu_aperta": aperta.etichetta if aperta else None,
        # «Cambia ruolo» (D-73): solo per chi ne ha più di uno.
        "scelte_ruolo": getattr(request, "scelte_ruolo", []) if altri_ruoli else [],
        "altri_ruoli": altri_ruoli,
        "scelta_in_uso": scelta_in_uso(request) if altri_ruoli else None,
    }


def aggiornamento(request: HttpRequest) -> dict:
    """La versione scritta nella pagina e le novità da mostrare. Una pagina nata da un invio
    non porta la versione: ricaricarla ripeterebbe l'invio, o perderebbe un link che si vede
    una volta sola."""
    if request.method != "GET":
        return {}
    return {
        "versione_app": versione_app(),
        "novita_da_leggere": novita.da_mostrare(request),
    }


def tema_branca(request: HttpRequest) -> dict:
    """Issue #7: sovrascrive `agesci_theme_branca` (iniettato dal context
    processor del tema, registrato prima di questo in TEMPLATES) con la
    preferenza personale dell'utente loggato o, in assenza, con il default di
    sistema — senza toccare mai l'uno o l'altro fra loro. Nessuna delle due
    query legge `ImpostazioniPiattaforma.corrente()` per non forzare una
    `get_or_create()` scrivente ad ogni richiesta."""
    utente = request.user
    if utente.is_authenticated and utente.branca_tema_preferita:
        return {"agesci_theme_branca": utente.branca_tema_preferita}
    default_sistema = (
        ImpostazioniPiattaforma.objects.filter(pk=1)
        .values_list("branca_tema_default", flat=True)
        .first()
    )
    if default_sistema:
        return {"agesci_theme_branca": default_sistema}
    return {}


def breadcrumb(request: HttpRequest) -> dict:
    """Breadcrumb derivato automaticamente dal menu (`sezioni_menu`): sempre
    presente Home, con Sezione › Voce quando `request.path` corrisponde
    esattamente a una voce di menu; la pagina iniziale di un modulo è la
    sezione stessa. Le pagine
    "figlie" non presenti nel menu (dettaglio, creazione, conferma, ecc.)
    mostrano solo Home, salvo che la view implementi `BreadcrumbExtraMixin`
    (`apps/core/mixins.py`): in quel caso si accodano i suoi item —
    un'estensione esplicita, non un secondo meccanismo che duplica la logica
    sezione/voce sopra."""
    if not request.user.is_authenticated:
        return {}
    items = _voci_breadcrumb(request)
    # Sul telefono si mostra una voce sola: l'ultima in cui si può tornare indietro.
    indietro = next((voce for voce in reversed(items[:-1]) if voce.get("url")), None)
    return {"breadcrumb_items": items, "breadcrumb_indietro": indietro}


def _voci_breadcrumb(request: HttpRequest) -> list[dict]:
    items: list[dict] = [{"label": "Home", "url": reverse("core:home")}]
    account = sezione_account(request.user)
    for sezione in [*sezioni_menu(request.user), *([account] if account else [])]:
        if sezione.url == request.path:
            items.append({"label": sezione.etichetta})
            return items
        for voce in sezione.voci:
            if voce.url == request.path:
                principale = {"label": sezione.etichetta}
                items.append(principale | ({"url": sezione.url} if sezione.url else {}))
                items.append({"label": voce.etichetta})
                return items

    view_class = getattr(getattr(request.resolver_match, "func", None), "view_class", None)
    breadcrumb_extra = getattr(view_class, "breadcrumb_extra", None)
    if breadcrumb_extra is not None:
        items.extend(breadcrumb_extra(request))
    return items
