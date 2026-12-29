"""I documenti di una partecipazione si aprono dalla pagina della campagna, solo da chi
vede la partecipazione."""

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from apps.accounts.models import Ruolo
from apps.contributi.models import AllegatoPartecipazione, Partecipazione, StatoPartecipazione


@pytest.fixture
def allegato(scena) -> AllegatoPartecipazione:
    return AllegatoPartecipazione.objects.create(
        partecipazione=scena.partecipazione,
        file=SimpleUploadedFile("attestato.pdf", b"%PDF-prova"),
        tipo="Attestato",
        caricato_da=scena.cg,
    )


def _url(allegato) -> str:
    return reverse("contributi:allegato_scarica", args=[allegato.pk])


def _campagna(client, scena) -> str:
    return client.get(reverse("contributi:campagna_dettaglio", args=[scena.campagna.pk])).text


@pytest.mark.parametrize("chi", ["cg", "segreteria", "mcz"])
def test_chi_vede_la_partecipazione_apre_il_documento(client, scena, allegato, chi):
    client.force_login(getattr(scena, chi))
    pagina = _campagna(client, scena)
    assert _url(allegato) in pagina
    assert allegato.file.url not in pagina
    risposta = client.get(_url(allegato))
    assert risposta.status_code == 200
    assert b"".join(risposta.streaming_content) == b"%PDF-prova"
    assert risposta["Content-Disposition"].startswith("inline")


def test_un_altro_gruppo_non_lo_apre(client, scena, allegato):
    client.force_login(scena.altro_cg)
    assert _url(allegato) not in _campagna(client, scena)
    assert client.get(_url(allegato)).status_code == 403


def test_chi_non_ha_accesso_al_modulo_non_lo_apre(client, scena, allegato):
    assert client.get(_url(allegato)).status_code == 302  # al login
    client.force_login(scena.crea_utente("aez", Ruolo.Tipo.AEZ))
    assert client.get(_url(allegato)).status_code == 403


def test_un_file_html_si_scarica_e_non_si_apre(client, scena, allegato):
    allegato.file.save("pagina.html", SimpleUploadedFile("pagina.html", b"<p>prova</p>"))
    client.force_login(scena.cg)
    assert client.get(_url(allegato))["Content-Disposition"].startswith("attachment")


def test_file_sparito_404(client, scena, allegato):
    allegato.file.storage.delete(allegato.file.name)
    client.force_login(scena.cg)
    assert client.get(_url(allegato)).status_code == 404


class TestCaricamento:
    def _url(self, scena) -> str:
        p = scena.partecipazione
        return reverse("contributi:partecipazione_allegato_carica", args=[p.campagna_id, p.pk])

    def test_un_altro_gruppo_non_vede_nemmeno_la_pagina(self, client, scena):
        client.force_login(scena.altro_cg)
        assert client.get(self._url(scena)).status_code == 404

    def test_se_non_servono_documenti_si_torna_alla_campagna(self, client, scena):
        client.force_login(scena.cg)
        assert "non servono altri documenti" in client.get(self._url(scena), follow=True).text
        Partecipazione.objects.filter(pk=scena.partecipazione.pk).update(
            stato=StatoPartecipazione.DOCUMENTI_RICHIESTI
        )
        assert client.get(self._url(scena)).status_code == 200
