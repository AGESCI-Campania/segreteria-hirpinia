"""Nomine preparate per una data futura (D-72): nessun processo le attiva, il
ruolo ha già la sua data di inizio."""

import datetime

import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Delega, Ruolo
from apps.accounts.permessi import ruoli_effettivi, utenti_con_ruoli
from apps.accounts.ruoli_derivati import Periodo, unisci_periodi
from apps.organizzazione.models import AnnoAssociativo
from apps.pattuglie import nomine, organigramma
from apps.pattuglie.models import RuoloInZona

from .conftest import ANNO, crea_capo, crea_comitato, crea_incarico, persona, richiesta

pytestmark = pytest.mark.django_db

UN_GIORNO = datetime.timedelta(days=1)


@pytest.fixture
def oggi(monkeypatch):
    """Data fissa a metà anno: i periodi dei test ci stanno sempre dentro."""
    giorno = AnnoAssociativo(anno=ANNO).data_inizio + datetime.timedelta(days=60)
    monkeypatch.setattr(timezone, "localdate", lambda *a, **k: giorno)
    return giorno


def _tipi(utente, giorno):
    return sorted(r.tipo for r in ruoli_effettivi(utente, alla_data=giorno))


def test_il_ruolo_conta_solo_dal_giorno_di_inizio(oggi, nomina):
    utente = persona("luca@example.it", codice_socio="1")
    inizio = oggi + datetime.timedelta(days=30)
    incarico = crea_comitato("Responsabili di Zona", ruolo_tipo=RuoloInZona.RDZ)
    nomina(incarico, crea_capo("1", "Luca"), data_inizio=inizio)

    assert {r.data_inizio for r in utente.ruoli.all()} == {inizio}  # RDZ e CG di E9001
    assert _tipi(utente, oggi) == _tipi(utente, inizio - UN_GIORNO) == []
    assert _tipi(utente, inizio) == ["CG", "RDZ"]
    assert not utenti_con_ruoli([Ruolo.Tipo.RDZ]).exists()
    assert utenti_con_ruoli([Ruolo.Tipo.RDZ], alla_data=inizio).get() == utente


def test_una_delega_non_anticipa_il_ruolo(oggi, nomina):
    utente, delegato = persona("l@example.it", codice_socio="1"), persona("d@example.it")
    inizio = oggi + datetime.timedelta(days=30)
    nomina(crea_comitato(), crea_capo("1", "Luca"), data_inizio=inizio)
    Delega.objects.create(
        delegante=utente, delegato=delegato, ruolo=utente.ruoli.get(), data_fine=inizio
    )
    assert _tipi(delegato, oggi) == []
    assert _tipi(delegato, inizio) == ["MCZ"]


def test_passaggio_di_consegne(oggi, nomina, segreteria):
    uscente = persona("l@example.it", codice_socio="1")
    entrante = persona("m@example.it", codice_socio="2")
    incarico, marco = crea_comitato(), crea_capo("2", "Marco")
    vecchia = nomina(incarico, crea_capo("1", "Luca"))
    ultimo = oggi + datetime.timedelta(days=20)
    with pytest.raises(ValidationError, match="occupato da Luca Prova"):
        nomina(incarico, marco, data_inizio=ultimo + UN_GIORNO)

    nomine.cessa(richiesta(segreteria), vecchia, ultimo)
    vecchia.refresh_from_db()
    assert (vecchia.cessata_il, vecchia.data_fine) == (None, ultimo)
    assert nomine.inizio_predefinito(incarico, "M") == ultimo + UN_GIORNO
    with pytest.raises(ValidationError, match="occupato"):
        nomina(incarico, marco, data_inizio=ultimo)
    nomina(incarico, marco, data_inizio=ultimo + UN_GIORNO)

    assert (_tipi(uscente, ultimo), _tipi(entrante, ultimo)) == (["MCZ"], [])
    dopo = ultimo + UN_GIORNO
    assert (_tipi(uscente, dopo), _tipi(entrante, dopo)) == ([], ["MCZ"])


def test_ultimo_giorno_non_valido(oggi, nomina, segreteria):
    fatta = nomina(crea_incarico(), crea_capo("1", "Luca"))
    for giorno in (oggi - UN_GIORNO, fatta.data_fine + UN_GIORNO):
        with pytest.raises(ValidationError):
            nomine.cessa(richiesta(segreteria), fatta, giorno)


def test_anticipare_la_fine_chiude_il_riporto_nell_anno_dopo(oggi, nomina, segreteria):
    utente = persona("l@example.it", codice_socio="1")
    dopo = AnnoAssociativo(anno=ANNO + 1).data_inizio + datetime.timedelta(days=80)
    lungo = nomina(crea_comitato(), crea_capo("1", "Luca"), data_fine=dopo)
    organigramma.duplica_anno(richiesta(segreteria), ANNO + 1)
    ultimo = oggi + datetime.timedelta(days=10)
    nomine.cessa(richiesta(segreteria), lungo, ultimo)
    lungo.refresh_from_db()
    assert lungo.riportata_in.cessata_il == oggi
    assert utente.ruoli.get().data_fine == ultimo


def test_annullata_prima_dell_inizio(oggi, nomina, segreteria):
    utente = persona("l@example.it", codice_socio="1")
    incarico, capo = crea_incarico(), crea_capo("1", "Luca")
    inizio = oggi + datetime.timedelta(days=30)
    fatta = nomina(incarico, capo, data_inizio=inizio)
    nomine.cessa(richiesta(segreteria), fatta)
    fatta.refresh_from_db()
    assert fatta.mai_iniziata
    assert _tipi(utente, inizio) == []
    nomina(incarico, capo, data_inizio=inizio)  # il posto è di nuovo libero
    assert _tipi(utente, inizio) == ["IABZ"]


def test_anno_successivo_senza_interrompere_il_ruolo(oggi, nomina):
    """Riconferma nell'anno dopo: un solo ruolo, con la nuova scadenza."""
    utente, capo = persona("l@example.it", codice_socio="1"), crea_capo("1", "Luca")
    nomina(crea_comitato(), capo)
    prossimo = crea_comitato(anno_scout=ANNO + 1)
    inizio = AnnoAssociativo(anno=ANNO + 1).data_inizio
    assert nomine.inizio_predefinito(prossimo, "M") == inizio
    nuova = nomina(prossimo, capo, data_inizio=inizio)
    ruolo = utente.ruoli.get()
    assert (ruolo.data_inizio, ruolo.data_fine) == (oggi, nuova.data_fine)


def test_due_periodi_separati_restano_separati(oggi, nomina, segreteria):
    utente, capo = persona("l@example.it", codice_socio="1"), crea_capo("1", "Luca")
    prima = nomina(crea_comitato("Uno"), capo, data_fine=oggi + datetime.timedelta(days=10))
    nomina(crea_comitato("Due"), capo, data_inizio=oggi + datetime.timedelta(days=30))
    assert utente.ruoli.count() == 2
    assert _tipi(utente, oggi + datetime.timedelta(days=20)) == []
    nomine.cessa(richiesta(segreteria), prima)
    assert _tipi(utente, oggi) == []
    assert _tipi(utente, oggi + datetime.timedelta(days=30)) == ["MCZ"]


def test_il_giorno_di_inizio_non_serve_nessun_intervento(oggi, nomina, segreteria, monkeypatch):
    """Un allineamento successivo riconosce il ruolo partito da solo."""
    utente, capo = persona("l@example.it", codice_socio="1"), crea_capo("1", "Luca")
    inizio = oggi + datetime.timedelta(days=30)
    nomina(crea_comitato("Uno"), capo, data_fine=oggi + datetime.timedelta(days=10))
    nomina(crea_comitato("Due"), capo, data_inizio=inizio)
    partito = utente.ruoli.get(data_inizio=inizio)

    monkeypatch.setattr(timezone, "localdate", lambda *a, **k: inizio + UN_GIORNO)
    nomina(crea_incarico(), capo)
    partito.refresh_from_db()
    assert partito.attivo
    finito = utente.ruoli.get(tipo="MCZ", attivo=False)
    assert finito.data_fine == oggi + datetime.timedelta(days=10)


def test_unisci_periodi():
    g = datetime.date(2026, 1, 1)
    d = [g + datetime.timedelta(days=n) for n in range(10)]
    assert unisci_periodi([Periodo(d[2], d[3]), Periodo(d[0], d[1]), Periodo(d[5], d[6])]) == [
        Periodo(d[0], d[3]),
        Periodo(d[5], d[6]),
    ]
    assert unisci_periodi([Periodo(d[0], None), Periodo(d[4], d[5])]) == [Periodo(d[0], None)]
    assert unisci_periodi([Periodo(d[0], d[4]), Periodo(d[2], None)]) == [Periodo(d[0], None)]


class TestPagine:
    def test_solo_i_gestori_vedono_le_nomine_preparate(self, oggi, client, nomina, segreteria):
        incarico = crea_incarico()
        nomina(incarico, crea_capo("1", "Luca"), data_inizio=oggi + UN_GIORNO)
        url = reverse("pattuglie:organigramma")
        client.force_login(persona("m@campania.agesci.it", Ruolo.Tipo.MCZ))
        assert "Luca Prova" not in client.get(url).content.decode()
        client.force_login(segreteria)
        assert "Luca Prova" in client.get(url).content.decode()
        scheda = client.get(reverse("pattuglie:incarico", args=[incarico.pk])).content.decode()
        assert "Prossima nomina" in scheda and "Annulla la nomina" in scheda

    def test_ultimo_giorno_dalla_scheda(self, oggi, client, nomina, segreteria):
        fatta = nomina(crea_incarico(), crea_capo("1", "Luca"))
        client.force_login(segreteria)
        url = reverse("pattuglie:nomina_cessa", args=[fatta.pk])
        client.post(url, {"ultimo_giorno": "non-una-data"})
        fatta.refresh_from_db()
        assert fatta.cessata_il is None
        ultimo = oggi + datetime.timedelta(days=5)
        client.post(url, {"ultimo_giorno": ultimo.isoformat()})
        fatta.refresh_from_db()
        assert (fatta.cessata_il, fatta.data_fine) == (None, ultimo)
        client.post(url, {"ultimo_giorno": oggi.isoformat()})
        fatta.refresh_from_db()
        assert fatta.cessata_il == oggi
