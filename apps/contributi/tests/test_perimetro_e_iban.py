"""Chi vede un'importazione, il motivo dei documenti richiesti e gli IBAN dei bonifici."""

from __future__ import annotations

from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse

from apps.contributi.bonifici import RigaBonifico, verifica_iban
from apps.contributi.models import AllegatoPartecipazione, ImportazionePartecipazioni
from apps.contributi.valutazione import richiedi_documenti
from apps.core import da_fare

pytestmark = pytest.mark.django_db

IBAN_VALIDO = "IT60X0542811101000000123456"


def test_un_capogruppo_vede_solo_le_importazioni_che_ha_fatto(client, scena):
    importazione = ImportazionePartecipazioni.objects.create(
        campagna=scena.campagna, file="x.csv", utente=scena.cg, conteggi={"gia_presenti": 2}
    )
    url = reverse("contributi:importazione_partecipazioni_dettaglio", args=[importazione.pk])
    for utente, atteso in ((scena.cg, 200), (scena.altro_cg, 403), (scena.segreteria, 200)):
        client.force_login(utente)
        pagina = client.get(url)
        assert pagina.status_code == atteso
        assert "gia_presenti" not in pagina.text
        assert ("Partecipazioni già presenti" in pagina.text) is (atteso == 200)


def _riga(codice: str, iban: str) -> RigaBonifico:
    return RigaBonifico(codice, codice, "Conto", iban, Decimal("10.00"), "Causale")


def test_il_file_bonifici_non_esce_con_un_iban_mancante_o_sbagliato():
    verifica_iban([_riga("E0001", IBAN_VALIDO)])
    sbagliato = IBAN_VALIDO[:-1] + "7"
    with pytest.raises(ValidationError) as errore:
        verifica_iban([_riga("E0001", IBAN_VALIDO), _riga("E0003", sbagliato), _riga("E0002", "")])
    assert "E0002, E0003" in str(errore.value)
    assert sbagliato not in str(errore.value) and "E0001" not in str(errore.value)


def test_il_gruppo_ritrova_quali_documenti_servono(client, scena):
    richiedi_documenti(
        utente=scena.mcz, partecipazione=scena.partecipazione, motivo="Serve l'attestato"
    )
    client.force_login(scena.cg)
    carica = reverse(
        "contributi:partecipazione_allegato_carica",
        args=[scena.campagna.pk, scena.partecipazione.pk],
    )
    for url in (carica, reverse("contributi:campagna_dettaglio", args=[scena.campagna.pk])):
        assert "Serve l&#x27;attestato" in client.get(url).content.decode()


def test_da_fare_passa_dal_gruppo_a_chi_valuta(scena):
    def testi(utente):
        return [v.testo for v in da_fare.voci(utente) if "partecipazion" in v.testo]

    assert testi(scena.mcz) == ["partecipazione da valutare (2026)"] and testi(scena.cg) == []
    richiedi_documenti(utente=scena.mcz, partecipazione=scena.partecipazione, motivo="Attestato")
    assert testi(scena.mcz) == []
    assert testi(scena.cg) == ["partecipazione con un documento da caricare"]
    AllegatoPartecipazione.objects.create(
        partecipazione=scena.partecipazione, file="a.pdf", caricato_da=scena.cg
    )
    assert testi(scena.mcz) == ["partecipazione da valutare (2026)"] and testi(scena.cg) == []
