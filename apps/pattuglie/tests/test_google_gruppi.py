"""Il client HTTP dei gruppi Google (D-74), con `requests` sostituito: nessuna prova
usa la rete e le attese sono azzerate."""

import json
import logging

import pytest
import requests

from apps.pattuglie import google_credenziali, google_gruppi
from apps.pattuglie.google_gruppi import (
    ClientGruppi,
    ErroreGoogle,
    GiaMembro,
    GruppoSparito,
    IndirizzoOccupato,
    IndirizzoRifiutato,
    Membro,
)

ADA = "ada@example.org"
GRUPPO = {"id": "g1", "email": "Lista@example.org", "description": "x"}
UTENTE = {"id": "m1", "email": ADA, "role": "MEMBER"}


class Risposta:
    def __init__(self, stato, dati=None):
        self.status_code = stato
        self._dati = dati

    def json(self):
        if self._dati is None:
            raise ValueError
        return self._dati


def errore(stato, motivo="", messaggio=""):
    return Risposta(stato, {"error": {"message": messaggio, "errors": [{"reason": motivo}]}})


@pytest.fixture
def google(monkeypatch):
    """Risposte in ordine; `chiamate` e `attese` registrano che cosa succede."""

    class Finto:
        def __init__(self):
            self.risposte, self.chiamate, self.attese, self.token = [], [], [], 0

        def rispondi(self, *risposte):
            self.risposte = list(risposte)
            return ClientGruppi("example.org")

        def richiesta(self, metodo, url, **kwargs):
            self.chiamate.append((metodo, url, kwargs))
            risposta = self.risposte.pop(0)
            if isinstance(risposta, Exception):
                raise risposta
            return risposta

        def dai_token(self, *args):
            self.token += 1
            return f"token-{self.token}"

    finto = Finto()
    monkeypatch.setattr("requests.request", finto.richiesta)
    monkeypatch.setattr("time.sleep", finto.attese.append)
    monkeypatch.setattr(google_credenziali, "token", finto.dai_token)
    return finto


class TestTrasporto:
    def test_un_token_solo_per_piu_chiamate(self, google):
        client = google.rispondi(Risposta(200, GRUPPO), Risposta(200, GRUPPO))
        client.cerca("g1")
        client.cerca("g1")
        assert google.token == 1
        assert google.chiamate[0][2]["headers"] == {"Authorization": "Bearer token-1"}
        assert google.chiamate[0][2]["timeout"] == google_gruppi.TEMPO_MASSIMO

    def test_401_richiede_il_token_una_volta(self, google):
        client = google.rispondi(Risposta(401), Risposta(200, GRUPPO))
        assert client.cerca("g1")[0].id == "g1"
        assert google.token == 2 and google.attese == []

        client = google.rispondi(Risposta(401), Risposta(401))
        with pytest.raises(ErroreGoogle, match="credenziali"):
            client.cerca("g1")

    @pytest.mark.parametrize(
        "guasto",
        [
            requests.ConnectionError(f"https://admin.googleapis.com/{ADA}"),
            Risposta(429),
            Risposta(500),
            Risposta(503),
            errore(403, "quotaExceeded"),
            errore(403, "rateLimitExceeded"),
            errore(403, "userRateLimitExceeded"),
        ],
    )
    def test_si_riprova_con_attese_crescenti(self, google, guasto):
        client = google.rispondi(*[guasto] * 4, Risposta(200, GRUPPO))
        assert client.cerca("g1")[0].id == "g1"
        assert google.attese == [1, 2, 4, 8]

        google.attese.clear()
        client = google.rispondi(*[guasto] * 5)
        with pytest.raises(ErroreGoogle, match="riproverà") as preso:
            client.cerca("g1")
        assert ADA not in str(preso.value)
        assert google.attese == [1, 2, 4, 8]

    @pytest.mark.parametrize("stato", [400, 404, 409, 412])
    def test_il_resto_non_si_riprova(self, google, stato):
        client = google.rispondi(Risposta(stato, {}))
        with pytest.raises(ErroreGoogle):
            (
                client.aggiungi("g1", ADA, "MEMBER", "ALL_MAIL")
                if stato != 404
                else client.crea("x@example.org", "x", "")
            )
        assert google.attese == [] and len(google.chiamate) == 1

    def test_il_404_di_un_gruppo_nuovo_si_riprova(self, google):
        client = google.rispondi(Risposta(404), Risposta(404), Risposta(200, {}))
        client.imposta("lista@example.org", {"replyTo": "x"}, nuovo=True)
        assert google.attese == [1, 2]

    @pytest.mark.parametrize("motivo", ["accessNotConfigured", "SERVICE_DISABLED"])
    def test_dice_quale_api_attivare(self, google, motivo):
        client = google.rispondi(errore(403, motivo), errore(403, motivo))
        with pytest.raises(ErroreGoogle, match="Admin SDK API"):
            client.gruppi()
        with pytest.raises(ErroreGoogle, match="Groups Settings API"):
            client.impostazioni("lista@example.org")

    def test_ruolo_mancante(self, google):
        client = google.rispondi(errore(403, "forbidden"))
        with pytest.raises(ErroreGoogle, match="Groups Admin.*24 ore"):
            client.gruppi()

    def test_credenziali_sbagliate(self, monkeypatch, settings):
        settings.GRUPPI_SERVICE_ACCOUNT_JSON = '{"private_key": "segretissima"'
        with pytest.raises(ErroreGoogle, match="credenziali") as preso:
            ClientGruppi("example.org").gruppi()
        assert "segretissima" not in str(preso.value)
        settings.GRUPPI_SERVICE_ACCOUNT_JSON = json.dumps({"private_key": "segretissima"})
        with pytest.raises(ErroreGoogle, match="credenziali"):
            ClientGruppi("example.org").gruppi()

    def test_rete_assente_chiedendo_il_token(self, google, monkeypatch):
        from google.auth.exceptions import TransportError

        def guasto(*args):
            raise TransportError("https://oauth2.googleapis.com")

        monkeypatch.setattr(google_credenziali, "token", guasto)
        with pytest.raises(ErroreGoogle, match="non risponde"):
            ClientGruppi("example.org").gruppi()
        assert google.attese == [1, 2, 4, 8]


class TestGruppi:
    def test_elenco_a_pagine_per_dominio(self, google):
        client = google.rispondi(
            Risposta(200, {"groups": [GRUPPO], "nextPageToken": "p2"}),
            Risposta(200, {"groups": [{**GRUPPO, "id": "g2"}]}),
        )
        assert [g.id for g in client.gruppi()] == ["g1", "g2"]
        filtri = google.chiamate[0][2]["params"]
        assert filtri["domain"] == "example.org" and "customer" not in filtri
        assert google.chiamate[1][2]["params"]["pageToken"] == "p2"

    def test_elenco_vuoto(self, google):
        assert google.rispondi(Risposta(200, {})).gruppi() == []

    def test_cerca(self, google):
        assert google.rispondi(Risposta(404)).cerca("x@example.org") == (None, True)
        trovato, certo = google.rispondi(Risposta(200, GRUPPO)).cerca("lista@example.org")
        assert trovato.indirizzo == "lista@example.org" and certo

    def test_un_403_si_chiarisce_con_l_elenco(self, google):
        negato = errore(403, "forbidden")
        pieno = Risposta(200, {"groups": [GRUPPO]})
        assert google.rispondi(negato, pieno).cerca("lista@example.org")[0].id == "g1"
        assert google.rispondi(negato, pieno).cerca("altra@example.org") == (None, False)
        with pytest.raises(ErroreGoogle, match="Groups Admin"):
            google.rispondi(negato, negato).cerca("lista@example.org")

    def test_crea(self, google):
        client = google.rispondi(Risposta(200, GRUPPO), Risposta(409))
        assert client.crea("lista@example.org", "Lista", "x").id == "g1"
        metodo, url, dati = google.chiamate[0]
        assert (metodo, url) == ("POST", google_gruppi.GRUPPI_URL)
        assert dati["json"]["email"] == "lista@example.org"
        with pytest.raises(IndirizzoOccupato):
            client.crea("lista@example.org", "Lista", "x")

    def test_impostazioni_in_json(self, google):
        client = google.rispondi(Risposta(200, {"replyTo": "x"}), Risposta(200, {}))
        assert client.impostazioni("lista@example.org") == {"replyTo": "x"}
        client.imposta("lista@example.org", {"allowExternalMembers": "true"})
        for _, url, dati in google.chiamate:
            assert url == f"{google_gruppi.IMPOSTAZIONI_URL}/lista%40example.org"
            assert dati["params"] == {"alt": "json"}
        assert google.chiamate[1][2]["json"] == {"allowExternalMembers": "true"}


class TestMembri:
    def test_elenco_a_pagine_di_200(self, google):
        client = google.rispondi(
            Risposta(200, {"members": [UTENTE], "nextPageToken": "p2"}),
            Risposta(200, {"members": [{"id": "m2", "email": "Bea@example.org"}]}),
        )
        assert client.membri("g1") == [
            Membro("m1", ADA, "MEMBER"),
            Membro("m2", "bea@example.org", "MEMBER"),
        ]
        assert google.chiamate[0][2]["params"]["maxResults"] == 200

    def test_aggiungi(self, google):
        client = google.rispondi(Risposta(200, UTENTE), Risposta(409))
        assert client.aggiungi("g1", ADA, "MEMBER", "ALL_MAIL").id == "m1"
        assert google.chiamate[0][2]["json"] == {
            "email": ADA,
            "role": "MEMBER",
            "delivery_settings": "ALL_MAIL",
        }
        with pytest.raises(GiaMembro):
            client.aggiungi("g1", ADA, "MEMBER", "ALL_MAIL")

    @pytest.mark.parametrize("stato", [400, 404, 412])
    def test_indirizzo_rifiutato_o_gruppo_sparito(self, google, stato):
        # Su un 404 si guarda se manca il gruppo o la persona.
        poi = [Risposta(200, GRUPPO)] if stato == 404 else []
        with pytest.raises(IndirizzoRifiutato) as preso:
            google.rispondi(Risposta(stato), *poi).aggiungi("g1", ADA, "MEMBER", "ALL_MAIL")
        assert ADA not in str(preso.value)
        with pytest.raises(GruppoSparito):
            google.rispondi(Risposta(404), Risposta(404)).membro("g1", ADA)

    def test_modifica_e_togli(self, google):
        client = google.rispondi(
            Risposta(200, {**UTENTE, "role": "MANAGER"}), Risposta(204), Risposta(404)
        )
        assert client.modifica("g1", Membro("m1", ADA, "MEMBER"), "MANAGER", "ALL_MAIL").ruolo == (
            "MANAGER"
        )
        client.togli("g1", "m1")
        client.togli("g1", "m1")  # già fatto
        assert [c[0] for c in google.chiamate] == ["PUT", "DELETE", "DELETE"]
        assert google.chiamate[0][1].endswith("/g1/members/m1")
        with pytest.raises(ErroreGoogle):
            google.rispondi(errore(403)).togli("g1", "m1")


class TestControlla:
    def test_solo_letture(self, google):
        client = google.rispondi(Risposta(200, {"groups": [GRUPPO]}), Risposta(200, {}))
        assert client.controlla() == []
        assert {c[0] for c in google.chiamate} == {"GET"}

    def test_senza_gruppi_basta_che_l_api_risponda(self, google):
        assert google.rispondi(Risposta(200, {}), Risposta(404)).controlla() == []

    def test_dice_tutto_cio_che_manca(self, google):
        spenta = errore(403, "accessNotConfigured")
        problemi = google.rispondi(spenta, spenta).controlla()
        assert len(problemi) == 2
        assert "Admin SDK API" in problemi[0] and "Groups Settings API" in problemi[1]


def test_nessun_indirizzo_nei_log(google, caplog):
    caplog.set_level(logging.DEBUG)
    rete = requests.ConnectionError(f"https://admin.googleapis.com/members/{ADA}")
    for risposte in ([rete] * 5, [Risposta(400)], [errore(403, "forbidden", ADA)]):
        with pytest.raises(ErroreGoogle) as preso:
            google.rispondi(*risposte).aggiungi("g1", ADA, "MEMBER", "ALL_MAIL")
        assert ADA not in str(preso.value)
    assert ADA not in caplog.text and "token-" not in caplog.text


def test_senza_chiave(settings):
    settings.GRUPPI_SERVICE_ACCOUNT_JSON = settings.GRUPPI_SERVICE_ACCOUNT_FILE = ""
    settings.CALENDAR_SERVICE_ACCOUNT_JSON = "{}"
    assert not google_gruppi.configurato()  # nessun ripiego sull'altra chiave
