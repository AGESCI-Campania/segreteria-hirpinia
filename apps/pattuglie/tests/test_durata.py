"""Durata degli incarichi: fine proposta, anni in continuità, avvisi."""

import datetime

import pytest
from django.core.exceptions import ValidationError

from apps.accounts.models import Ruolo
from apps.organizzazione.models import AnnoAssociativo
from apps.pattuglie import durata, nomine, organigramma
from apps.pattuglie.models import (
    AreaIncarico,
    IncaricoZona,
    MandatoPassato,
    NominaZona,
    RuoloInZona,
)

from .conftest import ANNO, crea_capo, crea_comitato, crea_incarico, persona, richiesta

pytestmark = pytest.mark.django_db
D = datetime.date


def _periodo(incarico, capo, dal, al, posto="UNICO", **kwargs):
    return NominaZona.objects.create(
        incarico=incarico, capo=capo, posto=posto, data_inizio=dal, data_fine=al, **kwargs
    )


@pytest.fixture
def capo():
    return crea_capo("1", "Luca")


@pytest.fixture
def rdz():
    return crea_comitato("RdZ", ruolo_tipo=RuoloInZona.RDZ)


@pytest.fixture
def eletti():
    return crea_comitato("Eletti", diarchia=False, piu_persone=True)


@pytest.mark.parametrize(
    ("data", "mesi", "attesa"),
    [
        (D(2026, 12, 18), 48, D(2030, 12, 18)),
        (D(2028, 2, 29), 12, D(2029, 2, 28)),
        (D(2028, 2, 29), 48, D(2032, 2, 29)),
        (D(2026, 8, 31), 6, D(2027, 2, 28)),
    ],
)
def test_sposta(data, mesi, attesa):
    assert durata.sposta(data, mesi) == attesa


class TestProposta:
    @pytest.mark.parametrize(("anni", "restano"), [(0, 4), (1, 4), (2, 4), (3, 3), (4, 2), (5, 1)])
    def test_quanto_manca_a_sei_anni(self, capo, rdz, anni, restano):
        inizio = D(2026, 12, 18)
        if anni:
            MandatoPassato.objects.create(
                capo=capo, tipo="MCZ", dal=D(2026 - anni, 12, 18), al=inizio
            )
        assert durata.proposta(rdz, capo, inizio).fine == D(2026 + restano, 12, 18)

    def test_senza_persona_quattro_anni(self, rdz):
        assert durata.proposta(rdz, None, D(2026, 12, 18)).fine == D(2030, 12, 18)

    def test_l_ultimo_giorno_e_compreso(self, capo, rdz):
        """Mandati da ottobre a settembre: sono anni interi."""
        MandatoPassato.objects.create(capo=capo, tipo="MCZ", dal=D(2020, 10, 1), al=D(2022, 9, 30))
        MandatoPassato.objects.create(capo=capo, tipo="RDZ", dal=D(2022, 10, 1), al=D(2026, 9, 30))
        assert str(durata.gia_fatto(capo, rdz, D(2026, 10, 1))) == "6 anni"
        assert durata.proposta(rdz, capo, D(2026, 10, 1)).fine is None
        assert str(durata.gia_fatto(capo, rdz, D(2022, 10, 1))) == "2 anni"

    def test_oltre_sei_anni_sceglie_chi_nomina(self, capo, rdz):
        MandatoPassato.objects.create(capo=capo, tipo="RDZ", dal=D(2020, 1, 1), al=D(2026, 1, 1))
        proposta = durata.proposta(rdz, capo, D(2026, 1, 2))
        assert proposta.fine is None and "6 anni" in proposta.nota

    @pytest.mark.parametrize(
        ("inizio", "conta"),
        [(D(2026, 5, 31), True), (D(2026, 6, 1), False), (D(2027, 1, 1), False)],
    )
    def test_continuita_sotto_i_sei_mesi(self, capo, rdz, inizio, conta):
        MandatoPassato.objects.create(capo=capo, tipo="RDZ", dal=D(2021, 12, 1), al=D(2025, 12, 1))
        assert bool(durata.gia_fatto(capo, rdz, inizio)) is conta

    def test_assistente_sempre_tre_anni(self, capo):
        ae = crea_comitato("AE", ruolo_tipo=RuoloInZona.AEZ, diarchia=False)
        _periodo(ae, capo, D(2017, 12, 9), D(2026, 12, 9))
        assert durata.proposta(ae, capo, D(2026, 12, 9)).fine == D(2029, 12, 9)
        assert not durata.avvisi(ae, capo, D(2026, 12, 9), D(2029, 12, 9))

    def test_gli_altri_incarichi_contano_solo_se_stessi(self, capo, rdz):
        branca = crea_incarico()
        _periodo(rdz, capo, D(2022, 12, 1), D(2026, 12, 1))
        assert not durata.gia_fatto(capo, branca, D(2026, 12, 1))
        _periodo(branca, capo, D(2022, 12, 1), D(2026, 12, 1))
        assert durata.proposta(branca, capo, D(2026, 12, 1)).fine == D(2028, 12, 1)

    def test_riporti_e_sovrapposizioni_contano_una_volta(self, capo, rdz, eletti):
        prima = _periodo(rdz, capo, D(2024, 12, 1), D(2026, 12, 1), "M")
        dopo = crea_comitato("RdZ", ruolo_tipo=RuoloInZona.RDZ, anno_scout=ANNO + 1)
        _periodo(dopo, capo, D(2024, 12, 1), D(2026, 12, 1), "M", riportata_da=prima)
        _periodo(eletti, capo, D(2024, 12, 1), D(2025, 12, 1), "VARI")
        assert str(durata.gia_fatto(capo, rdz, D(2026, 12, 1))) == "2 anni"

    def test_delega_di_chi_e_in_comitato(self, capo, eletti):
        """Si propone la fine del mandato, ma può durare i suoi 4 anni."""
        delega = crea_incarico("Fo.Ca.", area=AreaIncarico.DELEGHE, ruolo_tipo="", ruolo_branca="")
        inizio = D(ANNO - 1, 12, 1)
        assert durata.proposta(delega, capo, inizio).fine == D(ANNO + 3, 12, 1)
        _periodo(eletti, capo, inizio, D(ANNO + 1, 5, 1), "VARI")
        proposta = durata.proposta(delega, capo, inizio)
        assert proposta.fine == D(ANNO + 1, 5, 1)
        assert [fine for _, fine in proposta.scelte] == [D(ANNO + 1, 5, 1), D(ANNO + 3, 12, 1)]
        esito = nomine.verifica_nomina(delega, capo, "M", inizio, D(ANNO + 1, 5, 2))
        assert not esito.blocchi
        assert any("continua anche dopo" in a for a in esito.avvisi)
        esito = nomine.verifica_nomina(delega, capo, "M", inizio, D(ANNO + 1, 5, 1))
        assert not any("continua anche dopo" in a for a in esito.avvisi)

    def test_delega_una_data_sola_se_coincidono(self, capo, eletti):
        delega = crea_incarico("Fo.Ca.", area=AreaIncarico.DELEGHE, ruolo_tipo="", ruolo_branca="")
        inizio = D(ANNO - 1, 12, 1)
        _periodo(eletti, capo, inizio, D(ANNO + 3, 12, 1), "VARI")
        proposta = durata.proposta(delega, capo, inizio)
        assert proposta.fine == D(ANNO + 3, 12, 1) and proposta.scelte == ()

    def test_delega_con_gli_anni_gia_fatti(self, capo, eletti):
        """La seconda data conta gli anni in continuità nella delega."""
        delega = crea_incarico("Fo.Ca.", area=AreaIncarico.DELEGHE, ruolo_tipo="", ruolo_branca="")
        inizio = D(ANNO - 1, 12, 1)
        _periodo(delega, capo, durata.sposta(inizio, -48), inizio, "M")
        _periodo(eletti, capo, inizio, D(ANNO, 5, 1), "VARI")
        scelte = durata.proposta(delega, capo, inizio).scelte
        assert [fine for _, fine in scelte] == [D(ANNO, 5, 1), D(ANNO + 1, 12, 1)]


class TestAvvisi:
    def test_oltre_sei_anni_si_puo_confermare(self, nomina, capo, rdz):
        oggi = datetime.date.today()
        MandatoPassato.objects.create(
            capo=capo, tipo="MCZ", dal=durata.sposta(oggi, -36), al=oggi - durata.UN_GIORNO
        )
        fine = durata.sposta(oggi, 48)
        avvisi = nomine.verifica_nomina(rdz, capo, "M", oggi, fine).avvisi
        assert any("il massimo è 6 anni" in a for a in avvisi)
        assert nomina(rdz, capo, data_fine=fine).data_fine == fine

    def test_mandato_piu_lungo_di_quattro_anni(self, capo, rdz):
        assert durata.avvisi(rdz, capo, D(2026, 1, 1), D(2030, 1, 2)) == [
            "Il mandato dura più di 4 anni."
        ]
        assert not durata.avvisi(rdz, capo, D(2026, 1, 1), D(2030, 1, 1))


class TestFraUnAnnoELAltro:
    """Un mandato dura più anni: vale in tutti gli organigrammi."""

    FINE = durata.sposta(datetime.date.today(), 48)

    def test_nominando_dopo_la_copia_il_mandato_c_e_anche_l_anno_dopo(
        self, nomina, segreteria, rdz, capo
    ):
        crea_incarico()
        organigramma.duplica_anno(richiesta(segreteria), ANNO + 1)
        prima = nomina(rdz, capo, data_fine=self.FINE)
        dopo = NominaZona.objects.get(riportata_da=prima)
        assert dopo.incarico.anno_scout == ANNO + 1 and dopo.data_fine == self.FINE
        nomine.cessa(richiesta(segreteria), prima)
        assert not NominaZona.objects.aperte().exists()

    def test_il_posto_e_occupato_anche_l_anno_dopo(self, nomina, rdz, capo):
        nomina(rdz, capo, data_fine=self.FINE)
        dopo = crea_comitato("RdZ", ruolo_tipo=RuoloInZona.RDZ, anno_scout=ANNO + 1)
        inizio = AnnoAssociativo(anno=ANNO + 1).data_inizio
        assert nomine.inizio_predefinito(dopo, "M") == self.FINE + durata.UN_GIORNO
        with pytest.raises(ValidationError, match="Il posto è occupato"):
            nomina(dopo, crea_capo("2", "Ivo"), data_inizio=inizio, data_fine=self.FINE)

    def test_prima_si_copia_l_organigramma(self, nomina, segreteria, rdz, capo):
        nomina(rdz, capo, data_fine=self.FINE)
        organigramma.assicura_incarichi_fissi(ANNO + 1)
        vuoto = IncaricoZona.objects.get(anno_scout=ANNO + 1, fisso="MEMBRI")
        inizio = AnnoAssociativo(anno=ANNO + 1).data_inizio
        with pytest.raises(ValidationError, match="prima copia"):
            nomina(vuoto, crea_capo("2", "Ivo"), "VARI", data_inizio=inizio, data_fine=self.FINE)
        nuovo = IncaricoZona(
            anno_scout=ANNO + 1, nome="Stampa", area=AreaIncarico.DELEGHE, livello_foca_minimo=3
        )
        with pytest.raises(ValidationError, match="prima copia"):
            organigramma.salva_incarico(richiesta(segreteria), nuovo)


class TestPagina:
    @pytest.mark.parametrize("fine", ["9999-12-31", "2070-01-01"])
    def test_date_impossibili(self, client, capo, rdz, segreteria, fine):
        client.force_login(segreteria)
        dati = {"codice_socio": "1", "data_inizio": "9998-01-01", "data_fine": fine}
        url = f"/organi-di-zona/organigramma/{rdz.pk}/nomina/M/"
        assert client.post(url, dati).status_code == 200
        dati["data_inizio"] = datetime.date.today().isoformat()
        atteso = "più di 20 anni" if fine == "2070-01-01" else "l&#x27;anno della data"
        assert atteso in client.post(url, dati).content.decode()

    def test_propone_la_fine(self, client, capo, rdz, segreteria):
        client.force_login(segreteria)
        url = f"/organi-di-zona/organigramma/{rdz.pk}/durata/"
        assert client.get(url, {"dal": "2026-12-18", "capo": "1"}).json()["fine"] == "2030-12-18"
        for dati in ({"dal": "boh"}, {}):
            assert client.get(url, dati).json()["fine"] is None

    def test_le_due_date_di_una_delega(self, client, capo, eletti, segreteria):
        delega = crea_incarico("Fo.Ca.", area=AreaIncarico.DELEGHE, ruolo_tipo="", ruolo_branca="")
        inizio = D(ANNO - 1, 12, 1)
        _periodo(eletti, capo, inizio, D(ANNO + 1, 5, 1), "VARI")
        client.force_login(segreteria)
        dati = {"dal": inizio.isoformat(), "capo": "1"}
        risposta = client.get(f"/organi-di-zona/organigramma/{delega.pk}/durata/", dati).json()
        assert risposta["scelte"] == [
            {
                "etichetta": f"Con il mandato in Comitato: 01/05/{ANNO + 1}",
                "fine": f"{ANNO + 1}-05-01",
            },
            {
                "etichetta": f"Con la durata della delega: 01/12/{ANNO + 3}",
                "fine": f"{ANNO + 3}-12-01",
            },
        ]

    def test_solo_i_gestori(self, client, rdz):
        client.force_login(persona("mcz@campania.agesci.it", Ruolo.Tipo.MCZ))
        assert client.get(f"/organi-di-zona/organigramma/{rdz.pk}/durata/").status_code == 403
