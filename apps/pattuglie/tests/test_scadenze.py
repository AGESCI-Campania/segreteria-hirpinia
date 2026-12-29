"""Prolungare una nomina e scegliere quali deleghe finiscono con il mandato."""

import datetime

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Ruolo
from apps.organizzazione.models import AnnoAssociativo, Gruppo
from apps.pattuglie import durata, nomine, organigramma, persone
from apps.pattuglie.models import (
    AreaIncarico,
    IncaricoZona,
    MandatoPassato,
    NominaZona,
    Tutoraggio,
)

from .conftest import ANNO, IERI, crea_capo, crea_comitato, crea_incarico, persona, richiesta

pytestmark = pytest.mark.django_db
OGGI = timezone.localdate()
FRA_UN_MESE = OGGI + datetime.timedelta(days=30)
ANNO_DOPO = AnnoAssociativo(anno=ANNO + 1).data_inizio
LONTANO = durata.sposta(ANNO_DOPO, 24)


def crea_delega(nome="Fo.Ca.", **kwargs) -> IncaricoZona:
    dati = {"area": AreaIncarico.DELEGHE, "ruolo_tipo": "", "ruolo_branca": "", "diarchia": False}
    return crea_incarico(nome, **{**dati, **kwargs})


@pytest.fixture
def eletti():
    return crea_comitato("Eletti", diarchia=False, piu_persone=True)


@pytest.fixture
def cambia(segreteria):
    def _cambia(n, fine, *, utente=None, impersonata=False):
        chi = richiesta(utente or segreteria, impersonata=impersonata)
        nomine.cambia_scadenza(chi, n, fine)
        n.refresh_from_db()

    return _cambia


class TestProlungare:
    def test_cambia_anche_il_ruolo(self, nomina, cambia):
        utente = persona("luca@example.org", codice_socio="1")
        fatta = nomina(crea_comitato(), crea_capo("1", "Luca"), data_fine=FRA_UN_MESE)
        assert utente.ruoli.get().data_fine == FRA_UN_MESE
        cambia(fatta, LONTANO)
        assert fatta.data_fine == LONTANO and fatta.cessata_il is None
        ruolo = utente.ruoli.get()  # lo stesso, non uno in più
        assert (ruolo.data_fine, ruolo.attivo) == (LONTANO, True)

    def test_nomina_futura(self, nomina, cambia):
        utente = persona("luca@example.org", codice_socio="1")
        dal = OGGI + durata.UN_GIORNO
        fatta = nomina(
            crea_comitato(), crea_capo("1", "Luca"), data_inizio=dal, data_fine=FRA_UN_MESE
        )
        cambia(fatta, LONTANO)
        ruolo = utente.ruoli.get()
        assert (ruolo.data_inizio, ruolo.data_fine) == (dal, LONTANO)

    def test_solo_piu_lontano(self, nomina, cambia):
        fatta = nomina(crea_comitato(), crea_capo("1", "Luca"), data_fine=FRA_UN_MESE)
        for fine in (FRA_UN_MESE, OGGI):
            with pytest.raises(ValidationError, match="più lontana"):
                cambia(fatta, fine)
        with pytest.raises(ValidationError, match="più di 20 anni"):
            cambia(fatta, durata.sposta(OGGI, 12 * 20 + 1))

    def test_non_riapre_una_nomina_finita(self, segreteria, nomina, cambia):
        """Né una cessata, nemmeno se chi chiede ha ancora la versione di prima."""
        incarico = crea_comitato()
        cessata = nomina(incarico, crea_capo("1", "Luca"))
        nomine.cessa(richiesta(segreteria), NominaZona.objects.get(pk=cessata.pk))
        with pytest.raises(ValidationError, match="già finito"):
            cambia(cessata, LONTANO)
        scaduta = nomina(incarico, crea_capo("2", "Ada", "F"), "F")
        NominaZona.objects.filter(pk=scaduta.pk).update(data_inizio=IERI, data_fine=IERI)
        with pytest.raises(ValidationError, match="già finito"):
            cambia(scaduta, LONTANO)

    def test_permessi_e_impersonificazione(self, nomina, cambia, segreteria):
        fatta = nomina(crea_comitato(), crea_capo("1", "Luca"), data_fine=FRA_UN_MESE)
        with pytest.raises(PermissionDenied):
            cambia(fatta, LONTANO, impersonata=True)
        with pytest.raises(PermissionDenied):
            cambia(fatta, LONTANO, utente=persona("m@campania.agesci.it", Ruolo.Tipo.MCZ))
        fatta.refresh_from_db()
        assert fatta.data_fine == FRA_UN_MESE

    def test_chi_non_e_piu_censito(self, nomina, cambia):
        capo = crea_capo("1", "Luca")
        fatta = nomina(crea_comitato(), capo, data_fine=FRA_UN_MESE)
        capo.attivo = False
        capo.save()
        fatta.refresh_from_db()
        with pytest.raises(ValidationError, match="censiti"):
            cambia(fatta, LONTANO)

    def test_il_livello_non_si_chiede_di_nuovo(self, nomina, cambia):
        capo = crea_capo("1", "Luca")
        fatta = nomina(crea_comitato(), capo, data_fine=FRA_UN_MESE)
        capo.censimenti.update(livello_foca=2)
        cambia(fatta, LONTANO)
        assert fatta.data_fine == LONTANO


class TestPosto:
    def test_occupato_da_chi_viene_dopo(self, nomina, cambia):
        incarico = crea_comitato()
        fatta = nomina(incarico, crea_capo("1", "Luca"), data_fine=FRA_UN_MESE)
        nomina(
            incarico,
            crea_capo("2", "Ivo"),
            data_inizio=FRA_UN_MESE + datetime.timedelta(days=10),
            data_fine=LONTANO,
        )
        with pytest.raises(ValidationError, match="occupato da Ivo"):
            cambia(fatta, FRA_UN_MESE + datetime.timedelta(days=10))
        cambia(fatta, FRA_UN_MESE + datetime.timedelta(days=9))

    def test_occupato_in_un_altro_organigramma(self, nomina, cambia):
        fatta = nomina(crea_comitato(), crea_capo("1", "Luca"), data_fine=FRA_UN_MESE)
        dopo = crea_comitato(anno_scout=ANNO + 1)
        nomina(dopo, crea_capo("2", "Ivo"), data_inizio=ANNO_DOPO, data_fine=LONTANO)
        with pytest.raises(ValidationError, match="occupato da Ivo"):
            cambia(fatta, ANNO_DOPO)

    def test_la_stessa_persona_due_volte(self, nomina, cambia, eletti):
        capo = crea_capo("1", "Luca")
        fatta = nomina(eletti, capo, "VARI", data_fine=FRA_UN_MESE)
        dopo = FRA_UN_MESE + durata.UN_GIORNO
        nomina(eletti, capo, "VARI", data_inizio=dopo, data_fine=LONTANO)
        with pytest.raises(ValidationError, match="ha già questo incarico"):
            cambia(fatta, LONTANO)

    def test_piu_persone_non_si_ostacolano(self, nomina, cambia, eletti):
        fatta = nomina(eletti, crea_capo("1", "Luca"), "VARI", data_fine=FRA_UN_MESE)
        nomina(eletti, crea_capo("2", "Ivo"), "VARI", data_fine=LONTANO)
        cambia(fatta, LONTANO)


class TestAnniDiversi:
    @pytest.fixture
    def preparato(self, segreteria):
        """L'incarico, con l'anno dopo già copiato e non vuoto."""
        incarico = crea_comitato()
        crea_incarico()
        organigramma.duplica_anno(richiesta(segreteria), ANNO + 1)
        return incarico

    def test_arriva_in_un_anno_gia_preparato(self, nomina, cambia, preparato, segreteria):
        fatta = nomina(preparato, crea_capo("1", "Luca"), data_fine=FRA_UN_MESE)
        assert NominaZona.objects.count() == 1
        cambia(fatta, LONTANO)
        riportata = NominaZona.objects.get(riportata_da=fatta)
        assert riportata.incarico.anno_scout == ANNO + 1
        assert riportata.data_fine == LONTANO and riportata.nominato_da == segreteria

    def test_l_anno_dopo_ancora_vuoto_lo_porta_la_copia(self, nomina, cambia, segreteria):
        fatta = nomina(crea_comitato(), crea_capo("1", "Luca"), data_fine=FRA_UN_MESE)
        cambia(fatta, LONTANO)
        assert NominaZona.objects.count() == 1
        organigramma.duplica_anno(richiesta(segreteria), ANNO + 1)
        assert NominaZona.objects.get(riportata_da=fatta).data_fine == LONTANO

    @pytest.mark.parametrize("dal_riporto", [False, True])
    def test_tutta_la_catena(self, nomina, cambia, preparato, dal_riporto):
        prima = nomina(preparato, crea_capo("1", "Luca"), data_fine=LONTANO)
        dopo = NominaZona.objects.get(riportata_da=prima)
        oltre = durata.sposta(LONTANO, 6)
        cambia(dopo if dal_riporto else prima, oltre)
        assert set(NominaZona.objects.values_list("data_fine", flat=True)) == {oltre}

    def test_riapre_il_riporto_tolto_anticipando(self, nomina, cambia, preparato, segreteria):
        """Anticipata e poi prolungata: non nasce un secondo riporto."""
        fatta = nomina(preparato, crea_capo("1", "Luca"), data_fine=LONTANO)
        riporto = NominaZona.objects.get(riportata_da=fatta)
        nomine.cessa(richiesta(segreteria), fatta, FRA_UN_MESE)
        riporto.refresh_from_db()
        assert riporto.cessata_il is not None
        cambia(fatta, ANNO_DOPO - durata.UN_GIORNO)  # non ci arriva ancora
        riporto.refresh_from_db()
        assert riporto.cessata_il is not None
        cambia(fatta, LONTANO)
        riporto.refresh_from_db()
        assert riporto.cessata_il is None and riporto.data_fine == LONTANO
        assert NominaZona.objects.count() == 2

    def test_se_l_incarico_ha_cambiato_nome(self, nomina, cambia, preparato):
        """Il posto si guarda anche nell'anno in cui si chiama in un altro modo."""
        fatta = nomina(preparato, crea_capo("1", "Luca"), data_fine=durata.sposta(ANNO_DOPO, 3))
        dopo = NominaZona.objects.get(riportata_da=fatta).incarico
        IncaricoZona.objects.filter(pk=dopo.pk).update(nome="Altro nome")
        dopo.refresh_from_db()
        fine = durata.sposta(ANNO_DOPO, 6)
        nomina(dopo, crea_capo("2", "Ivo"), data_inizio=fine, data_fine=fine)
        with pytest.raises(ValidationError, match="occupato da Ivo"):
            cambia(fatta, fine)


class TestAvvisi:
    def test_la_nomina_non_si_conta_due_volte(self, nomina, eletti, segreteria):
        """Due anni già fatti, più quattro di questa nomina: sono sei, non di più."""
        capo = crea_capo("1", "Luca")
        organigramma.duplica_anno(richiesta(segreteria), ANNO + 1)
        MandatoPassato.objects.create(capo=capo, tipo="RDZ", dal=durata.sposta(OGGI, -24), al=IERI)
        fatta = nomina(eletti, capo, "VARI", data_fine=LONTANO)
        assert NominaZona.objects.filter(riportata_da=fatta).exists()
        assert nomine.verifica_scadenza(fatta, durata.sposta(OGGI, 48)) == ([], [])
        _, avvisi = nomine.verifica_scadenza(fatta, durata.sposta(OGGI, 48) + durata.UN_GIORNO)
        assert avvisi[0] == "Il mandato dura più di 4 anni."
        assert "arriva a 6 anni in continuità" in avvisi[1]

    def test_delega_oltre_il_mandato(self, nomina, eletti, cambia):
        capo, mandato = crea_capo("1", "Luca"), durata.sposta(OGGI, 24)
        nomina(eletti, capo, "VARI", data_fine=mandato)
        fatta = nomina(crea_delega(), capo, "UNICO", data_fine=FRA_UN_MESE)
        assert nomine.verifica_scadenza(fatta, mandato) == ([], [])
        blocchi, avvisi = nomine.verifica_scadenza(fatta, durata.sposta(OGGI, 48))
        assert not blocchi and f"{mandato:%d/%m/%Y}" in avvisi[0]
        cambia(fatta, durata.sposta(OGGI, 48))


class TestDelegheDaTenere:
    @pytest.fixture
    def luca(self, nomina, eletti):
        capo = crea_capo("1", "Luca")
        nomina(eletti, capo, "VARI", data_fine=durata.sposta(OGGI, 24))
        return capo

    @pytest.fixture
    def mandato(self, luca):
        return NominaZona.objects.get(capo=luca)

    @pytest.mark.parametrize("ultimo", [None, FRA_UN_MESE])
    def test_resta_fino_alla_sua_data(self, segreteria, nomina, luca, mandato, ultimo):
        fine = durata.sposta(OGGI, 48)
        tenuta = nomina(crea_delega("Stampa"), luca, "UNICO", data_fine=fine)
        chiusa = nomina(crea_delega("Fo.Ca."), luca, "UNICO", data_fine=fine)
        gruppo = Gruppo.objects.get(codice="E0133")
        persone.assegna_tutor(richiesta(segreteria), luca, gruppo, OGGI)
        nomine.cessa(richiesta(segreteria), mandato, ultimo, deleghe_da_tenere=[tenuta])
        tenuta.refresh_from_db()
        chiusa.refresh_from_db()
        assert (tenuta.data_fine, tenuta.cessata_il) == (fine, None)
        assert Tutoraggio.objects.get().al == (ultimo or IERI)
        if ultimo:
            assert (chiusa.data_fine, chiusa.cessata_il) == (ultimo, None)
        else:
            assert chiusa.cessata_il == OGGI

    def test_riportata_in_piu_anni(self, segreteria, nomina, luca, mandato):
        """Una spunta sola, che vale per la delega in ogni organigramma."""
        fatta = nomina(crea_delega(), luca, "UNICO", data_fine=LONTANO)
        organigramma.duplica_anno(richiesta(segreteria), ANNO + 1)
        riporto = NominaZona.objects.get(riportata_da=fatta)
        assert len(nomine.si_chiudono_con(mandato).deleghe) == 1
        nomine.cessa(richiesta(segreteria), mandato, deleghe_da_tenere=[riporto])
        assert NominaZona.objects.aperte().count() == 2
        assert not NominaZona.objects.aperte().filter(incarico__area="COMITATO").exists()

    def test_non_tiene_altro(self, segreteria, nomina, luca, mandato):
        """Indicare il mandato stesso, o la delega di un altro, non cambia nulla."""
        altra = nomina(crea_delega("Stampa"), crea_capo("2", "Ivo"), "UNICO")
        fatta = nomina(crea_delega(), luca, "UNICO")
        nomine.cessa(richiesta(segreteria), mandato, deleghe_da_tenere=[mandato, altra])
        assert list(NominaZona.objects.aperte()) == [altra]
        fatta.refresh_from_db()
        assert fatta.cessata_il == OGGI

    def test_dalla_pagina(self, client, segreteria, nomina, luca, mandato):
        a = nomina(crea_delega("Stampa"), luca, "UNICO")
        b = nomina(crea_delega("Fo.Ca."), luca, "UNICO")
        client.force_login(segreteria)
        pagina = client.get(reverse("pattuglie:incarico", args=[mandato.incarico_id])).text
        for n in (a, b):
            assert f'name="deleghe" value="{n.pk}"' in pagina
        assert pagina.count('class="check" checked') == 2
        client.post(
            reverse("pattuglie:nomina_cessa", args=[mandato.pk]),
            {"ultimo_giorno": OGGI, "deleghe": [a.pk, b.pk], "chiudi_deleghe": [b.pk]},
        )
        assert list(NominaZona.objects.aperte()) == [a]

    @pytest.mark.parametrize("dati", [{}, {"deleghe": ["x"]}])
    def test_senza_indicazioni_o_con_valori_sbagliati(
        self, client, segreteria, nomina, luca, mandato, dati
    ):
        nomina(crea_delega(), luca, "UNICO")
        client.force_login(segreteria)
        url = reverse("pattuglie:nomina_cessa", args=[mandato.pk])
        assert client.post(url, {"ultimo_giorno": OGGI, **dati}).status_code == 302
        assert NominaZona.objects.aperte().count() == (2 if dati else 0)


class TestPagina:
    def test_prima_gli_avvisi_poi_la_conferma(self, client, segreteria, nomina, eletti):
        capo = crea_capo("1", "Luca")
        nomina(eletti, capo, "VARI", data_fine=durata.sposta(OGGI, 12))
        fatta = nomina(crea_delega(), capo, "UNICO", data_fine=FRA_UN_MESE)
        client.force_login(segreteria)
        url = reverse("pattuglie:nomina_scadenza", args=[fatta.pk])
        assert url in client.get(reverse("pattuglie:incarico", args=[fatta.incarico_id])).text
        assert client.get(url).status_code == 200
        dati = {"nuova_fine": durata.sposta(OGGI, 48).isoformat()}
        pagina = client.post(url, dati).text
        assert "continua anche dopo" in pagina and 'name="conferma"' in pagina
        assert 'name="conferma"' not in client.post(url, {**dati, "cambia": "1"}).text
        fatta.refresh_from_db()
        assert fatta.data_fine == FRA_UN_MESE
        assert client.post(url, {**dati, "conferma": "1"}).status_code == 302
        fatta.refresh_from_db()
        assert fatta.data_fine == durata.sposta(OGGI, 48)

    def test_un_blocco_non_si_conferma(self, client, segreteria, nomina):
        fatta = nomina(crea_delega(), crea_capo("1", "Luca"), "UNICO", data_fine=FRA_UN_MESE)
        client.force_login(segreteria)
        url = reverse("pattuglie:nomina_scadenza", args=[fatta.pk])
        dati = {"nuova_fine": OGGI.isoformat(), "conferma": "1"}
        pagina = client.post(url, dati).text
        assert "più lontana" in pagina and 'name="conferma"' not in pagina
        assert client.post(url, {"nuova_fine": "boh"}).status_code == 200

    def test_solo_i_gestori(self, client, nomina):
        fatta = nomina(crea_delega(), crea_capo("1", "Luca"), "UNICO", data_fine=FRA_UN_MESE)
        client.force_login(persona("mcz@campania.agesci.it", Ruolo.Tipo.MCZ))
        url = reverse("pattuglie:nomina_scadenza", args=[fatta.pk])
        assert client.get(url).status_code == 403
        assert client.post(url, {"nuova_fine": LONTANO, "conferma": "1"}).status_code == 403
