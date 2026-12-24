# ruff: noqa: F811  (le fixture importate da test_riunioni)
"""Link iCal personale e copia su Google Calendar (D-72)."""

import datetime
from unittest.mock import MagicMock

import pytest
from django.urls import reverse

from apps.accounts.models import Ruolo, StatoUtente
from apps.pattuglie import calendario, google_calendar, riunioni
from apps.pattuglie.models import Appuntamento, Organo, TokenCalendario

from .conftest import persona
from .test_riunioni import (  # noqa: F401  (fixture)
    DOMANI,
    capi,
    composizione_da_ieri,
    crea_riunione,
    eg,
)

pytestmark = pytest.mark.django_db


def scarica(client, token):
    return client.get(reverse("pattuglie:ical", args=[token]))


class TestIcal:
    def test_solo_titolo_orario_e_luogo(self, client, segreteria, eg, capi):  # noqa: F811
        crea_riunione(
            segreteria,
            eg,
            DOMANI,
            link="https://meet.example.org/segreto",
            descrizione="Portare i documenti",
            punti=["Punto riservato"],
        )
        crea_riunione(segreteria, Organo.objects.get(tipo="COMITATO"), DOMANI)
        r = scarica(client, calendario.crea_token(capi[0].utente))
        testo = r.content.decode()
        assert r["Content-Type"] == "text/calendar" and "no-store" in r["Cache-Control"]
        assert testo.count("BEGIN:VEVENT") == 1
        assert "SUMMARY:Pattuglia E/G: Riunione" in testo and "LOCATION:Sede" in testo
        for riservato in ("segreto", "documenti", "riservato", "Ada", "Comitato"):
            assert riservato not in testo

    def test_annullate_escluse(self, client, segreteria, eg):  # noqa: F811
        r = crea_riunione(segreteria, eg, DOMANI)
        token = calendario.crea_token(segreteria)
        riunioni.annulla(segreteria, r)
        assert "VEVENT" not in scarica(client, token).content.decode()

    def test_giornata_intera_e_caratteri(self, segreteria, eg):  # noqa: F811
        evento = crea_riunione(segreteria, eg, DOMANI, tipo="EVENTO", giornata_intera=True)
        Appuntamento.objects.filter(pk=evento.pk).update(titolo="Uscita, è; lunga " + "è" * 80)
        testo = calendario.ical_per(segreteria)
        assert f"DTSTART;VALUE=DATE:{DOMANI:%Y%m%d}" in testo
        assert f"DTEND;VALUE=DATE:{DOMANI + datetime.timedelta(days=1):%Y%m%d}" in testo
        assert "Uscita\\, è\\; lunga" in testo
        assert all(len(riga.encode()) <= 75 for riga in testo.split("\r\n"))

    def test_token_revocato_sostituito_o_senza_accesso(
        self, client, segreteria, capi
    ):  # noqa: F811
        utente = capi[0].utente
        primo = calendario.crea_token(utente)
        assert scarica(client, primo).status_code == 200
        secondo = calendario.crea_token(utente)
        assert scarica(client, primo).status_code == 404
        utente.stato = StatoUtente.SOSPESO
        utente.save()
        assert scarica(client, secondo).status_code == 404
        utente.stato = StatoUtente.ATTIVO
        utente.save()
        calendario.revoca_token(utente)
        assert scarica(client, secondo).status_code == 404
        assert scarica(client, "inventato").status_code == 404
        assert not TokenCalendario.objects.filter(token_hash__in=[primo, secondo]).exists()

    def test_pagina(self, client, segreteria):
        client.force_login(segreteria)
        url = reverse("pattuglie:calendario_link")
        assert "Crea il link" in client.get(url).content.decode()
        assert "/ical/" in client.post(url).content.decode()
        assert "/ical/" not in client.get(url).content.decode()
        client.post(url, {"revoca": "1"})
        assert calendario.token_valido(segreteria) is None


class Google:
    """Finto calendario: registra le chiamate e risponde con gli stati dati."""

    def __init__(self, monkeypatch, *stati):
        self.chiamate, self.stati = [], list(stati)
        monkeypatch.setattr(google_calendar, "_token", lambda: "token")
        monkeypatch.setattr("requests.request", self._rispondi)

    def _rispondi(self, metodo, url, **kwargs):
        self.chiamate.append((metodo, url.rsplit("/", 1)[1], kwargs.get("json")))
        stato = self.stati.pop(0) if self.stati else 200
        risposta = MagicMock(status_code=stato)
        if stato >= 400:
            risposta.raise_for_status.side_effect = OSError(stato)
        return risposta


class TestGoogle:
    @pytest.fixture(autouse=True)
    def configurato(self, settings):
        settings.CALENDAR_ID = "zona@group.calendar.google.com"

    def test_crea_poi_non_ripete(self, monkeypatch, segreteria, eg):  # noqa: F811
        r = crea_riunione(segreteria, eg, DOMANI, descrizione="Riservata")
        google = Google(monkeypatch, 404)
        assert google_calendar.sincronizza() == 1
        assert [c[0] for c in google.chiamate] == ["PUT", "POST"]
        corpo = google.chiamate[1][2]
        assert corpo["id"] == f"appuntamento{r.pk}" and corpo["location"] == "Sede"
        assert set(corpo) == {"id", "status", "summary", "location", "start", "end"}
        assert google_calendar.sincronizza() == 0

    def test_annullata_e_ripristinata(self, monkeypatch, segreteria, eg):  # noqa: F811
        r = crea_riunione(segreteria, eg, DOMANI)
        google = Google(monkeypatch, 200, 410, 200)
        google_calendar.sincronizza()
        riunioni.annulla(segreteria, r)
        assert google_calendar.sincronizza() == 1
        riunioni.ripristina(segreteria, r)
        assert google_calendar.sincronizza() == 1
        assert [c[0] for c in google.chiamate] == ["PUT", "DELETE", "PUT"]

    def test_un_errore_si_riprova(self, monkeypatch, segreteria, eg):  # noqa: F811
        crea_riunione(segreteria, eg, DOMANI)
        crea_riunione(segreteria, eg, DOMANI)
        Google(monkeypatch, 500)
        assert google_calendar.sincronizza() == 1
        assert google_calendar.sincronizza() == 1

    def test_il_comitato_non_va_su_google(self, monkeypatch, segreteria):
        google = Google(monkeypatch)
        crea_riunione(segreteria, Organo.objects.get(tipo="COMITATO"), DOMANI)
        assert google_calendar.sincronizza() == 0 and not google.chiamate

    def test_parte_al_salvataggio(
        self, monkeypatch, segreteria, eg, django_capture_on_commit_callbacks  # noqa: F811
    ):
        google = Google(monkeypatch)
        with django_capture_on_commit_callbacks(execute=True):
            crea_riunione(segreteria, eg, DOMANI)
        assert len(google.chiamate) == 1

    def test_non_configurato(self, settings, monkeypatch, segreteria, eg):  # noqa: F811
        settings.CALENDAR_ID = ""
        google = Google(monkeypatch)
        crea_riunione(segreteria, eg, DOMANI)
        assert google_calendar.sincronizza() == 0 and not google.chiamate

    def test_chiave_malformata_non_compare_nell_errore(self, settings):
        settings.CALENDAR_SERVICE_ACCOUNT_JSON = '{"private_key": "SEGRETO'
        with pytest.raises(Exception) as errore:
            google_calendar._service_account()
        assert "SEGRETO" not in str(errore.value) and errore.value.__suppress_context__


def test_il_mcz_vede_anche_il_comitato(segreteria):
    crea_riunione(segreteria, Organo.objects.get(tipo="COMITATO"), DOMANI)
    mcz = persona("mcz@campania.agesci.it", Ruolo.Tipo.MCZ)
    assert "Comitato di Zona" in calendario.ical_per(mcz)
