"""Capi creati dall'autorizzazione, «Senza incarichi» e archivio (D-75). Solo
persone inventate."""

import datetime

import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse

from apps.accounts.models import Delega, Ruolo, StatoUtente, TipoUtente, Utente
from apps.anagrafica.importazione_autorizzazioni import (
    applica_piano_autorizzazioni,
    costruisci_piano_autorizzazioni,
)
from apps.anagrafica.models import (
    Capo,
    CensimentoCapo,
    FunzioneIncarico,
    IncaricoUnita,
    OrigineIncarico,
    TrasferimentoCapo,
)
from apps.anagrafica.presenza import senza_incarichi
from apps.anagrafica.tests.test_importazione_autorizzazioni import _pdf, _record
from apps.anagrafica.tests.test_importazione_buonacaccia import _csv_testo, _importa, _riga
from apps.assemblee.elenco import anno_per_gruppo
from apps.assemblee.models import Assemblea, TipoAssemblea
from apps.contributi.inserimento import risolvi_gruppo_competente
from apps.core.menu import sezioni_menu
from apps.organizzazione.models import Gruppo, anno_scout_corrente

pytestmark = pytest.mark.django_db

ANNO = anno_scout_corrente()


@pytest.fixture
def gruppo() -> Gruppo:
    return Gruppo.objects.create(codice="E0133", nome="AVELLINO 1")


@pytest.fixture
def altro() -> Gruppo:
    return Gruppo.objects.create(codice="E0134", nome="AVELLINO 2")


def _censito(codice, gruppo, *, anno=ANNO - 1, **capo) -> Capo:
    c = Capo.objects.create(
        codice_socio=codice, **{"nome": "ANNA", "cognome": "VERDI", "sesso": "F", **capo}
    )
    CensimentoCapo.objects.create(capo=c, anno_scout=anno, gruppo=gruppo, livello_foca=5)
    return c


def _autorizza(*codici, gruppo="E0133", anno=ANNO, **record):
    pdf = _pdf(
        nome_file=f"{gruppo}-{anno}.pdf",
        gruppo_codice=gruppo,
        anno=anno,
        data_aggiornamento=datetime.datetime(anno - 1, 11, 5),
        records=[
            _record(codice_socio=c, anno=anno, codice_gruppo=gruppo, **record) for c in codici
        ],
    )
    piano = costruisci_piano_autorizzazioni([pdf])
    return piano, applica_piano_autorizzazioni(piano, utente=None)


def _persona(email, ruolo=None, **kwargs) -> Utente:
    u = Utente.objects.create_user(
        username=email,
        email=email,
        password="prova-prova",
        tipo=TipoUtente.PERSONA,
        stato=StatoUtente.ATTIVO,
        **kwargs,
    )
    if ruolo:
        Ruolo.objects.create(utente=u, tipo=ruolo)
    return u


def _in_lista(*gruppi) -> set[str]:
    return {c.capo_id for c in senza_incarichi(gruppi, ANNO)}


class TestCapoNuovo:
    def test_creato_con_incarico_e_censimento_provvisorio(self, gruppo):
        piano, importazione = _autorizza("999", nome="NERI LUCA", livello_foca=2)

        assert [p.codice_socio for p in piano.nuovi] == ["999"]
        assert importazione.conteggi["capi_creati"] == 1
        capo = Capo.objects.get(pk="999")
        assert (capo.cognome, capo.nome, capo.sesso, capo.email) == ("NERI", "LUCA", "M", "")
        censimento = capo.censimenti.get()
        assert (censimento.provvisorio, censimento.gruppo_id, censimento.livello_foca) == (
            True,
            "E0133",
            2,
        )
        assert censimento.a_disposizione is False
        assert capo.incarichi.get().origine == OrigineIncarico.IMPORT

    def test_nome_con_piu_parole_non_si_divide(self, gruppo):
        _autorizza("999", nome="DE LUCA MARIA ROSA")

        capo = Capo.objects.get(pk="999")
        assert (capo.cognome, capo.nome) == ("DE LUCA MARIA ROSA", "")
        assert str(capo) == "DE LUCA MARIA ROSA (999)"

    def test_anteprima_non_scrive(self, gruppo):
        costruisci_piano_autorizzazioni([_pdf(records=[_record(codice_socio="999")])])
        assert not Capo.objects.exists()

    def test_reimport_idempotente(self, gruppo):
        _autorizza("999")
        _piano, seconda = _autorizza("999")
        assert seconda.conteggi["capi_creati"] == 0
        assert CensimentoCapo.objects.count() == 1

    def test_la_ricerca_soci_completa_la_scheda(self, gruppo):
        _autorizza("999", nome="DE LUCA MARIA ROSA")
        _importa(
            _csv_testo(
                _riga(anno=str(ANNO), codice_socio="999", nome="MARIA ROSA", cognome="DE LUCA")
            )
        )

        capo = Capo.objects.get()
        assert (capo.cognome, capo.nome, capo.email) == (
            "DE LUCA",
            "MARIA ROSA",
            "socio@example.org",
        )
        assert capo.censimenti.get().provvisorio is False
        assert capo.incarichi.filter(cessato_il__isnull=True).count() == 1

    def test_censito_altrove_non_e_un_trasferimento(self, gruppo, altro):
        _autorizza("999")
        _importa(
            _csv_testo(
                _riga(
                    anno=str(ANNO), codice_socio="999", ordinale="E0134", gruppo_nome="AVELLINO 2"
                )
            )
        )

        assert CensimentoCapo.objects.get().gruppo_id == "E0134"
        assert not TrasferimentoCapo.objects.exists()
        assert IncaricoUnita.objects.get().cessato_il is None

    def test_la_ricerca_soci_che_non_lo_contiene_non_lo_disattiva(self, gruppo):
        _autorizza("999")
        importazione = _importa(_csv_testo(_riga(anno=str(ANNO), codice_socio="10001")))

        assert Capo.objects.get(pk="999").attivo is True
        assert [a["codice_socio"] for a in importazione.anomalie if a["campo"] == "In attesa"] == [
            "999"
        ]

    def test_ne_lo_disattiva_quella_dell_anno_prima(self, gruppo):
        vecchio = _censito("10", gruppo)
        _autorizza("10", "999")
        _importa(_csv_testo(_riga(anno=str(ANNO - 1), codice_socio="10001")))
        vecchio.refresh_from_db()
        assert vecchio.attivo is True
        assert Capo.objects.get(pk="999").attivo is True

    def test_mai_confermato_esce_l_anno_dopo(self, gruppo):
        _autorizza("999", anno=ANNO - 1)
        _importa(_csv_testo(_riga(anno=str(ANNO), codice_socio="10001")))
        assert Capo.objects.get(pk="999").attivo is False

    def test_niente_contributi_finche_in_attesa(self, gruppo):
        _autorizza("999")
        segreteria = _persona("s@campania.agesci.it", Ruolo.Tipo.SEGRETERIA)
        with pytest.raises(ValidationError, match="in attesa di ricerca soci"):
            risolvi_gruppo_competente(segreteria, "999", anno_scout=ANNO)

    def test_non_cambia_l_anno_dei_censiti_di_un_assemblea(self, gruppo):
        _censito("10", gruppo)
        _autorizza("10")
        assemblea = Assemblea(anno_scout=ANNO, tipo=TipoAssemblea.AUTUNNALE)
        assert anno_per_gruppo(assemblea, gruppo) == ANNO - 1


class TestCapoGiaCensito:
    def test_il_gruppo_provvisorio_resta_il_suo(self, gruppo, altro):
        capo = _censito("10", altro)
        _autorizza("10")  # presta servizio in E0133
        nuovo = capo.censimenti.get(anno_scout=ANNO)
        assert (nuovo.provvisorio, nuovo.gruppo_id) == (True, "E0134")

    def test_un_censimento_confermato_non_si_tocca(self, gruppo, altro):
        capo = _censito("10", altro, anno=ANNO)
        _autorizza("10", livello_foca=1)
        censimento = capo.censimenti.get()
        assert (censimento.provvisorio, censimento.livello_foca) == (False, 5)


class TestVinceLAutorizzazione:
    """A parità di anno il gruppo dell'autorizzazione vale più di quello della
    ricerca soci (D-34)."""

    def _file_vecchio(self, codice="10"):
        return _importa(
            _csv_testo(
                _riga(
                    anno=str(ANNO),
                    codice_socio=codice,
                    ordinale="E0134",
                    gruppo_nome="AVELLINO 2",
                )
            )
        )

    def test_si_sposta_e_il_trasferimento_e_registrato(self, gruppo, altro):
        capo = _censito("10", altro, anno=ANNO)
        _autorizza("20", gruppo="E0134", nome="NERI LUCA")
        piano, importazione = _autorizza("10")

        assert [(c.capo, c.da, c.a) for c in piano.cambi_gruppo] == [(capo, altro, gruppo)]
        censimento = capo.censimenti.get()
        assert (censimento.gruppo_id, censimento.provvisorio) == ("E0133", False)
        t = TrasferimentoCapo.objects.get()
        assert (t.gruppo_origine_id, t.gruppo_destino_id, t.origine) == (
            "E0134",
            "E0133",
            "IMPORT_AUTORIZZAZIONI",
        )
        assert importazione.conteggi["capi_spostati_di_gruppo"] == 1
        assert capo.incarichi.get().cessato_il is None

        _autorizza("10")
        assert TrasferimentoCapo.objects.count() == 1

    def test_l_ordine_dei_pdf_non_conta(self, gruppo, altro):
        capo = _censito("10", altro, anno=ANNO)
        _autorizza("10")
        assert capo.censimenti.get().gruppo_id == "E0134"  # manca ancora quella di E0134
        _autorizza("20", gruppo="E0134", nome="NERI LUCA")
        assert capo.censimenti.get().gruppo_id == "E0133"

    def test_chi_e_in_tutte_e_due_resta(self, gruppo, altro):
        capo = _censito("10", altro, anno=ANNO)
        _autorizza("10", gruppo="E0134")
        piano, _ = _autorizza("10")
        assert piano.cambi_gruppo == []
        assert capo.censimenti.get().gruppo_id == "E0134"

    def test_in_piu_gruppi_nuovi_non_si_sceglie(self, gruppo, altro):
        Gruppo.objects.create(codice="E0135", nome="AVELLINO 3")
        capo = _censito("10", altro, anno=ANNO)
        _autorizza("10")
        _autorizza("10", gruppo="E0135")
        piano, _ = _autorizza("20", gruppo="E0134", nome="NERI LUCA")
        assert piano.cambi_gruppo == []
        assert any("AVELLINO 1, AVELLINO 3" in a.dettaglio for a in piano.anomalie)
        assert capo.censimenti.get().gruppo_id == "E0134"

    def test_comitato_non_si_sposta(self, gruppo):
        capo = _censito("10", Gruppo.objects.get(codice="E9001"), anno=ANNO)
        _autorizza("10")
        assert capo.censimenti.get().gruppo_id == "E9001"

    def test_un_autorizzazione_vecchia_non_sposta(self, gruppo, altro):
        capo = _censito("10", altro, anno=ANNO)
        _autorizza("20", gruppo="E0134", nome="NERI LUCA", anno=ANNO - 1)
        _autorizza("10", anno=ANNO - 1)
        assert capo.censimenti.get(anno_scout=ANNO).gruppo_id == "E0134"
        assert not TrasferimentoCapo.objects.exists()

    def test_provvisorio_si_sposta_e_la_ricerca_soci_registra_il_passaggio(self, gruppo, altro):
        capo = _censito("10", altro)
        _autorizza("20", gruppo="E0134", nome="NERI LUCA")
        _autorizza("10")
        nuovo = capo.censimenti.get(anno_scout=ANNO)
        assert (nuovo.gruppo_id, nuovo.provvisorio) == ("E0133", True)
        assert not TrasferimentoCapo.objects.exists()

        importazione = self._file_vecchio()
        nuovo.refresh_from_db()
        assert (nuovo.gruppo_id, nuovo.provvisorio) == ("E0133", False)
        assert TrasferimentoCapo.objects.get().gruppo_destino_id == "E0133"
        assert any("Vale l'autorizzazione" in a["dettaglio"] for a in importazione.anomalie)

    def test_una_ricerca_soci_successiva_non_riporta_indietro(self, gruppo, altro):
        capo = _censito("10", altro, anno=ANNO)
        _autorizza("20", gruppo="E0134", nome="NERI LUCA")
        _autorizza("10")

        self._file_vecchio()

        assert capo.censimenti.get().gruppo_id == "E0133"
        assert TrasferimentoCapo.objects.count() == 1
        assert capo.incarichi.get().cessato_il is None


class TestSenzaIncarichi:
    def test_chi_non_e_nel_pdf_resta_attivo_nella_lista(self, gruppo):
        _censito("10", gruppo)
        assente = _censito("11", gruppo)
        piano, _ = _autorizza("10")

        assert [c.capo_id for c in piano.senza_incarichi] == ["11"]
        assente.refresh_from_db()
        assert assente.attivo is True
        assert _in_lista("E0133") == {"11"}

    def test_chi_fa_servizio_altrove_non_c_e(self, gruppo, altro):
        _censito("10", gruppo)
        _censito("11", gruppo)
        _autorizza("11", gruppo="E0134", anno=ANNO - 1)  # l'altro gruppo è ancora all'anno prima
        piano, _ = _autorizza("10")
        assert piano.senza_incarichi == []
        assert _in_lista("E0133") == set()

    def test_senza_autorizzazione_o_del_comitato_non_c_e(self, gruppo):
        _censito("10", gruppo)
        comitato = Gruppo.objects.get(is_comitato_zona=True)
        _censito("11", comitato)
        assert _in_lista("E0133", "E9001") == set()

    def test_ne_esce_con_un_incarico(self, gruppo):
        _censito("10", gruppo)
        _censito("11", gruppo)
        _autorizza("10")
        _autorizza("10", "11")
        assert _in_lista("E0133") == set()

    def test_confermato_dalla_ricerca_soci_ci_resta(self, gruppo):
        _censito("10", gruppo)
        _censito("11", gruppo)
        _autorizza("10")
        _importa(
            _csv_testo(
                _riga(anno=str(ANNO), codice_socio="10"), _riga(anno=str(ANNO), codice_socio="11")
            )
        )
        assert _in_lista("E0133") == {"11"}


def _menu(utente) -> list[str]:
    return [v.etichetta for s in sezioni_menu(utente) for v in s.voci]


class TestPagine:
    @pytest.fixture
    def dati(self, gruppo, altro):
        for codice, g in (("10", gruppo), ("11", gruppo), ("20", altro), ("21", altro)):
            _censito(codice, g, cognome=f"COGNOME{codice}")
        _autorizza("10")
        _autorizza("20", gruppo="E0134")

    def test_capogruppo_vede_solo_i_suoi(self, client, dati, gruppo):
        cg = _persona("cg@campania.agesci.it")
        Ruolo.objects.create(utente=cg, tipo=Ruolo.Tipo.CG, gruppo=gruppo)
        client.force_login(cg)
        pagina = client.get(reverse("anagrafica:senza_incarichi")).content.decode()
        assert "COGNOME11" in pagina
        assert "COGNOME21" not in pagina
        assert "Senza incarichi" in _menu(cg)
        assert client.get(reverse("anagrafica:archivio")).status_code == 403

    def test_la_voce_di_menu_sparisce_se_vuota(self, client, gruppo):
        _censito("10", gruppo)
        _autorizza("10")
        cg = _persona("cg@campania.agesci.it")
        Ruolo.objects.create(utente=cg, tipo=Ruolo.Tipo.CG, gruppo=gruppo)
        client.force_login(cg)
        assert "Senza incarichi" not in _menu(cg)

    def test_archivio(self, client, rf, dati):
        from apps.anagrafica.views import ArchivioCapiView

        Capo.objects.filter(pk="11").update(attivo=False)
        richiesta = rf.get("/", {"q": "avellino 1"})
        richiesta.user = _persona("s@campania.agesci.it", Ruolo.Tipo.SEGRETERIA)
        risposta = ArchivioCapiView.as_view()(richiesta)
        assert [c.pk for c in risposta.context_data["capi"]] == ["11"]
        assert _in_lista("E0133") == set()


class TestUscitaERientro:
    @pytest.fixture
    def uscente(self, gruppo):
        """Capogruppo con account, un ruolo di Zona e una delega data e una ricevuta."""
        capo = _censito("10", gruppo)
        capo.utente = _persona("anna@campania.agesci.it")
        capo.save()
        IncaricoUnita.objects.create(
            capo=capo,
            anno_scout=ANNO - 1,
            gruppo_servizio=gruppo,
            branca="ADULTI",
            funzione=FunzioneIncarico.CAPO_GRUPPO,
            origine=OrigineIncarico.IMPORT,
        )
        cg = Ruolo.objects.create(
            utente=capo.utente, tipo=Ruolo.Tipo.CG, gruppo=gruppo, origine=Ruolo.Origine.DERIVATO
        )
        Ruolo.objects.create(utente=capo.utente, tipo=Ruolo.Tipo.MCZ)
        altro_utente = _persona("altro@campania.agesci.it", Ruolo.Tipo.SEGRETERIA)
        fine = datetime.date.today() + datetime.timedelta(days=30)
        Delega.objects.create(
            delegante=capo.utente, delegato=altro_utente, ruolo=cg, data_fine=fine
        )
        Delega.objects.create(
            delegante=altro_utente,
            delegato=capo.utente,
            ruolo=altro_utente.ruoli.get(),
            data_fine=fine,
        )
        return capo

    def _esce(self):
        return _importa(_csv_testo(_riga(anno=str(ANNO), codice_socio="10001")))

    def test_si_chiude_tutto(self, uscente):
        self._esce()
        uscente.refresh_from_db()
        assert uscente.attivo is False
        assert uscente.utente.stato == StatoUtente.SOSPESO
        assert not uscente.utente.ruoli.filter(attivo=True).exists()
        assert not Delega.objects.filter(attiva=True).exists()

    def test_rientra_con_l_autorizzazione_solo_da_capogruppo(self, uscente):
        self._esce()
        piano, _ = _autorizza("10", funzione="CAPO GRUPPO", branca="Adulti")
        assert [c.pk for c in piano.rientrano] == ["10"]
        uscente.refresh_from_db()
        assert uscente.attivo is True
        assert uscente.utente.stato == StatoUtente.ATTIVO
        assert [r.tipo for r in uscente.utente.ruoli.filter(attivo=True)] == [Ruolo.Tipo.CG]

    def test_non_rientra_con_file_dell_anno_prima(self, uscente):
        self._esce()
        piano, _ = _autorizza("10", anno=ANNO - 1)
        assert piano.rientrano == []
        _importa(_csv_testo(_riga(anno=str(ANNO - 1), codice_socio="10")))
        uscente.refresh_from_db()
        assert uscente.attivo is False
        assert uscente.utente.stato == StatoUtente.SOSPESO

    def test_account_sospeso_a_mano_resta_sospeso(self, uscente):
        Utente.objects.filter(pk=uscente.utente_id).update(stato=StatoUtente.SOSPESO)
        self._esce()
        _autorizza("10")
        uscente.refresh_from_db()
        assert uscente.attivo is True
        assert uscente.utente.stato == StatoUtente.SOSPESO

    def test_l_anteprima_dice_cosa_si_chiude(self, uscente):
        import io

        from apps.anagrafica.importazione import costruisci_piano
        from apps.anagrafica.parser.buonacaccia import parse_csv

        testo = _csv_testo(_riga(anno=str(ANNO), codice_socio="10001"))
        (riga,) = costruisci_piano(parse_csv(io.StringIO(testo))).in_uscita
        assert riga.capo == uscente
        assert "account" in riga.si_chiude and "deleghe ricevute" in riga.si_chiude

    def test_chi_importa_non_si_chiude_fuori(self, uscente):
        from apps.anagrafica.disattivazione import disattiva

        assert disattiva(uscente, eseguita_da=uscente.utente) is False
        uscente.utente.refresh_from_db()
        assert uscente.utente.stato == StatoUtente.ATTIVO
        assert uscente.utente.ruoli.filter(attivo=True).count() == 2

    def test_la_nomina_si_chiude(self, uscente):
        from apps.pattuglie.models import NominaZona
        from apps.pattuglie.tests.conftest import crea_incarico

        incarico = crea_incarico()
        nomina = NominaZona.objects.create(
            incarico=incarico,
            capo=uscente,
            posto="F",
            data_inizio=datetime.date.today(),
            data_fine=datetime.date.today() + datetime.timedelta(days=60),
        )
        self._esce()
        nomina.refresh_from_db()
        assert nomina.cessata_il is not None


class TestRuoloCapogruppo:
    def test_si_chiude_se_la_nuova_autorizzazione_non_lo_indica(self, gruppo):
        capo = _censito("10", gruppo, sesso="M")
        capo.utente = _persona("anna@campania.agesci.it")
        capo.save()
        _autorizza("10", anno=ANNO - 1, funzione="CAPO GRUPPO", branca="Adulti")
        assert capo.utente.ruoli.filter(attivo=True, tipo=Ruolo.Tipo.CG).exists()
        _autorizza("11", nome="NERI LUCA")
        assert not capo.utente.ruoli.filter(attivo=True, tipo=Ruolo.Tipo.CG).exists()

    def test_resta_se_il_suo_gruppo_e_ancora_all_anno_prima(self, gruppo, altro):
        capo = _censito("10", altro, sesso="M")
        capo.utente = _persona("anna@campania.agesci.it")
        capo.save()
        _autorizza("10", gruppo="E0134", anno=ANNO - 1, funzione="CAPO GRUPPO", branca="Adulti")
        _autorizza("10")  # servizio in un altro gruppo, nell'anno nuovo
        ruolo = capo.utente.ruoli.get(attivo=True)
        assert ruolo.gruppo_id == "E0134"
