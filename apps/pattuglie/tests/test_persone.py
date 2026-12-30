"""Scheda della persona, tutoraggi, mandati passati, revisione e passaggi."""

import datetime
import importlib

import pytest
from auditlog.models import LogEntry
from django.apps import apps
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.accounts.models import Ruolo
from apps.organizzazione.models import AnnoAssociativo, Gruppo, StatoGruppoAnno
from apps.pattuglie import durata, nomine, organigramma, persone
from apps.pattuglie.models import AreaIncarico, MandatoPassato, NominaZona, Tutoraggio

from .conftest import ANNO, IERI, crea_capo, crea_comitato, crea_incarico, persona, richiesta

pytestmark = pytest.mark.django_db
OGGI = timezone.localdate()
FRA_UN_MESE = OGGI + datetime.timedelta(days=30)
FINE_ANNO = AnnoAssociativo(anno=ANNO).data_fine
IERI_NELL_ANNO = max(IERI, AnnoAssociativo(anno=ANNO).data_inizio)
REVISIONE = "/organi-di-zona/organigramma/revisione/"


@pytest.fixture
def eletti():
    return crea_comitato("Eletti", diarchia=False, piu_persone=True)


@pytest.fixture
def delega():
    return crea_incarico(
        "Fo.Ca.", area=AreaIncarico.DELEGHE, ruolo_tipo="", ruolo_branca="", diarchia=False
    )


@pytest.fixture
def luca(nomina, eletti):
    capo = crea_capo("1", "Luca")
    nomina(eletti, capo, "VARI", data_fine=durata.sposta(OGGI, 24))
    return capo


@pytest.fixture
def anna(nomina, eletti):
    capo = crea_capo("2", "Anna", "F")
    nomina(eletti, capo, "VARI", data_fine=durata.sposta(OGGI, 36))
    return capo


@pytest.fixture
def gruppo(db):
    g, _ = Gruppo.objects.get_or_create(codice="E0133", defaults={"nome": "AVELLINO 1"})
    StatoGruppoAnno.objects.get_or_create(gruppo=g, anno_scout=ANNO, defaults={"attivo": True})
    return g


def _gruppo(codice, nome):
    g = Gruppo.objects.create(codice=codice, nome=nome)
    StatoGruppoAnno.objects.create(gruppo=g, anno_scout=ANNO, attivo=True)
    return g


def _riga(gruppo, anno):
    return next(r for r in persone.tabella_tutor(anno) if r.gruppo == gruppo)


def _da_ieri(capo, gruppo):
    """Un tutoraggio cominciato prima di oggi, quando la nomina dei test non c'era ancora."""
    return Tutoraggio.objects.create(capo=capo, gruppo=gruppo, dal=IERI_NELL_ANNO, al=FINE_ANNO)


def _scelta(gruppo, capo, dal=OGGI, visto=""):
    return persone.SceltaTutor(gruppo, capo, dal, visto)


def _tabella(*righe):
    """Il POST della tabella: (gruppo, codice socio, dal)."""
    dati = {"azione": "tutor_salva"}
    for gruppo, codice, dal in righe:
        dati[f"{gruppo.pk}-tutor"] = codice
        dati[f"{gruppo.pk}-dal"] = dal
        dati[f"{gruppo.pk}-visto"] = ""
    return dati


class TestTutor:
    def test_fine_anno_o_fine_mandato(self, segreteria, luca, nomina, eletti, gruppo):
        assert persone.assegna_tutor(richiesta(segreteria), luca, gruppo, OGGI).al == FINE_ANNO
        ivo = crea_capo("9", "Ivo")
        nomina(eletti, ivo, "VARI", data_fine=OGGI)
        assert persone.assegna_tutor(richiesta(segreteria), ivo, gruppo, OGGI).al == OGGI

    def test_solo_in_comitato_e_non_due_volte(self, segreteria, luca, gruppo):
        persone.assegna_tutor(richiesta(segreteria), luca, gruppo, OGGI)
        with pytest.raises(ValidationError, match="segue già"):
            persone.assegna_tutor(richiesta(segreteria), luca, gruppo, OGGI)
        with pytest.raises(ValidationError, match="non è in Comitato"):
            persone.assegna_tutor(richiesta(segreteria), crea_capo("9", "Ivo"), gruppo, OGGI)

    def test_sostituisce_chi_c_e(self, segreteria, luca, anna, gruppo):
        domani = OGGI + durata.UN_GIORNO
        vecchio = _da_ieri(luca, gruppo)
        persone.assegna_tutor(richiesta(segreteria), anna, gruppo, domani)
        vecchio.refresh_from_db()
        assert vecchio.al == OGGI
        assert Tutoraggio.objects.alla(domani).get().capo == anna

    def test_annulla_chi_era_programmato(self, segreteria, luca, anna, gruppo):
        domani = OGGI + durata.UN_GIORNO
        futuro = persone.assegna_tutor(richiesta(segreteria), luca, gruppo, domani)
        persone.assegna_tutor(richiesta(segreteria), anna, gruppo, OGGI)
        futuro.refresh_from_db()
        assert futuro.al < futuro.dal
        assert Tutoraggio.objects.count() == 2

    @pytest.mark.parametrize("dal", [OGGI, FRA_UN_MESE])
    def test_chiudere_non_cancella(self, segreteria, luca, gruppo, dal):
        t = persone.assegna_tutor(richiesta(segreteria), luca, gruppo, dal)
        persone.chiudi_tutor(richiesta(segreteria), t)
        assert Tutoraggio.objects.count() == 1
        assert not persone.scheda(luca).tutoraggi
        assert _riga(gruppo, ANNO).tutoraggio is None
        with pytest.raises(ValidationError, match="già finito"):
            persone.chiudi_tutor(richiesta(segreteria), t)

    def test_permessi(self, segreteria, luca, gruppo):
        with pytest.raises(PermissionDenied):
            persone.assegna_tutor(richiesta(segreteria, impersonata=True), luca, gruppo, OGGI)
        mcz = persona("mcz@campania.agesci.it", Ruolo.Tipo.MCZ)
        with pytest.raises(PermissionDenied):
            persone.assegna_tutor(richiesta(mcz), luca, gruppo, OGGI)

    def test_si_legge_nell_organigramma(self, client, segreteria, luca, gruppo):
        persone.assegna_tutor(richiesta(segreteria), luca, gruppo, OGGI)
        client.force_login(segreteria)
        assert (
            f"Tutor di {gruppo.nome}"
            in client.get("/organi-di-zona/organigramma/").content.decode()
        )


class TestTabella:
    def _salva(self, segreteria, *scelte, anno=ANNO):
        return persone.salva_tutor(richiesta(segreteria), anno, scelte)

    def test_tocca_solo_le_righe_cambiate(self, segreteria, luca, gruppo):
        altro = _gruppo("E0200", "BAIANO 1")
        assert self._salva(segreteria, _scelta(gruppo, luca), _scelta(altro, None)) == 1
        riga = _riga(gruppo, ANNO)
        assert (riga.capo, riga.dal, riga.al) == (luca, OGGI, FINE_ANNO)
        assert self._salva(segreteria, _scelta(gruppo, luca, visto=riga.visto)) == 0
        assert Tutoraggio.objects.count() == 1

    def test_corregge_la_data_di_partenza(self, segreteria, luca, gruppo):
        self._salva(segreteria, _scelta(gruppo, luca))
        nuova = OGGI + durata.UN_GIORNO if OGGI < FINE_ANNO else OGGI - durata.UN_GIORNO
        visto = _riga(gruppo, ANNO).visto
        assert self._salva(segreteria, _scelta(gruppo, luca, nuova, visto)) == 1
        assert Tutoraggio.objects.get().dal == nuova

    def test_nessun_tutor(self, segreteria, luca, anna, gruppo):
        _da_ieri(luca, gruppo)
        persone.assegna_tutor(richiesta(segreteria), anna, gruppo, OGGI + durata.UN_GIORNO)
        riga = _riga(gruppo, ANNO)
        assert riga.capo == anna and riga.precedente.capo == luca
        self._salva(segreteria, _scelta(gruppo, None, visto=riga.visto))
        assert not persone.scheda(luca).tutoraggi
        assert not persone.scheda(anna).tutoraggi
        assert Tutoraggio.objects.count() == 2

    def test_tutto_o_niente(self, segreteria, luca, gruppo):
        altro = _gruppo("E0200", "BAIANO 1")
        ivo = crea_capo("9", "Ivo")
        with pytest.raises(persone.ErroriTutor) as errore:
            self._salva(segreteria, _scelta(gruppo, luca), _scelta(altro, ivo))
        assert list(errore.value.per_gruppo) == [altro.pk]
        assert not Tutoraggio.objects.exists()

    def test_data_fuori_dall_anno(self, segreteria, luca, gruppo):
        with pytest.raises(persone.ErroriTutor) as errore:
            self._salva(segreteria, _scelta(gruppo, luca, FINE_ANNO + durata.UN_GIORNO))
        assert "data di partenza" in str(errore.value.per_gruppo[gruppo.pk])

    def test_riga_cambiata_da_altri(self, segreteria, luca, anna, gruppo):
        persone.assegna_tutor(richiesta(segreteria), anna, gruppo, OGGI)
        with pytest.raises(persone.ErroriTutor) as errore:
            self._salva(segreteria, _scelta(gruppo, luca))
        assert "Nel frattempo" in str(errore.value.per_gruppo[gruppo.pk])
        assert Tutoraggio.objects.get().capo == anna

    def test_riga_non_toccata_cambiata_da_altri(self, segreteria, luca, anna, gruppo):
        _da_ieri(luca, gruppo)
        visto = _riga(gruppo, ANNO).visto
        persone.assegna_tutor(richiesta(segreteria), anna, gruppo, OGGI + durata.UN_GIORNO)
        assert self._salva(segreteria, _scelta(gruppo, luca, IERI_NELL_ANNO, visto)) == 0
        assert _riga(gruppo, ANNO).capo == anna

    def test_proposta_dall_anno_prima(self, segreteria, luca, gruppo):
        persone.assegna_tutor(richiesta(segreteria), luca, gruppo, OGGI)
        riga = _riga(gruppo, ANNO + 1)
        assert riga.tutoraggio is None and riga.proposta == luca
        assert riga.dal == AnnoAssociativo(anno=ANNO + 1).data_inizio
        assert Tutoraggio.objects.count() == 1
        self._salva(segreteria, _scelta(gruppo, luca, riga.dal), anno=ANNO + 1)
        assert _riga(gruppo, ANNO + 1).tutoraggio.dal == riga.dal
        assert _riga(gruppo, ANNO).capo == luca

    def test_niente_proposta_a_chi_esce_dal_comitato(self, segreteria, nomina, eletti, gruppo):
        ivo = crea_capo("9", "Ivo")
        nomina(eletti, ivo, "VARI", data_fine=FINE_ANNO)
        persone.assegna_tutor(richiesta(segreteria), ivo, gruppo, OGGI)
        assert _riga(gruppo, ANNO + 1).proposta is None

    def test_permessi(self, segreteria):
        with pytest.raises(PermissionDenied):
            persone.salva_tutor(richiesta(segreteria, impersonata=True), ANNO, [])
        mcz = persona("mcz@campania.agesci.it", Ruolo.Tipo.MCZ)
        with pytest.raises(PermissionDenied):
            persone.salva_tutor(richiesta(mcz), ANNO, [])

    def test_pagina_con_errore_non_perde_quanto_scritto(
        self, client, segreteria, luca, anna, gruppo
    ):
        altro = _gruppo("E0200", "BAIANO 1")
        client.force_login(segreteria)
        fuori = (FINE_ANNO + durata.UN_GIORNO).isoformat()
        risposta = client.post(
            REVISIONE, _tabella((gruppo, "1", OGGI.isoformat()), (altro, "2", fuori))
        )
        assert risposta.status_code == 200 and not Tutoraggio.objects.exists()
        righe = {r.gruppo.pk: r for r in risposta.context["righe"]}
        assert righe[gruppo.pk].form["tutor"].value() == "1"
        assert righe[altro.pk].form["dal"].value() == fuori
        assert "data di partenza" in righe[altro.pk].errore
        assert f'value="{fuori}"' in risposta.content.decode()

    def test_dopo_un_errore_non_sovrascrive_le_righe_altrui(
        self, client, segreteria, luca, anna, gruppo
    ):
        altro = _gruppo("E0200", "BAIANO 1")
        client.force_login(segreteria)
        # Qualcuno assegna il primo gruppo mentre la pagina è aperta.
        persone.assegna_tutor(richiesta(segreteria), anna, gruppo, OGGI)
        fuori = (FINE_ANNO + durata.UN_GIORNO).isoformat()
        dati = _tabella((gruppo, "", OGGI.isoformat()), (altro, "1", fuori))
        risposta = client.post(REVISIONE, dati)
        righe = {r.gruppo.pk: r for r in risposta.context["righe"]}
        assert righe[gruppo.pk].form["tutor"].value() == anna.pk

    def test_anno_prossimo(self, client, segreteria, luca, gruppo):
        client.force_login(segreteria)
        url = f"{REVISIONE}?anno={ANNO + 1}"
        dal = AnnoAssociativo(anno=ANNO + 1).data_inizio.isoformat()
        assert client.post(url, _tabella((gruppo, "1", dal))).url == url
        assert client.get(url).context["righe"][0].capo == luca

    def test_query_costanti(self, client, segreteria, luca, gruppo, django_assert_num_queries):
        client.force_login(segreteria)
        persone.assegna_tutor(richiesta(segreteria), luca, gruppo, OGGI)
        client.get(REVISIONE)
        with CaptureQueriesContext(connection) as prima:
            client.get(REVISIONE)
        for n in range(5):
            nuovo = _gruppo(f"E020{n}", f"GRUPPO {n}")
            persone.assegna_tutor(richiesta(segreteria), luca, nuovo, OGGI)
        with django_assert_num_queries(len(prima)):
            client.get(REVISIONE)


class TestMigrazione:
    def test_un_tutor_per_gruppo(self, luca, anna, gruppo):
        def crea(capo, dal, al):
            return Tutoraggio.objects.create(capo=capo, gruppo=gruppo, dal=dal, al=al)

        g = datetime.date
        lungo = crea(luca, g(2025, 11, 1), g(2028, 1, 1))
        pari = crea(luca, g(2026, 2, 1), g(2026, 9, 30))
        vince = crea(anna, g(2026, 2, 1), g(2027, 1, 1))
        annullato = crea(anna, g(2026, 3, 1), g(2026, 2, 1))
        modulo = importlib.import_module("apps.pattuglie.migrations.0020_un_tutor_per_gruppo")
        modulo.un_tutor_per_gruppo(apps, None)
        for t in (lungo, pari, vince, annullato):
            t.refresh_from_db()
        assert lungo.al == g(2026, 1, 31)
        assert pari.al == g(2026, 1, 31)
        assert vince.al == g(2026, 9, 30)
        assert annullato.al == g(2026, 2, 1)


class TestFineDelMandato:
    def _mandato(self, capo):
        return NominaZona.objects.get(capo=capo, incarico__area=AreaIncarico.COMITATO)

    def test_si_chiude_tutto_insieme(self, segreteria, nomina, luca, delega, gruppo):
        fatta = nomina(delega, luca, "UNICO", data_fine=durata.sposta(OGGI, 24))
        t = persone.assegna_tutor(richiesta(segreteria), luca, gruppo, OGGI)
        mandato = self._mandato(luca)
        assert nomine.si_chiudono_con(mandato) == nomine.SiChiudono([fatta], [t])
        nomine.cessa(richiesta(segreteria), mandato)
        assert not NominaZona.objects.aperte().filter(capo=luca).exists()
        assert Tutoraggio.objects.get().al == IERI

    def test_ultimo_giorno_futuro_accorcia(self, segreteria, nomina, luca, delega, gruppo):
        fatta = nomina(delega, luca, "UNICO", data_fine=durata.sposta(OGGI, 24))
        persone.assegna_tutor(richiesta(segreteria), luca, gruppo, OGGI)
        nomine.cessa(richiesta(segreteria), self._mandato(luca), FRA_UN_MESE)
        fatta.refresh_from_db()
        assert fatta.data_fine == FRA_UN_MESE and fatta.cessata_il is None
        assert Tutoraggio.objects.get().al == min(FRA_UN_MESE, FINE_ANNO)

    def test_un_altro_mandato_li_tiene_aperti(self, segreteria, nomina, luca, delega, gruppo):
        fine = durata.sposta(OGGI, 24)
        nomina(crea_comitato("RdZ", ruolo_tipo="RDZ"), luca, "M", data_fine=fine)
        nomina(delega, luca, "UNICO", data_fine=fine)
        mandato = NominaZona.objects.get(capo=luca, incarico__nome="Eletti")
        assert nomine.si_chiudono_con(mandato) == nomine.SiChiudono()
        nomine.cessa(richiesta(segreteria), mandato)
        assert NominaZona.objects.aperte().filter(capo=luca).count() == 2

    def test_annullare_un_mandato_futuro_non_tocca_il_presente(self, segreteria, nomina, delega):
        ivo = crea_capo("9", "Ivo")
        fatta = nomina(delega, ivo, "UNICO")
        futuro = nomina(
            crea_comitato("Eletti", diarchia=False, piu_persone=True),
            ivo,
            "VARI",
            data_inizio=OGGI + durata.UN_GIORNO,
            data_fine=durata.sposta(OGGI, 48),
        )
        nomine.cessa(richiesta(segreteria), futuro)
        fatta.refresh_from_db()
        assert fatta.cessata_il is None

    def _futuro(self, nomina, capo, dal, al):
        rdz = crea_comitato("RdZ", ruolo_tipo="RDZ")
        return nomina(rdz, capo, "M", data_inizio=dal, data_fine=al)

    def test_annullare_il_mandato_che_segue_accorcia(
        self, segreteria, nomina, luca, delega, gruppo
    ):
        presente, fine = FRA_UN_MESE, durata.sposta(OGGI, 48)
        nomine.cessa(richiesta(segreteria), self._mandato(luca), presente)
        futuro = self._futuro(nomina, luca, presente + durata.UN_GIORNO, fine)
        fatta = nomina(delega, luca, "UNICO", data_fine=fine)
        t = persone.assegna_tutor(richiesta(segreteria), luca, gruppo, OGGI)
        assert t.al == FINE_ANNO
        assert nomine.si_chiudono_con(futuro) == nomine.SiChiudono([fatta], [t])
        nomine.cessa(richiesta(segreteria), futuro)
        fatta.refresh_from_db()
        t.refresh_from_db()
        assert fatta.data_fine == presente and fatta.cessata_il is None
        assert t.al == min(presente, FINE_ANNO)

    def test_non_tocca_cio_che_segue_un_altro_mandato(
        self, segreteria, nomina, luca, delega, gruppo
    ):
        mandato = self._mandato(luca)
        nomine.cessa(richiesta(segreteria), mandato, FRA_UN_MESE)
        mandato.refresh_from_db()
        dal, al = FRA_UN_MESE + datetime.timedelta(days=20), durata.sposta(OGGI, 48)
        self._futuro(nomina, luca, dal, al)
        fatta = nomina(delega, luca, "UNICO", data_inizio=dal, data_fine=al)
        t = persone.assegna_tutor(richiesta(segreteria), luca, gruppo, dal)
        fino = t.al
        assert nomine.si_chiudono_con(mandato) == nomine.SiChiudono()
        nomine.cessa(richiesta(segreteria), mandato)
        fatta.refresh_from_db()
        t.refresh_from_db()
        assert fatta.cessata_il is None and fatta.data_fine == al
        assert t.al == fino

    def test_un_mandato_scaduto_non_chiude_le_deleghe_date_dopo(
        self, segreteria, nomina, luca, delega
    ):
        mandato = self._mandato(luca)
        NominaZona.objects.filter(pk=mandato.pk).update(data_inizio=IERI, data_fine=IERI)
        fatta = nomina(delega, luca, "UNICO")
        mandato.refresh_from_db()
        nomine.cessa(richiesta(segreteria), mandato, None)
        fatta.refresh_from_db()
        assert fatta.cessata_il is None

    def test_entrando_in_comitato_avvisa_delle_deleghe_piu_lunghe(self, nomina, eletti, delega):
        ivo = crea_capo("9", "Ivo")
        nomina(delega, ivo, "UNICO", data_fine=durata.sposta(OGGI, 48))
        avvisi = nomine.verifica_nomina(eletti, ivo, "VARI", OGGI, FRA_UN_MESE).avvisi
        assert any("«Fo.Ca.» finisce dopo" in a for a in avvisi)

    def test_chi_esce_dall_associazione(self, segreteria, luca, gruppo):
        persone.assegna_tutor(richiesta(segreteria), luca, gruppo, OGGI)
        nomine.chiudi_per_uscita(luca)
        assert Tutoraggio.objects.get().al == IERI


class TestMandatiPassati:
    def test_conta_ma_non_apre_accessi(self, segreteria):
        utente = persona("luca@example.it", codice_socio="1")
        capo = crea_capo("1", "Luca")
        m = persone.aggiungi_mandato(
            richiesta(segreteria), capo, "MCZ", durata.sposta(IERI, -12), IERI
        )
        assert not utente.ruoli.exists()
        assert str(durata.gia_fatto(capo, crea_comitato(), OGGI)) == "1 anno"
        persone.togli_mandato(richiesta(segreteria), m)
        assert LogEntry.objects.get_for_model(MandatoPassato).count() == 2

    def test_solo_gia_finiti_e_non_sovrapposti(self, segreteria):
        capo, chi = crea_capo("1", "Luca"), richiesta(segreteria)
        with pytest.raises(ValidationError, match="già finiti"):
            persone.aggiungi_mandato(chi, capo, "RDZ", IERI, OGGI)
        with pytest.raises(ValidationError, match="prima dell'inizio"):
            persone.aggiungi_mandato(chi, capo, "RDZ", OGGI, IERI)
        persone.aggiungi_mandato(chi, capo, "RDZ", IERI, IERI)
        with pytest.raises(ValidationError, match="in quelle date"):
            persone.aggiungi_mandato(chi, capo, "MCZ", IERI, IERI)


class TestPassaggio:
    @pytest.mark.parametrize("dal", [OGGI, FRA_UN_MESE])
    def test_da_una_persona_all_altra(self, segreteria, nomina, luca, anna, delega, dal):
        vecchia = nomina(delega, luca, "UNICO", data_fine=durata.sposta(OGGI, 24))
        nuova = persone.passa_delega(richiesta(segreteria), vecchia, anna, dal)
        vecchia.refresh_from_db()
        assert nuova.capo == anna and nuova.data_inizio == dal
        assert nuova.data_fine == durata.sposta(OGGI, 36)
        if dal == OGGI:
            assert vecchia.cessata_il == OGGI
        else:
            assert vecchia.data_fine == dal - durata.UN_GIORNO

    def test_se_la_nomina_non_va_non_cambia_nulla(self, segreteria, nomina, luca, delega):
        vecchia = nomina(delega, luca, "UNICO", data_fine=durata.sposta(OGGI, 24))
        fuori = crea_capo("8", "Ezio")
        fuori.attivo = False
        fuori.save()
        with pytest.raises(ValidationError):
            persone.passa_delega(richiesta(segreteria), vecchia, fuori, OGGI)
        vecchia.refresh_from_db()
        assert vecchia.cessata_il is None

    def test_solo_deleghe(self, segreteria, luca, anna):
        mandato = NominaZona.objects.get(capo=luca)
        with pytest.raises(ValidationError, match="solo le deleghe"):
            persone.passa_delega(richiesta(segreteria), mandato, anna, FRA_UN_MESE)


class TestPagine:
    def test_delega_dalla_scheda(self, client, segreteria, luca, delega):
        client.force_login(segreteria)
        url = "/organi-di-zona/organigramma/persone/1/"
        assert "Fo.Ca." in client.get(url).content.decode()
        verifica = client.post(url, {"azione": "delega", "delega": f"{delega.pk}:UNICO"})
        pagina = client.get(verifica.url)
        assert pagina.context["esito"].blocchi == []
        fine = durata.sposta(OGGI, 24).isoformat()
        assert f'value="{fine}"' in pagina.content.decode()
        dati = {
            "codice_socio": "1",
            "data_inizio": OGGI.isoformat(),
            "data_fine": fine,
            "conferma": "1",
            "torna": "persona",
        }
        assert client.post(verifica.url.split("?")[0], dati).url == url
        assert persone.scheda(luca).deleghe[0].incarico == delega
        assert persone.deleghe_libere(luca) == []

    def test_gruppi_e_mandati_dalla_scheda(self, client, segreteria, luca, gruppo):
        client.force_login(segreteria)
        url = "/organi-di-zona/organigramma/persone/1/"
        client.post(url, {"azione": "tutor", "gruppi": [gruppo.pk], "dal": OGGI.isoformat()})
        assert Tutoraggio.objects.get().capo == luca
        client.post(url, {"azione": "tutor_chiudi", "id": Tutoraggio.objects.get().pk})
        assert not persone.scheda(luca).tutoraggi
        client.post(
            url, {"azione": "mandato", "tipo": "RDZ", "dal": "2020-01-01", "al": "2021-01-01"}
        )
        assert "Responsabile di Zona" in client.get(url).content.decode()
        client.post(url, {"azione": "mandato_togli", "id": MandatoPassato.objects.get().pk})
        assert not MandatoPassato.objects.exists()

    def test_revisione(self, client, segreteria, nomina, luca, anna, delega, gruppo):
        vecchia = nomina(delega, luca, "UNICO", data_fine=durata.sposta(OGGI, 24))
        client.force_login(segreteria)
        testo = client.get(REVISIONE).content.decode()
        assert "Luca Prova" in testo and "Senza tutor" in testo
        dal = OGGI.isoformat()
        client.post(REVISIONE, {"azione": "passa", "id": vecchia.pk, "persona": "2", "dal": dal})
        assert NominaZona.objects.aperte().get(incarico=delega).capo == anna
        client.post(REVISIONE, _tabella((gruppo, "2", dal)))
        assert "Senza tutor" not in client.get(REVISIONE).content.decode()

    def test_una_riga_sola_per_le_nomine_riportate(self, segreteria, luca):
        organigramma.duplica_anno(richiesta(segreteria), ANNO + 1)
        assert NominaZona.objects.filter(capo=luca).count() == 2
        assert len(persone.scheda(luca).mandati) == 1
        assert len(persone.comitato()[0].mandati) == 1

    def test_id_non_valido(self, client, segreteria, luca):
        client.force_login(segreteria)
        for azione in ("chiudi", "passa"):
            assert client.post(REVISIONE, {"azione": azione, "id": "x"}).status_code == 404

    def test_solo_i_gestori(self, client, luca):
        client.force_login(persona("mcz@campania.agesci.it", Ruolo.Tipo.MCZ))
        for url in (REVISIONE, "/organi-di-zona/organigramma/persone/1/"):
            assert client.get(url).status_code == 403
            assert client.post(url, {"azione": "tutor"}).status_code == 403
