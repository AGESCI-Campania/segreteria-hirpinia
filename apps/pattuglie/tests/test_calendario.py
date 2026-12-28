# ruff: noqa: F811  (le fixture importate da test_riunioni)
"""Link iCal personale e copia su Google Calendar (D-72)."""

import datetime
from unittest.mock import MagicMock
from urllib.parse import parse_qs, urlsplit

import pytest
from django.core.exceptions import PermissionDenied
from django.urls import reverse

from apps.accounts.models import Ruolo, StatoUtente
from apps.pattuglie import calendario, google_calendar, riunioni
from apps.pattuglie.models import Appuntamento, Organo, TipoCalendario, TokenCalendario

from .conftest import persona
from .test_riunioni import (  # noqa: F401  (fixture)
    DOMANI,
    capi,
    composizione_da_ieri,
    crea_riunione,
    eg,
)

pytestmark = pytest.mark.django_db

ZONA, COMITATO, ALLARGATO = TipoCalendario
LINK = reverse("pattuglie:calendario_link")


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
        r = scarica(client, calendario.crea_token(capi[0].utente, ZONA))
        testo = r.content.decode()
        assert r["Content-Type"] == "text/calendar" and "no-store" in r["Cache-Control"]
        assert testo.count("BEGIN:VEVENT") == 1
        assert "SUMMARY:Pattuglia E/G: Riunione" in testo and "LOCATION:Sede" in testo
        for riservato in ("segreto", "documenti", "riservato", "Ada", "Comitato"):
            assert riservato not in testo

    def test_annullate_escluse(self, client, segreteria, eg):  # noqa: F811
        r = crea_riunione(segreteria, eg, DOMANI)
        token = calendario.crea_token(segreteria, ZONA)
        riunioni.annulla(segreteria, r)
        assert "VEVENT" not in scarica(client, token).content.decode()

    def test_giornata_intera_e_caratteri(self, segreteria, eg):  # noqa: F811
        evento = crea_riunione(segreteria, eg, DOMANI, tipo="EVENTO", giornata_intera=True)
        Appuntamento.objects.filter(pk=evento.pk).update(titolo="Uscita, è; lunga " + "è" * 80)
        testo = calendario.ical_per(segreteria, ZONA)
        assert f"DTSTART;VALUE=DATE:{DOMANI:%Y%m%d}" in testo
        assert f"DTEND;VALUE=DATE:{DOMANI + datetime.timedelta(days=1):%Y%m%d}" in testo
        assert "Uscita\\, è\\; lunga" in testo
        assert all(len(riga.encode()) <= 75 for riga in testo.split("\r\n"))

    def test_token_revocato_sostituito_o_senza_accesso(
        self, client, segreteria, capi
    ):  # noqa: F811
        utente = capi[0].utente
        primo = calendario.crea_token(utente, ZONA)
        assert scarica(client, primo).status_code == 200
        secondo = calendario.crea_token(utente, ZONA)
        assert scarica(client, primo).status_code == 404
        utente.stato = StatoUtente.SOSPESO
        utente.save()
        assert scarica(client, secondo).status_code == 404
        utente.stato = StatoUtente.ATTIVO
        utente.save()
        calendario.revoca_token(utente, ZONA)
        assert scarica(client, secondo).status_code == 404
        assert scarica(client, "inventato").status_code == 404
        assert not TokenCalendario.objects.filter(token_hash__in=[primo, secondo]).exists()

    def test_pagina(self, client, segreteria):
        client.force_login(segreteria)
        url = reverse("pattuglie:calendario_link")
        assert "Crea il link" in client.get(url).content.decode()
        assert "/ical/" in client.post(url, {"crea": "ZONA"}).content.decode()
        assert "/ical/" not in client.get(url).content.decode()
        client.post(url, {"revoca": "ZONA"})
        assert calendario.token_validi(segreteria) == {}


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


class TestSeparati:
    """Tre calendari, tre link: Zona, Comitato e Comitato Allargato."""

    @pytest.fixture
    def mcz(self):
        return persona("mcz@campania.agesci.it", Ruolo.Tipo.MCZ)

    @pytest.fixture
    def una_per_organo(self, segreteria, eg):  # noqa: F811
        for tipo in ("CONSIGLIO", "COMITATO", "ALLARGATO"):
            crea_riunione(segreteria, Organo.objects.get(tipo=tipo), DOMANI, titolo=f"Di {tipo}")
        crea_riunione(segreteria, eg, DOMANI, titolo="Di BRANCA")

    def _contenuto(self, client, token):
        risposta = scarica(client, token)
        assert risposta.status_code == 200
        righe = risposta.text.split("\r\n")
        assert (righe[0], righe[-2]) == ("BEGIN:VCALENDAR", "END:VCALENDAR")
        nome = next(r.split(":", 1)[1] for r in righe if r.startswith("X-WR-CALNAME"))
        return nome, {r.rsplit(" ", 1)[1] for r in righe if r.startswith("SUMMARY")}

    def test_contenuti_disgiunti(self, client, mcz, una_per_organo):
        token = [calendario.crea_token(mcz, tipo) for tipo in TipoCalendario]
        assert [self._contenuto(client, t) for t in token] == [
            ("Zona Hirpinia", {"CONSIGLIO", "BRANCA"}),
            ("Comitato di Zona", {"COMITATO"}),
            ("Comitato di Zona Allargato", {"ALLARGATO"}),
        ]

    def test_chi_esce_dal_comitato_ha_un_calendario_vuoto(self, client, capi, una_per_organo):
        """Vuoto e non 404: così il telefono toglie gli appuntamenti."""
        utente = capi[0].utente
        ruolo = Ruolo.objects.create(utente=utente, tipo=Ruolo.Tipo.MCZ)
        comitato, allargato = (calendario.crea_token(utente, t) for t in (COMITATO, ALLARGATO))
        assert self._contenuto(client, comitato)[1] == {"COMITATO"}
        assert self._contenuto(client, allargato)[1] == {"ALLARGATO"}
        ruolo.attivo = False
        ruolo.save()
        assert self._contenuto(client, comitato) == ("Comitato di Zona", set())
        assert self._contenuto(client, allargato) == ("Comitato di Zona Allargato", set())

    def test_senza_piu_accesso_al_modulo(self, client, mcz):
        token = [calendario.crea_token(mcz, tipo) for tipo in TipoCalendario]
        Ruolo.objects.filter(utente=mcz).update(attivo=False)
        assert {scarica(client, t).status_code for t in token} == {404}

    def test_creare_o_revocare_non_tocca_gli_altri(self, client, mcz):
        zona, comitato, allargato = (calendario.crea_token(mcz, t) for t in TipoCalendario)
        nuovo = calendario.crea_token(mcz, COMITATO)
        calendario.revoca_token(mcz, ALLARGATO)
        stati = [scarica(client, t).status_code for t in (zona, comitato, nuovo, allargato)]
        assert stati == [200, 404, 200, 404]

    def test_solo_gli_organi_visibili(self, client, capi):
        utente = capi[0].utente
        for tipo in (COMITATO, ALLARGATO):
            with pytest.raises(PermissionDenied):
                calendario.crea_token(utente, tipo)
        client.force_login(utente)
        pagina = client.get(LINK)
        assert [s["tipo"] for s in pagina.context["schede"]] == [ZONA]
        assert "Comitato" not in pagina.text
        for dati in ({"crea": "COMITATO"}, {"crea": "ALLARGATO"}, {"crea": "ALTRO"}, {}):
            assert client.post(LINK, dati).status_code == 404
        assert not TokenCalendario.objects.exists()

    def test_pulsanti(self, client, mcz, settings):
        settings.SITE_URL = "https://segreteria.example.org"
        client.force_login(mcz)
        risposta = client.post(LINK, {"crea": "COMITATO"})
        link = risposta.context["link"]
        assert link.startswith("https://segreteria.example.org/")
        scaricato = client.get(urlsplit(link).path)
        assert scaricato["Content-Disposition"] == 'inline; filename="comitato-di-zona.ics"'
        webcal = link.replace("https://", "webcal://")
        google = risposta.context["link_google"]
        assert google.startswith(
            "https://calendar.google.com/calendar/r?cid=webcal%3A%2F%2Fsegreteria.example.org%2F"
        )
        assert parse_qs(urlsplit(google).query) == {"cid": [webcal]}
        for indirizzo in (webcal, google):
            assert f'href="{indirizzo}"' in risposta.text
        # Si vedono una volta sola.
        assert "webcal" not in client.get(LINK).text

    def test_la_pagina_non_manda_il_link_altrove(self, client, mcz):
        """Il link non è mai nell'indirizzo della pagina, che comunque non lo passa."""
        client.force_login(mcz)
        risposta = client.post(LINK, {"crea": "ZONA"})
        assert risposta["Referrer-Policy"] == "same-origin"
        assert "no-store" in risposta["Cache-Control"]
        assert 'target="_blank" rel="noopener noreferrer"' in risposta.text

    def test_non_in_impersonificazione(self, client, mcz):
        client.force_login(mcz)
        sessione = client.session
        sessione["hijack_history"] = ["1"]
        sessione.save()
        client.post(LINK, {"crea": "ZONA"})
        assert not TokenCalendario.objects.exists()
