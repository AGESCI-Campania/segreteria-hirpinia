"""Il Comitato di Zona vede le richieste di contributo (D-72): i membri eletti (MCZ) le
valutano, il Consigliere Generale (CGZ) no, nessuno dei due inserisce, importa o allega.
Matrice dei ruoli su ogni pagina e su ogni POST diretto."""

import datetime
from decimal import Decimal

import pytest
from allauth.mfa.models import Authenticator
from django.core.exceptions import PermissionDenied
from django.urls import URLPattern, get_resolver, reverse

from apps.accounts.models import Ruolo, StatoUtente, TipoUtente, Utente
from apps.anagrafica.models import Capo, CensimentoCapo
from apps.contributi.models import (
    AllegatoPartecipazione,
    Campagna,
    DichiarazioneNessunRimborso,
    Partecipazione,
    StatoCampagna,
    StatoPartecipazione,
    TipologiaCampo,
)
from apps.contributi.riepilogo_gruppi import (
    dichiara_nessun_rimborso,
    revoca_dichiarazione_nessun_rimborso,
)
from apps.core.menu import sezioni_menu
from apps.organizzazione.models import Gruppo

pytestmark = pytest.mark.django_db

ANNO = 2026
IBAN = "IT60X0542811101000000123456"
INTESTAZIONE = "Conto di prova del gruppo"
Tipo = Ruolo.Tipo

LETTURA = ("campagna_lista", "campagna_dettaglio", "campagna_riepilogo_gruppi")
VALUTAZIONE = (
    "partecipazione_approva",
    "partecipazione_respingi",
    "partecipazione_richiedi_documenti",
)
INSERIMENTO = (
    "partecipazione_inserisci",
    "partecipazioni_ricerca_soci_autocomplete",
    "partecipazione_allegato_carica",
    "partecipazioni_import_anteprima",
    "partecipazioni_import_conferma",
    "partecipazioni_modello_xlsx",
    "importazione_partecipazioni_dettaglio",
)
GESTIONE = (
    "campagna_crea",
    "campagna_modifica",
    "campagna_avvia_valutazione",
    "campagna_simula",
    "campagna_chiudi",
    "campagna_riapri",
    "campagna_bonifici",
    "campagna_liquida",
    "campagna_riepilogo_pdf",
)


@pytest.fixture
def gruppo() -> Gruppo:
    return Gruppo.objects.create(
        codice="E0133", nome="AVELLINO 1", iban=IBAN, intestazione_conto=INTESTAZIONE
    )


@pytest.fixture
def entra(client, gruppo):
    def _entra(tipo) -> Utente:
        utente = Utente.objects.create(
            username=f"u-{tipo}",
            email=f"{tipo.lower()}@campania.agesci.it",
            tipo=TipoUtente.PERSONA,
            stato=StatoUtente.ATTIVO,
        )
        Ruolo.objects.create(utente=utente, tipo=tipo, gruppo=gruppo if tipo == Tipo.CG else None)
        Authenticator.objects.create(
            user=utente, type=Authenticator.Type.TOTP, data={"secret": "x"}
        )
        client.force_login(utente)
        return utente

    return _entra


@pytest.fixture
def partecipazione(gruppo) -> Partecipazione:
    capo = Capo.objects.create(codice_socio="10001", nome="MARIO", cognome="ROSSI")
    CensimentoCapo.objects.create(capo=capo, anno_scout=ANNO, gruppo=gruppo)
    campagna = Campagna.objects.create(
        anno=ANNO,
        budget=Decimal("1000.00"),
        data_inizio_inserimento=datetime.date(2025, 10, 1),
        data_fine_inserimento=datetime.date(2026, 9, 30),
    )
    return Partecipazione.objects.create(
        campagna=campagna,
        capo=capo,
        gruppo=gruppo,
        tipologia=TipologiaCampo.objects.get(codice="CFM"),
        data_inizio=datetime.date(2026, 6, 1),
        data_fine=datetime.date(2026, 6, 8),
        quota_versata=Decimal("10.00"),
        stato=StatoPartecipazione.INSERITA,
    )


def in_stato(partecipazione, stato_campagna, stato=StatoPartecipazione.INSERITA):
    Campagna.objects.filter(pk=partecipazione.campagna_id).update(stato=stato_campagna)
    Partecipazione.objects.filter(pk=partecipazione.pk).update(stato=stato)


def indirizzo(nome, p) -> str:
    argomenti = {
        "campagna_id": p.campagna_id,
        "pk": p.pk if nome in (*VALUTAZIONE, "partecipazione_allegato_carica") else p.campagna_id,
    }
    (schema,) = (
        u
        for u in get_resolver("apps.contributi.urls").url_patterns
        if isinstance(u, URLPattern) and u.name == nome
    )
    usati = {k: argomenti[k] for k in schema.pattern.converters}
    return reverse(f"contributi:{nome}", kwargs=usati)


def test_ogni_pagina_e_nella_matrice():
    """Una pagina nuova va aggiunta a uno dei quattro insiemi qui sopra; i documenti
    hanno la loro matrice in `test_views_allegato.py`."""
    nomi = {u.name for u in get_resolver("apps.contributi.urls").url_patterns}
    assert nomi == {*LETTURA, *VALUTAZIONE, *INSERIMENTO, *GESTIONE, "allegato_scarica"}


class TestMatrice:
    @pytest.mark.parametrize(
        ("tipo", "atteso"),
        [
            (Tipo.SEGRETERIA, 200),
            (Tipo.CG, 200),
            (Tipo.MCZ, 200),
            (Tipo.CGZ, 200),
            (Tipo.AEZ, 403),
            (Tipo.IABZ, 403),
        ],
    )
    def test_lettura(self, client, entra, partecipazione, tipo, atteso):
        utente = entra(tipo)
        for nome in LETTURA:
            assert client.get(indirizzo(nome, partecipazione)).status_code == atteso, nome
        voci = {v.etichetta for s in sezioni_menu(utente) for v in s.voci}
        assert ("Contributo Fo.Ca." in voci) == (atteso == 200)

    @pytest.mark.parametrize("tipo", [Tipo.MCZ, Tipo.CGZ, Tipo.AEZ])
    @pytest.mark.parametrize("stato", StatoCampagna.values)
    def test_ogni_altra_azione_resta_vietata(self, client, entra, partecipazione, tipo, stato):
        entra(tipo)
        in_stato(partecipazione, stato, StatoPartecipazione.DOCUMENTI_RICHIESTI)
        vietate = (*INSERIMENTO, *GESTIONE, *(() if tipo == Tipo.MCZ else VALUTAZIONE))
        for nome in vietate:
            url = indirizzo(nome, partecipazione)
            assert client.get(url).status_code in (403, 405), nome
            assert client.post(url).status_code in (403, 405), nome
            assert 403 in (client.get(url).status_code, client.post(url).status_code), nome
        partecipazione.refresh_from_db()
        assert partecipazione.stato == StatoPartecipazione.DOCUMENTI_RICHIESTI
        assert Campagna.objects.get().stato == stato
        assert not AllegatoPartecipazione.objects.exists()

    @pytest.mark.parametrize(
        ("tipo", "atteso"),
        [(Tipo.MCZ, 302), (Tipo.SEGRETERIA, 302), (Tipo.CGZ, 403), (Tipo.CG, 403)],
    )
    def test_valutazione(self, client, entra, partecipazione, tipo, atteso):
        entra(tipo)
        in_stato(partecipazione, StatoCampagna.IN_VALUTAZIONE)
        url = indirizzo("partecipazione_approva", partecipazione)
        risposta = client.post(url)
        assert risposta.status_code == atteso
        partecipazione.refresh_from_db()
        assert (partecipazione.stato == StatoPartecipazione.APPROVATA) == (atteso == 302)
        if atteso == 302:  # si torna su una pagina che si può aprire
            assert client.get(risposta.url).status_code == 200


class TestRiepilogoGruppi:
    @pytest.mark.parametrize("tipo", [Tipo.MCZ, Tipo.CGZ, Tipo.AEZ])
    @pytest.mark.parametrize("azione", ["dichiara", "revoca"])
    def test_il_post_e_vietato_a_chi_legge(self, client, entra, partecipazione, tipo, azione):
        altro = Gruppo.objects.create(codice="E0199", nome="ALTRO GRUPPO")
        campagna = partecipazione.campagna
        utente = entra(tipo)
        if azione == "revoca":
            DichiarazioneNessunRimborso.objects.create(campagna=campagna, gruppo=altro)
        url = indirizzo("campagna_riepilogo_gruppi", partecipazione)
        dati = {"gruppo": altro.codice, "azione": azione}
        assert client.post(url, dati).status_code == 403
        # Anche nel service layer, non solo nella vista.
        with pytest.raises(PermissionDenied):
            dichiara_nessun_rimborso(utente=utente, campagna=campagna, gruppo=altro)
        with pytest.raises(PermissionDenied):
            revoca_dichiarazione_nessun_rimborso(utente=utente, campagna=campagna, gruppo=altro)
        assert DichiarazioneNessunRimborso.objects.exists() == (azione == "revoca")

    @pytest.mark.parametrize(("tipo", "visibile"), [(Tipo.CGZ, False), (Tipo.SEGRETERIA, True)])
    def test_pulsanti(self, client, entra, partecipazione, tipo, visibile):
        Gruppo.objects.create(codice="E0199", nome="ALTRO GRUPPO")
        entra(tipo)
        pagina = client.get(indirizzo("campagna_riepilogo_gruppi", partecipazione)).text
        assert ("Dichiara nessun rimborso" in pagina) == visibile


class TestPagine:
    INSERISCI = ("Inserisci partecipazione", "Carica da xlsx/CSV", "Scarica modello")
    VALUTA = ("Approva</button>", ">Respingi<", "Richiedi documenti</a>")

    @pytest.mark.parametrize(
        ("tipo", "inserisce", "valuta"),
        [
            (Tipo.MCZ, False, True),
            (Tipo.CGZ, False, False),
            (Tipo.CG, True, False),
            (Tipo.SEGRETERIA, True, True),
        ],
    )
    def test_pulsanti_del_dettaglio(self, client, entra, partecipazione, tipo, inserisce, valuta):
        entra(tipo)
        url = indirizzo("campagna_dettaglio", partecipazione)
        aperta = client.get(url).text
        assert "ROSSI" in aperta
        for testo in self.INSERISCI:
            assert (testo in aperta) == inserisce, testo
        in_stato(partecipazione, StatoCampagna.IN_VALUTAZIONE)
        valutazione = client.get(url).text
        for testo in self.VALUTA:
            assert (testo in valutazione) == valuta, testo
        in_stato(
            partecipazione, StatoCampagna.IN_VALUTAZIONE, StatoPartecipazione.DOCUMENTI_RICHIESTI
        )
        assert ("Carica allegato" in client.get(url).text) == inserisce

    @pytest.mark.parametrize("tipo", [Tipo.MCZ, Tipo.CGZ])
    @pytest.mark.parametrize("stato", StatoCampagna.values)
    def test_mai_iban_ne_intestazione(self, client, entra, partecipazione, tipo, stato):
        entra(tipo)
        in_stato(partecipazione, stato)
        for nome in LETTURA:
            pagina = client.get(indirizzo(nome, partecipazione))
            assert pagina.status_code == 200
            assert IBAN not in pagina.text and INTESTAZIONE not in pagina.text
            assert "Impostazioni</a>" not in pagina.text and "Nuova campagna" not in pagina.text
