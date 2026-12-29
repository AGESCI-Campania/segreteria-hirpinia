"""Un'operazione già fatta dà un messaggio, mai un errore, e non rifà gli effetti."""

from types import SimpleNamespace

import pytest
from django.core import mail
from django.core.exceptions import ValidationError
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from apps.contributi.campagne import chiudi_campagna
from apps.contributi.models import Campagna, Partecipazione, StatoCampagna
from apps.contributi.valutazione import (
    approva_partecipazione,
    respingi_partecipazione,
    richiedi_documenti,
)


def _url(nome: str, scena) -> str:
    return reverse(f"contributi:campagna_{nome}", args=[scena.campagna.pk])


def _in_stato(scena, stato: str) -> None:
    Campagna.objects.filter(pk=scena.campagna.pk).update(stato=stato)


class TestCampagna:
    @pytest.mark.parametrize(
        ("azione", "dallo_stato", "messaggio"),
        [
            ("avvia_valutazione", "APERTA", "Questa campagna è già in valutazione"),
            ("riapri", "IN_VALUTAZIONE", "Questa campagna è già aperta"),
            ("chiudi", "IN_VALUTAZIONE", "Questa campagna è già chiusa"),
        ],
    )
    def test_due_volte(self, client, scena, azione, dallo_stato, messaggio):
        Partecipazione.objects.all().delete()
        _in_stato(scena, dallo_stato)
        client.force_login(scena.segreteria)
        assert messaggio not in client.post(_url(azione, scena), follow=True).text
        risposta = client.post(_url(azione, scena), follow=True)
        assert risposta.status_code == 200
        assert messaggio in risposta.text

    def test_liquidata_due_volte(self, client, scena):
        _in_stato(scena, StatoCampagna.CHIUSA)
        client.force_login(scena.segreteria)
        dati = {"data_liquidazione": "2026-09-25", "riferimento_bonifico": "Distinta 1"}
        assert client.post(_url("liquida", scena), dati).status_code == 302
        dati["riferimento_bonifico"] = "Distinta 2"
        risposta = client.post(_url("liquida", scena), dati, follow=True)
        assert "è già liquidata" in risposta.text
        assert Campagna.objects.get().riferimento_bonifico == "Distinta 1"

    def test_da_uno_stato_sbagliato(self, client, scena):
        _in_stato(scena, StatoCampagna.CHIUSA)
        client.force_login(scena.segreteria)
        assert "non si può riaprire" in client.post(_url("riapri", scena), follow=True).text

    def test_conta_lo_stato_vero_e_la_riga_si_blocca(self, scena):
        """`scena.campagna` è rimasta indietro, come in due richieste insieme."""
        Partecipazione.objects.all().delete()
        richiesta = SimpleNamespace(session={})
        with CaptureQueriesContext(connection) as query:
            chiudi_campagna(richiesta, utente=scena.segreteria, campagna=scena.campagna)
        assert any("FOR UPDATE" in q["sql"] for q in query)
        with pytest.raises(ValidationError, match="già chiusa"):
            chiudi_campagna(richiesta, utente=scena.segreteria, campagna=scena.campagna)


class TestPartecipazione:
    @pytest.mark.parametrize(
        ("azione", "dati", "messaggio", "email"),
        [
            (approva_partecipazione, {}, "già stata approvata", 0),
            (respingi_partecipazione, {"motivazione": "No"}, "già stata respinta", 1),
            (richiedi_documenti, {"motivo": "Attestato"}, "già stati richiesti", 1),
        ],
    )
    def test_due_volte_una_sola_email(
        self, scena, azione, dati, messaggio, email, django_capture_on_commit_callbacks
    ):
        argomenti = {"utente": scena.mcz, "partecipazione": scena.partecipazione, **dati}
        with django_capture_on_commit_callbacks(execute=True):
            with CaptureQueriesContext(connection) as query:
                azione(**argomenti)
            with pytest.raises(ValidationError, match=messaggio):
                azione(**argomenti)
        assert sum("FOR UPDATE" in q["sql"] for q in query) == 2  # campagna e partecipazione
        assert len(mail.outbox) == email

    def test_messaggio_nella_pagina(self, client, scena):
        p = scena.partecipazione
        client.force_login(scena.mcz)
        approva = reverse("contributi:partecipazione_approva", args=[p.campagna_id, p.pk])
        client.post(approva)
        assert "già stata approvata" in client.post(approva, follow=True).text


def test_conferme_nella_pagina(client, scena):
    client.force_login(scena.segreteria)
    pagina = client.get(_url("dettaglio", scena)).text
    assert pagina.count("data-conferma=") == 3  # riapri, chiudi, approva
    assert "si congelano" in pagina
    _in_stato(scena, StatoCampagna.APERTA)
    assert client.get(_url("dettaglio", scena)).text.count("data-conferma=") == 1
