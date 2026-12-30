"""«Cambia ruolo» (D-73): chi ha più ruoli opera con uno solo alla volta. Solo
persone inventate."""

import datetime
from itertools import pairwise

import pytest
from allauth.mfa.models import Authenticator
from auditlog.models import LogEntry
from django.conf import settings
from django.contrib.messages import get_messages
from django.contrib.sessions.models import Session
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.accounts import ruolo_in_uso
from apps.accounts.deleghe import crea_delega
from apps.accounts.mfa import tipi_mfa_accettati
from apps.accounts.models import Ruolo, StatoUtente, TipoUtente, Utente
from apps.accounts.permessi import (
    con_ruolo_in_uso,
    gruppi_visibili,
    puo_impersonare,
    puo_impersonare_qualcuno,
    ruoli_effettivi,
    tipi_ruolo_effettivi,
    tutti_i_ruoli,
    vale_da_superutente,
)
from apps.accounts.ruolo_in_uso import ORDINE, scelte
from apps.core.models import ImpostazioniPiattaforma
from apps.organizzazione.models import Gruppo, anno_scout_corrente

pytestmark = pytest.mark.django_db

Tipo = Ruolo.Tipo
CAMBIA = reverse("accounts:cambia_ruolo")
OGGI = timezone.localdate()
DOMANI = OGGI + datetime.timedelta(days=1)
IERI = OGGI - datetime.timedelta(days=1)
PERIMETRO = {Tipo.IABZ: {"branca": "EG"}, Tipo.ISZ: {"settore": "Stampa"}}


@pytest.fixture
def avellino():
    return Gruppo.objects.create(codice="E0133", nome="Avellino 1")


@pytest.fixture
def altro():
    return Gruppo.objects.create(codice="E0199", nome="Gruppo di prova")


@pytest.fixture
def comitato():
    return Gruppo.objects.get_or_create(
        codice="E9001", defaults={"nome": "Comitato di Zona", "is_comitato_zona": True}
    )[0]


def dai_ruolo(utente, tipo, gruppo=None, **kwargs) -> Ruolo:
    return Ruolo.objects.create(
        utente=utente,
        tipo=tipo,
        gruppo=gruppo if tipo == Tipo.CG else None,
        **PERIMETRO.get(tipo, {}),
        **kwargs,
    )


def persona(email, *ruoli, gruppo=None, **kwargs) -> Utente:
    utente = Utente.objects.create(
        username=email, email=email, tipo=TipoUtente.PERSONA, stato=StatoUtente.ATTIVO, **kwargs
    )
    Authenticator.objects.create(user=utente, type=Authenticator.Type.TOTP, data={"secret": "x"})
    for tipo in ruoli:
        dai_ruolo(utente, tipo, gruppo=gruppo)
    return utente


def chiave(utente, tipo) -> str:
    (trovata,) = (s.chiave for s in scelte(utente) if s.chiave.startswith(f"{tipo}:"))
    return trovata


def passa_a(client, utente, tipo, **dati):
    return client.post(CAMBIA, {"ruolo": chiave(utente, tipo), **dati})


def operante(client) -> Utente:
    return client.get("/").wsgi_request.user


class TestScelta:
    @pytest.mark.parametrize(("ampio", "stretto"), list(pairwise(ORDINE)))
    def test_si_parte_dal_piu_ampio(self, client, avellino, ampio, stretto):
        client.force_login(persona("a@campania.agesci.it", stretto, ampio, gruppo=avellino))
        assert operante(client).ruolo_in_uso.startswith(f"{ampio}:")

    def test_l_ordine_comprende_ogni_ruolo(self):
        assert set(ORDINE) == set(Tipo)

    def test_con_un_solo_ruolo_nulla_di_nuovo(self, client, avellino):
        utente = persona("a@campania.agesci.it", Tipo.CG, gruppo=avellino)
        client.force_login(utente)
        pagina = client.get("/")
        assert "Cambia ruolo" not in pagina.text and "Capogruppo — " not in pagina.text
        assert ruoli_effettivi(pagina.wsgi_request.user) == tutti_i_ruoli(utente)

    def test_senza_ruoli(self, client):
        client.force_login(persona("a@campania.agesci.it"))
        assert operante(client).ruolo_in_uso is None

    def test_menu_ed_etichette(self, client, avellino):
        utente = persona("a@campania.agesci.it", Tipo.CG, Tipo.IABZ, Tipo.CGZ, gruppo=avellino)
        client.force_login(utente)
        pagina = client.get("/").text
        assert "Cambia ruolo" in pagina
        assert [s.etichetta for s in scelte(utente)] == [
            "Consigliere Generale di Zona",
            "Incaricato alla Branca di Zona — Esploratori/Guide",
            "Capogruppo — Avellino 1",
        ]
        for scelta in scelte(utente):
            assert f'value="{scelta.chiave}"' in pagina and scelta.etichetta in pagina
        assert pagina.count('aria-current="true"') == 1

    def test_il_ruolo_scelto_resta_nelle_richieste_successive(self, client, avellino, altro):
        utente = persona("a@campania.agesci.it", Tipo.CGZ, Tipo.CG, gruppo=avellino)
        client.force_login(utente)
        anno = anno_scout_corrente()
        assert {avellino, altro} <= set(gruppi_visibili(operante(client), anno))
        risposta = passa_a(client, utente, Tipo.CG)
        assert risposta.status_code == 302 and risposta.url == "/"
        messaggi = [str(m) for m in get_messages(risposta.wsgi_request)]
        assert messaggi == ["Ora operi come Capogruppo — Avellino 1."]
        dopo = operante(client)
        assert set(gruppi_visibili(dopo, anno)) == {avellino}
        assert tipi_ruolo_effettivi(dopo) == {Tipo.CG}

    def test_due_gruppi_uno_per_delega(self, client, avellino, altro):
        titolare = persona("t@campania.agesci.it")
        ruolo = dai_ruolo(titolare, Tipo.CG, altro)
        utente = persona("a@campania.agesci.it", Tipo.CG, gruppo=avellino)
        crea_delega(delegante=titolare, ruolo=ruolo, email_delegato=utente.email, data_fine=DOMANI)
        diretto, delega = scelte(utente)
        assert delega.etichetta == "Capogruppo — Gruppo di prova (per delega)"
        client.force_login(utente)
        anno = anno_scout_corrente()
        for scelta, gruppo in ((diretto, avellino), (delega, altro)):
            assert client.post(CAMBIA, {"ruolo": scelta.chiave}).status_code == 302
            assert set(gruppi_visibili(operante(client), anno)) == {gruppo}

    def test_lo_stesso_ruolo_diretto_e_per_delega_sono_due_scelte(self):
        titolare = persona("t@campania.agesci.it")
        ruolo = dai_ruolo(titolare, Tipo.SEGRETERIA)
        utente = persona("a@campania.agesci.it", Tipo.SEGRETERIA)
        crea_delega(delegante=titolare, ruolo=ruolo, email_delegato=utente.email, data_fine=DOMANI)
        diretto, delega = scelte(utente)
        assert delega.etichetta == f"{diretto.etichetta} (per delega)"
        for scelta, per_delega in ((diretto, False), (delega, True)):
            ruoli = ruoli_effettivi(con_ruolo_in_uso(utente, scelta.chiave))
            assert [r.is_delega for r in ruoli] == [per_delega]


class TestVista:
    def test_scelta_altrui_o_inventata(self, client, avellino):
        altra = persona("b@campania.agesci.it", Tipo.ADMIN)
        client.force_login(persona("a@campania.agesci.it", Tipo.CGZ, Tipo.CG, gruppo=avellino))
        for valore in (chiave(altra, Tipo.ADMIN), "inventata", "", "ADMIN"):
            assert client.post(CAMBIA, {"ruolo": valore}).status_code == 404
        assert client.post(CAMBIA).status_code == 404
        assert operante(client).ruolo_in_uso.startswith("CGZ:")

    def test_get_rifiutato_e_anonimo_al_login(self, client, avellino):
        assert "/login/" in client.post(CAMBIA, {"ruolo": "x"}).url
        client.force_login(persona("a@campania.agesci.it", Tipo.CGZ, Tipo.CG, gruppo=avellino))
        assert client.get(CAMBIA).status_code == 405

    def test_senza_csrf_rifiutato(self, avellino):
        utente = persona("a@campania.agesci.it", Tipo.CGZ, Tipo.CG, gruppo=avellino)
        severo = Client(enforce_csrf_checks=True)
        severo.force_login(utente)
        assert passa_a(severo, utente, Tipo.CG).status_code == 403
        assert operante(severo).ruolo_in_uso.startswith("CGZ:")

    @pytest.mark.parametrize(
        ("destinazione", "attesa"),
        [
            ("/accounts/deleghe/?x=1", "/accounts/deleghe/?x=1"),
            ("https://altrove.example.org/", "/"),
            ("//altrove.example.org/", "/"),
            ("javascript:alert(1)", "/"),
            ("", "/"),
        ],
    )
    def test_next(self, client, avellino, destinazione, attesa):
        utente = persona("a@campania.agesci.it", Tipo.CGZ, Tipo.CG, gruppo=avellino)
        client.force_login(utente)
        assert passa_a(client, utente, Tipo.CG, next=destinazione).url == attesa


class TestDecadenza:
    @pytest.mark.parametrize("campi", [{"attivo": False}, {"data_fine": IERI}])
    def test_ruolo_revocato_o_scaduto_a_meta_sessione(self, client, avellino, campi):
        utente = persona("a@campania.agesci.it", Tipo.CGZ, Tipo.IABZ, Tipo.CG, gruppo=avellino)
        client.force_login(utente)
        passa_a(client, utente, Tipo.IABZ)
        assert operante(client).ruolo_in_uso.startswith("IABZ:")
        Ruolo.objects.filter(utente=utente, tipo=Tipo.IABZ).update(
            data_inizio=IERI - datetime.timedelta(days=9), **campi
        )
        risposta = client.get("/")
        assert (
            "non è più disponibile. Ora operi come Consigliere Generale di Zona." in risposta.text
        )
        assert risposta.wsgi_request.user.ruolo_in_uso.startswith("CGZ:")
        assert "non è più disponibile" not in client.get("/").text

    def test_revocato_durante_la_richiesta_nessun_permesso(self, avellino):
        utente = persona("a@campania.agesci.it", Tipo.SEGRETERIA, Tipo.CG, gruppo=avellino)
        da_cg = con_ruolo_in_uso(utente, chiave(utente, Tipo.CG))
        assert tipi_ruolo_effettivi(da_cg) == {Tipo.CG}
        Ruolo.objects.filter(utente=utente, tipo=Tipo.CG).update(attivo=False)
        assert ruoli_effettivi(da_cg) == []
        assert not gruppi_visibili(da_cg, anno_scout_corrente()).exists()

    def test_nuova_sessione_dal_piu_ampio(self, client, avellino):
        utente = persona("a@campania.agesci.it", Tipo.CGZ, Tipo.CG, gruppo=avellino)
        client.force_login(utente)
        passa_a(client, utente, Tipo.CG)
        assert operante(client).ruolo_in_uso.startswith("CG:")
        client.force_login(utente)  # nuovo accesso nella stessa sessione
        assert operante(client).ruolo_in_uso.startswith("CGZ:")
        passa_a(client, utente, Tipo.CG)
        client.logout()
        client.force_login(utente)
        assert operante(client).ruolo_in_uso.startswith("CGZ:")


class TestSuperutente:
    def test_da_capogruppo_non_e_amministratore(self, client, avellino, altro):
        utente = persona(
            "a@campania.agesci.it",
            Tipo.ADMIN,
            Tipo.CG,
            gruppo=avellino,
            is_superuser=True,
            is_staff=True,
        )
        bersaglio = persona("b@campania.agesci.it")
        client.force_login(utente)
        assert client.get("/accounts/impersona/").status_code == 200
        passa_a(client, utente, Tipo.CG)
        da_cg = operante(client)
        assert not vale_da_superutente(da_cg)
        assert not puo_impersonare_qualcuno(da_cg)
        assert not puo_impersonare(hijacker=da_cg, hijacked=bersaglio)
        assert set(gruppi_visibili(da_cg, anno_scout_corrente())) == {avellino}
        assert tipi_ruolo_effettivi(da_cg) == {Tipo.CG}
        assert client.get("/accounts/impersona/").status_code == 403
        assert client.get("/contributi/campagne/nuova/").status_code == 403
        assert client.post("/hijack/acquire/", {"user_pk": bersaglio.pk}).status_code == 403
        # Django admin dipende da `is_staff`, non dal ruolo in uso.
        assert client.get(reverse("admin:index")).status_code == 200

    def test_senza_ruolo_admin_resta_come_prima(self, client, avellino):
        utente = persona("a@campania.agesci.it", Tipo.CG, gruppo=avellino, is_superuser=True)
        client.force_login(utente)
        in_pagina = operante(client)
        assert in_pagina.ruolo_in_uso is None and scelte(utente) == []
        assert vale_da_superutente(in_pagina) and puo_impersonare_qualcuno(in_pagina)

    def test_ruolo_admin_revocato_durante_la_richiesta(self, avellino):
        utente = persona(
            "a@campania.agesci.it", Tipo.ADMIN, Tipo.CG, gruppo=avellino, is_superuser=True
        )
        da_admin = con_ruolo_in_uso(utente, chiave(utente, Tipo.ADMIN))
        assert vale_da_superutente(da_admin)
        Ruolo.objects.filter(utente=utente, tipo=Tipo.ADMIN).update(attivo=False)
        assert not vale_da_superutente(da_admin)

    def test_admin_non_superutente_impersona_solo_da_admin(self, avellino):
        utente = persona("a@campania.agesci.it", Tipo.ADMIN, Tipo.CG, gruppo=avellino)
        for tipo, atteso in ((Tipo.ADMIN, True), (Tipo.CG, False)):
            assert (
                puo_impersonare_qualcuno(con_ruolo_in_uso(utente, chiave(utente, tipo))) is atteso
            )

    def test_la_scorciatoia_ha_un_solo_punto(self):
        """Ogni altro file passa da `permessi.vale_da_superutente()`."""
        trovati = {
            f.name
            for f in (settings.BASE_DIR / "apps").rglob("*.py")
            if "tests" not in f.parts and ".is_superuser" in f.read_text()
        }
        assert trovati == {"permessi.py", "ruolo_in_uso.py"}


class TestRdz:
    def test_due_scelte_non_tre(self, avellino, comitato):
        utente = persona("a@campania.agesci.it", Tipo.RDZ, Tipo.CG, gruppo=avellino)
        dai_ruolo(utente, Tipo.CG, comitato, origine=Ruolo.Origine.DERIVATO)
        assert [s.etichetta for s in scelte(utente)] == [
            str(Tipo.RDZ.label),
            "Capogruppo — Avellino 1",
        ]
        rdz, cg = (con_ruolo_in_uso(utente, s.chiave) for s in scelte(utente))
        assert {(r.tipo, r.ruolo.gruppo_id) for r in ruoli_effettivi(rdz)} == {
            (Tipo.RDZ, None),
            (Tipo.CG, comitato.pk),
        }
        assert {r.ruolo.gruppo_id for r in ruoli_effettivi(cg)} == {avellino.pk}

    def test_un_rdz_senza_altri_ruoli_non_nota_nulla(self, client, comitato):
        utente = persona("a@campania.agesci.it", Tipo.RDZ)
        dai_ruolo(utente, Tipo.CG, comitato, origine=Ruolo.Origine.DERIVATO)
        client.force_login(utente)
        assert "Cambia ruolo" not in client.get("/").text

    def test_il_secondo_fattore_resta_obbligatorio(self, client, avellino):
        utente = persona("a@campania.agesci.it", Tipo.RDZ, Tipo.CG, gruppo=avellino)
        Authenticator.objects.filter(user=utente).delete()
        da_cg = con_ruolo_in_uso(utente, chiave(utente, Tipo.CG))
        assert tipi_mfa_accettati(da_cg) == {Authenticator.Type.TOTP}
        client.force_login(utente)
        passa_a(client, utente, Tipo.CG)
        risposta = client.get("/")
        assert risposta.status_code == 302 and risposta.url != "/"


class TestImpersonificazione:
    def test_inizio_cambio_fine_e_registro(self, client, avellino, altro):
        admin = persona("admin@campania.agesci.it", Tipo.ADMIN, Tipo.CG, gruppo=altro)
        bersaglio = persona("b@campania.agesci.it", Tipo.SEGRETERIA, Tipo.CG, gruppo=avellino)
        client.force_login(admin)
        assert client.post("/hijack/acquire/", {"user_pk": bersaglio.pk}).status_code == 302
        utente = operante(client)
        assert utente.pk == bersaglio.pk and utente.ruolo_in_uso.startswith("SEGRETERIA:")
        # Solo fra i ruoli dell'impersonato.
        assert client.post(CAMBIA, {"ruolo": chiave(admin, Tipo.ADMIN)}).status_code == 404
        assert passa_a(client, bersaglio, Tipo.CG).status_code == 302
        assert set(gruppi_visibili(operante(client), anno_scout_corrente())) == {avellino}

        ruolo = Ruolo.objects.get(utente=bersaglio, tipo=Tipo.CG)
        persona("c@campania.agesci.it")
        dati = {"ruolo": ruolo.pk, "email_delegato": "c@campania.agesci.it", "data_fine": DOMANI}
        client.post(reverse("accounts:delega_crea"), dati)
        voce = LogEntry.objects.filter(additional_data__has_key="con_ruolo").latest("pk")
        assert voce.actor_id == bersaglio.pk
        assert voce.additional_data == {
            "eseguito_da_reale": str(admin),
            "con_ruolo": "Capogruppo — Avellino 1",
        }

        assert client.post("/hijack/release/").status_code == 302
        utente = operante(client)
        assert utente.pk == admin.pk and utente.ruolo_in_uso.startswith("ADMIN:")


class TestDeleghe:
    def test_i_ruoli_delegabili_sono_tutti(self, client, avellino):
        utente = persona("a@campania.agesci.it", Tipo.CGZ, Tipo.CG, gruppo=avellino)
        client.force_login(utente)
        passa_a(client, utente, Tipo.CG)
        contesto = client.get("/accounts/deleghe/").context
        assert {r.tipo for r in contesto["ruoli_delegabili"]} == {Tipo.CGZ, Tipo.CG}


class TestAvvisi:
    @pytest.mark.parametrize(
        ("url", "stato"), [("/contributi/campagne/nuova/?a=1", 403), ("/percorso/inventato/", 404)]
    )
    def test_pulsanti_solo_con_altri_ruoli(self, client, avellino, url, stato):
        client.force_login(persona("a@campania.agesci.it", Tipo.CGZ, Tipo.CG, gruppo=avellino))
        pagina = client.get(url)
        assert pagina.status_code == stato
        assert "Passa a Capogruppo — Avellino 1" in pagina.text
        assert "Passa a Consigliere Generale" not in pagina.text
        assert f'name="next" value="{url}"' in pagina.text
        client.force_login(persona("b@campania.agesci.it", Tipo.CG, gruppo=avellino))
        pagina = client.get(url)
        assert pagina.status_code == stato and "Passa a" not in pagina.text

    def test_dopo_un_post_si_torna_alla_home(self, client, avellino):
        client.force_login(persona("a@campania.agesci.it", Tipo.CGZ, Tipo.CG, gruppo=avellino))
        pagina = client.post("/contributi/campagne/nuova/")
        assert pagina.status_code == 403
        assert "Passa a Capogruppo" in pagina.text and 'name="next"' not in pagina.text

    def test_anonimo(self, client):
        assert "Passa a" not in client.get("/percorso/inventato/").text


class TestPagineSenzaLogin:
    PUBBLICHE = ("/voto/", "/organi-di-zona/ical/inventato.ics")

    @pytest.mark.parametrize("url", PUBBLICHE)
    def test_nessuna_sessione_per_un_anonimo(self, client, url):
        client.get(url)
        assert not Session.objects.exists()

    @pytest.mark.parametrize("url", PUBBLICHE)
    def test_chi_e_autenticato_non_vi_porta_ruoli(self, client, avellino, url, monkeypatch):
        """Né letture in più: le scelte non si calcolano nemmeno (le query sui ruoli
        che restano sono dell'obbligo di secondo fattore)."""

        def mai(utente):
            raise AssertionError("scelte() non serve su una pagina pubblica")

        monkeypatch.setattr(ruolo_in_uso, "scelte", mai)
        client.force_login(
            persona("a@campania.agesci.it", Tipo.SEGRETERIA, Tipo.CG, gruppo=avellino)
        )
        utente = client.get(url).wsgi_request.user
        assert utente.ruolo_in_uso == "" and ruoli_effettivi(utente) == []
        assert ruolo_in_uso.CHIAVE_SESSIONE not in client.session


class TestSenzaPagina:
    def test_comandi_e_thread_hanno_tutti_i_ruoli(self, avellino):
        utente = persona("a@campania.agesci.it", Tipo.CGZ, Tipo.CG, gruppo=avellino)
        assert tipi_ruolo_effettivi(utente) == {Tipo.CGZ, Tipo.CG}
        con_ruolo_in_uso(utente, chiave(utente, Tipo.CG))
        assert utente.ruolo_in_uso is None


class TestQuery:
    @pytest.mark.parametrize("url", ["/", "/organi-di-zona/"])
    def test_non_crescono_con_i_ruoli(self, client, avellino, url):
        ImpostazioniPiattaforma.objects.update_or_create(
            pk=1, defaults={"modulo_pattuglie_attivo": True}
        )
        conteggi = []
        for n, ruoli in enumerate(((Tipo.SEGRETERIA,), ORDINE[1:])):
            client.force_login(persona(f"u{n}@campania.agesci.it", *ruoli, gruppo=avellino))
            client.get(url)
            with CaptureQueriesContext(connection) as query:
                assert client.get(url).status_code == 200
            conteggi.append(len(query))
        assert conteggi[1] <= conteggi[0], conteggi
