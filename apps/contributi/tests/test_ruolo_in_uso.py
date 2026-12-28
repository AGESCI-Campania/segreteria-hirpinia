# ruff: noqa: F811  (le fixture importate da test_lettura_comitato)
"""Un capogruppo che ha anche un ruolo di Zona inserisce solo da capogruppo e solo
per il suo gruppo (D-73). Solo persone inventate."""

import datetime
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from apps.accounts.models import Ruolo
from apps.accounts.permessi import con_ruolo_in_uso
from apps.accounts.ruolo_in_uso import scelte
from apps.anagrafica.models import Capo, CensimentoCapo
from apps.contributi.importazione_partecipazioni import costruisci_piano_partecipazioni
from apps.contributi.inserimento import inserisci_partecipazione_manuale
from apps.contributi.models import (
    AllegatoPartecipazione,
    DichiarazioneNessunRimborso,
    Partecipazione,
    StatoCampagna,
    StatoPartecipazione,
    TipologiaCampo,
)
from apps.contributi.riepilogo_gruppi import dichiara_nessun_rimborso, gruppi_azionabili
from apps.contributi.valutazione import carica_allegato
from apps.organizzazione.models import Gruppo

from .test_lettura_comitato import (  # noqa: F401  (fixture)
    ANNO,
    GESTIONE,
    INSERIMENTO,
    entra,
    gruppo,
    in_stato,
    indirizzo,
    partecipazione,
)

pytestmark = pytest.mark.django_db

Tipo = Ruolo.Tipo
DI_ZONA = [Tipo.CGZ, Tipo.MCZ, Tipo.AEZ, Tipo.IABZ, Tipo.ISZ]
PERIMETRO = {Tipo.IABZ: {"branca": "EG"}, Tipo.ISZ: {"settore": "Stampa"}}
AVVISO = "Con il ruolo che stai usando non puoi inserire partecipazioni"


@pytest.fixture
def altro():
    gruppo = Gruppo.objects.create(codice="E0199", nome="Gruppo di prova")
    capo = Capo.objects.create(codice_socio="20002", nome="ADA", cognome="PROVA")
    CensimentoCapo.objects.create(capo=capo, anno_scout=ANNO, gruppo=gruppo)
    return gruppo


@pytest.fixture
def doppio(entra):
    """Un capogruppo di E0133 che ha anche un ruolo di Zona."""

    def _doppio(tipo):
        utente = entra(Tipo.CG)
        Ruolo.objects.create(utente=utente, tipo=tipo, **PERIMETRO.get(tipo, {}))
        return utente

    return _doppio


def chiave(utente, tipo) -> str:
    (trovata,) = (s.chiave for s in scelte(utente) if s.chiave.startswith(f"{tipo}:"))
    return trovata


def passa_a(client, utente, tipo) -> None:
    risposta = client.post(reverse("accounts:cambia_ruolo"), {"ruolo": chiave(utente, tipo)})
    assert risposta.status_code == 302


def dati(campagna, codice_socio) -> dict:
    return {
        "campagna": campagna,
        "codice_socio": codice_socio,
        "tipologia": TipologiaCampo.objects.get(codice="CFM"),
        "data_inizio": datetime.date(2026, 7, 1),
        "data_fine": datetime.date(2026, 7, 8),
        "luogo": "Avellino",
        "quota_versata": Decimal("50.00"),
    }


RIGA = {
    "cognome": "PROVA",
    "nome": "ADA",
    "codice_tipologia": "CFM",
    "luogo": "Avellino",
    "data_inizio": "2026-07-01",
    "data_fine": "2026-07-08",
    "quota_versata": "50",
}


@pytest.mark.parametrize("tipo", DI_ZONA)
class TestDalRuoloDiZona:
    def test_ogni_pagina_e_ogni_post_vietati(self, client, doppio, partecipazione, altro, tipo):
        doppio(tipo)
        in_stato(partecipazione, StatoCampagna.APERTA, StatoPartecipazione.DOCUMENTI_RICHIESTI)
        for nome in (*INSERIMENTO, *GESTIONE):
            url = indirizzo(nome, partecipazione)
            codici = {client.get(url).status_code, client.post(url).status_code}
            assert 403 in codici and codici <= {403, 405}, nome
        riepilogo = indirizzo("campagna_riepilogo_gruppi", partecipazione)
        for codice in ("E0133", altro.codice):
            risposta = client.post(riepilogo, {"gruppo": codice, "azione": "dichiara"})
            assert risposta.status_code == 403
        assert Partecipazione.objects.count() == 1
        assert not AllegatoPartecipazione.objects.exists()
        assert not DichiarazioneNessunRimborso.objects.exists()

    def test_anche_nel_service_layer(self, doppio, partecipazione, altro, tipo):
        utente = doppio(tipo)
        utente = con_ruolo_in_uso(utente, chiave(utente, tipo))
        campagna = partecipazione.campagna
        in_stato(partecipazione, StatoCampagna.APERTA, StatoPartecipazione.DOCUMENTI_RICHIESTI)
        partecipazione.refresh_from_db()
        for codice in ("10001", "20002"):
            with pytest.raises(PermissionDenied):
                inserisci_partecipazione_manuale(utente=utente, **dati(campagna, codice))
        with pytest.raises(PermissionDenied):
            costruisci_piano_partecipazioni([], campagna=campagna, utente=utente)
        with pytest.raises(PermissionDenied):
            allegato = SimpleUploadedFile("a.pdf", b"%PDF-1.4")
            carica_allegato(utente=utente, partecipazione=partecipazione, file=allegato)
        with pytest.raises(PermissionDenied):
            dichiara_nessun_rimborso(utente=utente, campagna=campagna, gruppo=altro)
        assert gruppi_azionabili(utente, campagna) == set()


@pytest.mark.parametrize("tipo", DI_ZONA)
def test_da_capogruppo_solo_il_proprio_gruppo(client, doppio, partecipazione, altro, tipo):
    utente = doppio(tipo)
    passa_a(client, utente, Tipo.CG)
    campagna = partecipazione.campagna
    campagna.data_fine_inserimento = datetime.date.today()
    campagna.save()
    pagina = client.get(indirizzo("campagna_dettaglio", partecipazione))
    assert "Inserisci partecipazione" in pagina.text and AVVISO not in pagina.text
    utente = pagina.wsgi_request.user
    assert gruppi_azionabili(utente, campagna) == {"E0133"}
    inserita = inserisci_partecipazione_manuale(utente=utente, **dati(campagna, "10001"))
    assert inserita.gruppo_id == "E0133"
    with pytest.raises(PermissionDenied):
        inserisci_partecipazione_manuale(utente=utente, **dati(campagna, "20002"))
    piano = costruisci_piano_partecipazioni(
        [{**RIGA, "codice_socio": "20002"}], campagna=campagna, utente=utente
    )
    assert not piano.valide and piano.anomalie


class TestAvviso:
    @pytest.mark.parametrize("tipo", [Tipo.CGZ, Tipo.MCZ])
    def test_pulsante_verso_il_ruolo_che_inserisce(self, client, doppio, partecipazione, tipo):
        doppio(tipo)
        url = indirizzo("campagna_dettaglio", partecipazione)
        pagina = client.get(url).text
        assert AVVISO in pagina and "Passa a Capogruppo — AVELLINO 1" in pagina
        assert f'name="next" value="{url}"' in pagina

    @pytest.mark.parametrize("stato", [s for s in StatoCampagna if s != StatoCampagna.APERTA])
    def test_solo_a_campagna_aperta(self, client, doppio, partecipazione, stato):
        doppio(Tipo.CGZ)
        in_stato(partecipazione, stato)
        assert AVVISO not in client.get(indirizzo("campagna_dettaglio", partecipazione)).text

    def test_non_a_chi_non_ha_un_ruolo_che_inserisce(self, client, entra, partecipazione):
        utente = entra(Tipo.CGZ)
        url = indirizzo("campagna_dettaglio", partecipazione)
        assert AVVISO not in client.get(url).text
        Ruolo.objects.create(utente=utente, tipo=Tipo.MCZ)
        assert AVVISO not in client.get(url).text

    def test_solo_i_ruoli_utili(self, client, doppio, partecipazione):
        utente = doppio(Tipo.CGZ)
        Ruolo.objects.create(utente=utente, tipo=Tipo.IABZ, branca="EG")
        pagina = client.get(indirizzo("campagna_dettaglio", partecipazione)).text
        assert "Passa a Capogruppo" in pagina and "Passa a Incaricato" not in pagina
