"""Breadcrumb automatico derivato dal menu (apps.core.context_processors.breadcrumb)."""

import inspect
import re

import pytest
from allauth.mfa.models import Authenticator
from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.test import RequestFactory
from django.urls import URLPattern, get_resolver, reverse

from apps.accounts.models import Ruolo, StatoUtente, TipoUtente, Utente
from apps.anagrafica.models import (
    Capo,
    CensimentoCapo,
    ImportazioneAutorizzazioni,
    ImportazioneCSV,
)
from apps.core.context_processors import breadcrumb
from apps.organizzazione.models import AllowlistGruppo, Gruppo, anno_scout_corrente

pytestmark = pytest.mark.django_db


def _persona(email: str, **kwargs) -> Utente:
    n = Utente.objects.count()
    kwargs.setdefault("stato", StatoUtente.ATTIVO)
    return Utente.objects.create(username=f"u{n}", email=email, tipo=TipoUtente.PERSONA, **kwargs)


def _con_mfa_configurata(utente: Utente) -> Utente:
    Authenticator.objects.create(user=utente, type=Authenticator.Type.TOTP, data={"secret": "x"})
    return utente


@pytest.fixture
def segreteria() -> Utente:
    utente = _persona("segreteria@campania.agesci.it")
    Ruolo.objects.create(utente=utente, tipo=Ruolo.Tipo.SEGRETERIA)
    return _con_mfa_configurata(utente)


def test_anonimo_nessun_breadcrumb():
    request = RequestFactory().get("/")
    request.user = AnonymousUser()
    assert breadcrumb(request) == {}


def test_home_solo_home(client, segreteria):
    client.force_login(segreteria)
    response = client.get("/")
    assert response.context["breadcrumb_items"] == [{"label": "Home", "url": "/"}]


def test_pagina_di_menu_ha_sezione_e_voce(client, segreteria):
    client.force_login(segreteria)
    response = client.get("/gruppi/")
    items = response.context["breadcrumb_items"]
    assert items[0] == {"label": "Home", "url": "/"}
    assert items[1] == {"label": "Anagrafica"}
    assert items[2] == {"label": "Gruppi"}


def test_pagina_iniziale_di_un_modulo(client, segreteria):
    client.force_login(segreteria)
    response = client.get("/note-spese/")
    items = response.context["breadcrumb_items"]
    assert items[0] == {"label": "Home", "url": "/"}
    assert items[1:] == [{"label": "Nota Spese"}]


def test_funzione_di_un_modulo(client, segreteria):
    client.force_login(segreteria)
    response = client.get("/note-spese/elenco/")
    items = response.context["breadcrumb_items"]
    assert items[0] == {"label": "Home", "url": "/"}
    assert items[1:] == [{"label": "Nota Spese", "url": "/note-spese/"}, {"label": "Note spese"}]


class TestMarkupBreadcrumb:
    """Il breadcrumb è il partial nativo del tema (agesci_theme/partials/
    breadcrumb.html, incluso nella barra inferiore dell'header di
    agesci_theme/base.html), senza override locale, pilotato dalla variabile
    di contesto `breadcrumb_items`."""

    def test_breadcrumb_nativo_presente(self, client, segreteria):
        client.force_login(segreteria)
        response = client.get("/")
        assert 'class="breadcrumb' in response.content.decode()

    def test_pagina_figlia_ha_comunque_il_breadcrumb(self, client, segreteria):
        client.force_login(segreteria)
        response = client.get("/gruppi/nuovo/")
        assert 'class="breadcrumb' in response.content.decode()


class TestSidebarFisarmonica:
    """Sidebar a fisarmonica: le sezioni partono chiuse, si apre quella della
    pagina corrente (anche per una pagina sotto una voce); aprirne una chiude le altre (data-bs-parent).
    """

    def test_si_apre_il_modulo_della_pagina(self, client, segreteria):
        client.force_login(segreteria)
        response = client.get("/note-spese/elenco/")
        assert response.context["sezione_menu_aperta"] == "Nota Spese"
        html = response.content.decode()
        assert html.count('class="collapse list-unstyled ps-7 show"') == 1
        assert 'href="/note-spese/elenco/" class="ag-sidebar__nav-link active"' in html

    def test_impostazioni_aprono_amministrazione(self, client):
        admin = _persona("admin@campania.agesci.it")
        Ruolo.objects.create(utente=admin, tipo=Ruolo.Tipo.ADMIN)
        client.force_login(_con_mfa_configurata(admin))
        response = client.get("/impostazioni/")
        assert response.context["sezione_menu_aperta"] == "Amministrazione"

    def test_home_tutte_chiuse(self, client, segreteria):
        client.force_login(segreteria)
        response = client.get("/")
        assert response.context["sezione_menu_aperta"] is None
        html = response.content.decode()
        assert 'list-unstyled ps-7 show"' not in html
        assert 'data-bs-parent="#agSidebar"' in html


# Pagine che di proposito mostrano solo «Home», o nessun percorso.
SENZA_PERCORSO = {
    "accounts:attesa": "account in attesa, non usa ancora la piattaforma",
    "accounts:gruppo_non_attivo": "account di un gruppo non attivo",
    "accounts:attiva": "pubblica, senza login",
    "accounts:recupero": "pubblica, senza login",
    "accounts:registrazione_capo": "pubblica, senza login",
    "assemblee:proiettore": "schermo di sala, senza layout",
    "assemblee:proiettore_risultati": "schermo di sala, senza layout",
    "core:home": "è il primo passo del percorso",
    "core:privacy": "pubblica",
}


def _viste(resolver, spazio=""):
    for pattern in resolver.url_patterns:
        if isinstance(pattern, URLPattern):
            yield f"{spazio}{pattern.name}", getattr(pattern.callback, "view_class", None)
        elif pattern.namespace not in ("admin", "voto"):
            nuovo = f"{spazio}{pattern.namespace}:" if pattern.namespace else spazio
            yield from _viste(pattern, nuovo)


def _rende_una_pagina(vista) -> bool:
    if "get" not in vista.http_method_names or not hasattr(vista, "get"):
        return False
    sorgente = "".join(inspect.getsource(c) for c in vista.__mro__ if c.__module__[:5] == "apps.")
    return any(not t.endswith("_pdf.html") for t in re.findall(r'"([\w/]+\.html)"', sorgente))


def test_ogni_pagina_ha_un_percorso():
    """Una pagina nuova sta nel menu oppure definisce `breadcrumb_extra()`."""
    menu = (settings.BASE_DIR / "apps/core/menu.py").read_text()
    nel_menu = set(re.findall(r'"(\w+:\w+|mfa_index)"', menu))
    pagine = {
        nome: vista
        for nome, vista in _viste(get_resolver())
        if vista and vista.__module__.startswith("apps.") and _rende_una_pagina(vista)
    }
    senza = {
        nome
        for nome, vista in pagine.items()
        if nome not in nel_menu and not hasattr(vista, "breadcrumb_extra")
    }
    assert senza - set(SENZA_PERCORSO) == set()
    # Un'eccezione che non serve più va tolta.
    assert set(SENZA_PERCORSO) - senza == set()


class TestPercorsoDellePagineFiglie:
    @pytest.fixture
    def admin(self, client) -> Utente:
        utente = _persona("admin@campania.agesci.it")
        Ruolo.objects.create(utente=utente, tipo=Ruolo.Tipo.ADMIN)
        client.force_login(_con_mfa_configurata(utente))
        return utente

    @pytest.fixture
    def gruppo(self) -> Gruppo:
        return Gruppo.objects.create(codice="E0133", nome="AVELLINO 1")

    @pytest.fixture
    def capo(self, gruppo) -> Capo:
        capo = Capo.objects.create(codice_socio="100001", nome="Mario", cognome="Rossi")
        CensimentoCapo.objects.create(capo=capo, anno_scout=anno_scout_corrente(), gruppo=gruppo)
        return capo

    @staticmethod
    def _percorso(client, indirizzo: str, stato: int = 200) -> list[tuple[str, str]]:
        risposta = client.get(indirizzo)
        assert risposta.status_code == stato
        voci = risposta.context["breadcrumb_items"][1:]
        return [(v["label"], str(v.get("url", ""))) for v in voci]

    @pytest.mark.parametrize(
        ("nome", "titolo"),
        [
            ("importazione_lista", "Importazioni CSV BuonaStrada"),
            ("importazione_anteprima", "Import CSV BuonaStrada"),
            ("importazione_autorizzazioni_lista", "Importazioni PDF di autorizzazione"),
            ("importazione_autorizzazioni_anteprima", "Import PDF di autorizzazione"),
        ],
    )
    def test_importazioni(self, client, admin, nome, titolo):
        assert self._percorso(client, reverse(f"anagrafica:{nome}")) == [
            ("Anagrafica", ""),
            ("Importa", reverse("anagrafica:importazione_cruscotto")),
            (titolo, ""),
        ]

    @pytest.mark.parametrize(
        ("modello", "nome", "titolo"),
        [
            (ImportazioneCSV, "importazione_dettaglio", "Importazione anno 2027"),
            (
                ImportazioneAutorizzazioni,
                "importazione_autorizzazioni_dettaglio",
                "Importazione autorizzazioni anno 2027",
            ),
        ],
    )
    def test_resoconto(self, client, admin, modello, nome, titolo):
        importazione = modello.objects.create(anno_scout=2027, conteggi={"capi_creati": 3})
        indirizzo = reverse(f"anagrafica:{nome}", args=[importazione.pk])
        assert self._percorso(client, indirizzo)[-1] == (titolo, "")
        html = client.get(indirizzo).content.decode()
        assert "Capi nuovi" in html and "capi_creati" not in html
        assert f'href="{reverse("anagrafica:esportazione")}" class="btn-solid' in html
        assert "Torna alle importazioni" in html
        report = client.get(f"{indirizzo}report/").content.decode()
        assert "Capi nuovi;3" in report and "capi_creati" not in report

    @pytest.mark.parametrize("pk", ["999999", "9" * 30])
    def test_resoconto_inesistente(self, client, admin, pk):
        percorso = self._percorso(client, f"/anagrafica/importazioni/{pk}/", stato=404)
        assert percorso[-1] == ("Importazione", "")

    @pytest.mark.parametrize(
        ("nome", "titolo"),
        [
            ("ricerca_capo", "Cerca capo in servizio esterno al gruppo"),
            ("esportazione_lista", "Registro esportazioni anagrafica"),
        ],
    )
    def test_schede_di_visualizza_anagrafica(self, client, admin, nome, titolo):
        assert self._percorso(client, reverse(f"anagrafica:{nome}")) == [
            ("Anagrafica", ""),
            ("Visualizza anagrafica", reverse("anagrafica:esportazione")),
            (titolo, ""),
        ]

    def test_assegna_incarico(self, client, admin, gruppo, capo):
        base = reverse("anagrafica:assegna_incarico")
        ultimo = ("Assegna incarico manuale", "")
        assert self._percorso(client, base) == [("Anagrafica", ""), ultimo]
        assert self._percorso(client, f"{base}?codice_socio={capo.pk}") == [
            ("Anagrafica", ""),
            (
                "Incarichi di Rossi Mario (100001)",
                reverse("anagrafica:capo_incarichi", args=[capo.pk]),
            ),
            ultimo,
        ]
        assert self._percorso(client, f"{base}?gruppo={gruppo.pk}") == [
            ("Anagrafica", ""),
            ("Gruppi", reverse("organizzazione:gruppo_lista")),
            (gruppo.nome, reverse("organizzazione:gruppo_gestione", args=[gruppo.pk])),
            ("Incarichi", reverse("anagrafica:gruppo_incarichi", args=[gruppo.pk])),
            ultimo,
        ]
        assert self._percorso(client, f"{base}?codice_socio={capo.pk}&gruppo={gruppo.pk}") == [
            ("Anagrafica", ""),
            ("Senza incarichi", reverse("anagrafica:senza_incarichi")),
            ultimo,
        ]
        assert self._percorso(client, f"{base}?codice_socio=non-esiste&gruppo=") == [
            ("Anagrafica", ""),
            ultimo,
        ]

    def test_assegna_incarico_da_capogruppo(self, client, gruppo):
        utente = _persona("cg@campania.agesci.it")
        Ruolo.objects.create(utente=utente, tipo=Ruolo.Tipo.CG, gruppo=gruppo)
        client.force_login(_con_mfa_configurata(utente))
        percorso = self._percorso(
            client, f"{reverse('anagrafica:assegna_incarico')}?gruppo={gruppo.pk}"
        )
        assert percorso[1] == (
            "Il mio gruppo",
            reverse("organizzazione:gruppo_gestione", args=[gruppo.pk]),
        )

    def test_incarichi_di_un_capo(self, client, admin, capo):
        assert self._percorso(client, reverse("anagrafica:capo_incarichi", args=[capo.pk])) == [
            ("Anagrafica", ""),
            ("Incarichi di Rossi Mario (100001)", ""),
        ]
        sconosciuto = reverse("anagrafica:capo_incarichi", args=["999999"])
        assert self._percorso(client, sconosciuto, stato=404)[-1] == ("Incarichi", "")

    @pytest.mark.parametrize(
        ("nome", "azione"), [("gruppo_disattiva", "Disattiva"), ("gruppo_riattiva", "Riattiva")]
    )
    def test_stato_del_gruppo(self, client, admin, gruppo, nome, azione):
        lista = ("Gruppi", reverse("organizzazione:gruppo_lista"))
        assert self._percorso(client, reverse(f"organizzazione:{nome}", args=[gruppo.pk])) == [
            ("Anagrafica", ""),
            lista,
            (gruppo.nome, reverse("organizzazione:gruppo_gestione", args=[gruppo.pk])),
            (azione, ""),
        ]
        sconosciuto = reverse(f"organizzazione:{nome}", args=["X9999"])
        assert self._percorso(client, sconosciuto, stato=404) == [
            ("Anagrafica", ""),
            lista,
            (azione, ""),
        ]

    def test_nuovo_gruppo(self, client, admin):
        assert self._percorso(client, reverse("organizzazione:gruppo_crea")) == [
            ("Anagrafica", ""),
            ("Gruppi", reverse("organizzazione:gruppo_lista")),
            ("Nuovo gruppo", ""),
        ]

    def test_allowlist(self, client, admin):
        voce = AllowlistGruppo.objects.create(
            email="gruppo@campania.agesci.it", codice_gruppo="E0133"
        )
        lista = ("Allowlist gruppi", reverse("organizzazione:allowlist_lista"))
        for indirizzo, titolo in (
            (reverse("organizzazione:allowlist_crea"), "Nuova voce allowlist"),
            (reverse("organizzazione:allowlist_elimina", args=[voce.pk]), "Elimina voce allowlist"),
        ):
            assert self._percorso(client, indirizzo) == [
                ("Amministrazione", ""),
                lista,
                (titolo, ""),
            ]

    def test_account(self, client, admin):
        assert self._percorso(client, reverse("accounts:delega_crea")) == [
            ("Account", ""),
            ("Le mie deleghe", reverse("accounts:deleghe_lista")),
            ("Nuova delega", ""),
        ]
        for nome, titolo in (
            ("impersona_lista", "Impersona un utente"),
            ("preferenze", "Preferenze"),
        ):
            assert self._percorso(client, reverse(f"accounts:{nome}")) == [
                ("Account", ""),
                (titolo, ""),
            ]
