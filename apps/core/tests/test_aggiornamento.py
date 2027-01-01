"""Dopo una release: pagine rimaste aperte e «Da sapere»."""

from __future__ import annotations

import re
from datetime import date, timedelta

import pytest
from django.conf import settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import StatoUtente, Utente
from apps.core import novita
from apps.core.models import NovitaLetta
from apps.core.novita import Novita
from apps.core.versione import versione_app

pytestmark = pytest.mark.django_db

OGGI = date(2027, 1, 10)


@pytest.fixture
def utente(client):
    persona = Utente.objects.create_user(
        username="ada", email="ada@example.org", password="x", stato=StatoUtente.ATTIVO
    )
    persona.date_joined = timezone.now() - timedelta(days=3650)
    persona.save()
    client.force_login(persona)
    return persona


def _novita(codice="prima", dal=OGGI, destinatari=lambda u: True, **altro):
    return Novita(codice, dal, f"Titolo {codice}", "Testo.", destinatari, **altro)


@pytest.fixture
def elenco(monkeypatch):
    def imposta(*voci):
        monkeypatch.setattr(novita, "NOVITA", voci)

    return imposta


# --- Pagine rimaste aperte


def test_la_versione_e_pubblica_mai_in_cache_e_senza_cookie(client):
    risposta = client.get("/versione/")
    assert risposta.json() == {"versione": versione_app()}
    assert risposta["Cache-Control"] == "no-store"
    assert not risposta.cookies
    numero = re.search(
        r'^version = "(.+)"', (settings.BASE_DIR / "pyproject.toml").read_text(), re.M
    )
    assert versione_app() and numero[1] not in versione_app()


def test_la_pagina_porta_la_stessa_versione(client):
    html = client.get(reverse("core:privacy")).content.decode()
    assert (
        f'<meta name="versione-app" content="{versione_app()}" data-indirizzo="/versione/">' in html
    )
    assert 'id="avviso-versione"' in html


def test_una_pagina_nata_da_un_invio_non_si_ricarica(client):
    """Ricaricarla ripeterebbe l'invio, o perderebbe un link mostrato una volta sola."""
    html = client.post(reverse("account_login"), {"login": "", "password": ""}).content.decode()
    assert "aggiornamento.js" in html
    assert "versione-app" not in html and "avviso-versione" not in html


def test_il_controllo_non_allunga_la_sessione():
    script = (settings.BASE_DIR / "static/js/aggiornamento.js").read_text()
    assert 'credentials: "omit"' in script


@pytest.mark.parametrize(
    "pagina",
    [
        "voto/base_voto.html",
        "assemblee/proiettore.html",
        "assemblee/proiettore_risultati.html",
        "500.html",
    ],
)
def test_voto_e_proiettori_non_si_ricaricano_e_non_usano_file_di_altri_siti(pagina):
    testo = (settings.BASE_DIR / "templates" / pagina).read_text()
    assert "aggiornamento.js" not in testo and 'extends "base.html"' not in testo
    assert not re.search(r'(src|href)="(https?:)?//', testo)


def test_nessun_file_da_altri_siti_nelle_pagine(client):
    html = client.get(reverse("core:privacy")).content.decode()
    assert not re.search(r"<(script|link|img)[^>]+(src|href)=\"(https?:)?//", html)
    assert "jsDelivr" not in html and "Google Fonts" not in html


# --- Da sapere


def test_senza_novita_nessuna_finestra_e_nessuna_query(
    client, utente, elenco, django_assert_num_queries
):
    elenco()
    assert 'id="da-sapere"' not in client.get("/").content.decode()
    with django_assert_num_queries(0):
        assert novita.da_leggere(utente) == []


def test_compare_finche_non_si_preme_ho_capito(client, utente, elenco):
    elenco(_novita("seconda", OGGI + timedelta(days=1)), _novita("prima"))
    html = client.get("/").content.decode()
    assert html.index("Titolo prima") < html.index("Titolo seconda")
    dati = {"codice": ["prima", "seconda"], "next": "/privacy/"}
    for _ in range(2):  # un doppio clic non dà errore
        assert client.post("/da-sapere/letto/", dati).url == "/privacy/"
    assert NovitaLetta.objects.filter(utente=utente).count() == 2
    assert 'id="da-sapere"' not in client.get("/").content.decode()


def test_non_a_chi_non_riguarda_ne_a_chi_ha_l_account_da_dopo(utente, elenco):
    elenco(_novita("altri", destinatari=lambda u: False), _novita("nuovi"))
    utente.date_joined = timezone.make_aware(timezone.datetime(2027, 1, 10, 9))
    assert novita.da_leggere(utente) == []
    novita.segna_lette(utente, ["altri", "nuovi", "inventato"])
    assert not NovitaLetta.objects.exists()


def test_il_pulsante_segna_letto_e_porta_alla_pagina(client, utente, elenco):
    elenco(_novita(nome_pagina="core:privacy", testo_pulsante="Leggi"))
    assert ">Leggi</button>" in client.get("/").content.decode()
    risposta = client.post("/da-sapere/letto/", {"codice": "prima", "vai": "prima", "next": "/"})
    assert risposta.url == "/privacy/"
    assert NovitaLetta.objects.filter(utente=utente, codice="prima").exists()


def test_non_rimanda_a_un_altro_sito(client, utente, elenco):
    elenco(_novita())
    for cattivo in ("https://example.org/", "//example.org", ""):
        risposta = client.post("/da-sapere/letto/", {"codice": "prima", "next": cattivo})
        assert risposta.url == "/"


def test_chi_impersona_non_le_vede_e_non_le_segna(utente, elenco, rf):
    elenco(_novita())
    utente.is_hijacked = True
    richiesta = rf.get("/")
    richiesta.user = utente
    assert novita.da_mostrare(richiesta) == []
    novita.segna_lette(utente, ["prima"])
    assert not NovitaLetta.objects.exists()


def test_non_nelle_pagine_dell_accesso_ne_senza_accesso(client, utente, elenco):
    elenco(_novita())
    assert 'id="da-sapere"' not in client.get("/accounts/email/").content.decode()
    client.logout()
    assert 'id="da-sapere"' not in client.get("/privacy/").content.decode()
    assert client.post("/da-sapere/letto/", {"codice": "prima"}).status_code == 302
    assert not NovitaLetta.objects.exists()


def test_le_novita_vere_sono_scritte_bene():
    codici = [n.codice for n in novita.NOVITA]
    assert len(codici) == len(set(codici))
    for n in novita.NOVITA:
        assert len(n.codice) <= 60 and n.titolo and n.testo
        assert "Catello" not in n.testo + n.titolo
        if n.nome_pagina:
            assert reverse(n.nome_pagina)
