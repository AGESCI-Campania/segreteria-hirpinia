# ruff: noqa: F811  (le fixture importate da pattuglie)
"""Elenco dei tirocinanti Fo.Ca. (D-76). Solo persone inventate."""

import datetime
import io

import pytest
from auditlog.models import LogEntry
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from apps.accounts.models import Delega, Ruolo
from apps.accounts.permessi import con_ruolo_in_uso
from apps.accounts.ruolo_in_uso import scelte
from apps.anagrafica import tirocinio
from apps.anagrafica.importazione_autorizzazioni import recupera_ingressi_dai_pdf
from apps.anagrafica.models import (
    BrancaUnita,
    Capo,
    CensimentoCapo,
    DecisioneTirocinio,
    EsportazioneAnagrafica,
    FunzioneIncarico,
    IncaricoUnita,
    OrigineIncarico,
)
from apps.anagrafica.tests.test_capi_in_attesa import _autorizza
from apps.anagrafica.tests.test_importazione_buonacaccia import _csv_testo, _importa, _riga
from apps.anagrafica.tirocinio import Formato, Scelta, Sezione
from apps.core.menu import sezioni_menu
from apps.core.models import ImpostazioniPiattaforma
from apps.organizzazione.models import Gruppo, anno_scout_corrente
from apps.pattuglie import modulo, nomine, organigramma
from apps.pattuglie.models import AreaIncarico, IncaricoZona, RuoloInZona
from apps.pattuglie.tests.conftest import (  # noqa: F401  (fixture)
    crea_comitato,
    crea_incarico,
    nomina,
    persona,
    richiesta,
    segreteria,
)

pytestmark = pytest.mark.django_db

ANNO = anno_scout_corrente()
OGGI = timezone.localdate()
GIORNO = datetime.timedelta(days=1)
Tipo = Ruolo.Tipo


@pytest.fixture(autouse=True)
def modulo_acceso(db):
    ImpostazioniPiattaforma.objects.update_or_create(
        pk=1, defaults={"modulo_pattuglie_attivo": True}
    )


@pytest.fixture(autouse=True)
def cartella_media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


@pytest.fixture
def gruppo() -> Gruppo:
    return Gruppo.objects.create(codice="E0133", nome="AVELLINO 1")


@pytest.fixture
def altro() -> Gruppo:
    return Gruppo.objects.create(codice="E0134", nome="AVELLINO 2")


@pytest.fixture
def cg(gruppo):
    utente = persona("cg@campania.agesci.it")
    Ruolo.objects.create(utente=utente, tipo=Tipo.CG, gruppo=gruppo)
    return utente


def censisci(codice, gruppo, livello=1, *, ingresso="", anno=ANNO, **censimento) -> Capo:
    capo, _ = Capo.objects.get_or_create(
        codice_socio=codice,
        defaults={
            "nome": f"NOME{codice}",
            "cognome": f"COGNOME{codice}",
            "email": f"capo{codice}@example.org",
            "cellulare": "3330000000",
        },
    )
    CensimentoCapo.objects.create(
        capo=capo,
        anno_scout=anno,
        gruppo=gruppo,
        livello_foca=livello,
        ingresso_coca=ingresso,
        **censimento,
    )
    return capo


def dove(codice, utente) -> str | None:
    riga = next((r for r in tirocinio.elenco(utente).righe if r.capo.pk == codice), None)
    return riga.sezione if riga else None


def valida(codice) -> DecisioneTirocinio | None:
    return DecisioneTirocinio.objects.filter(capo_id=codice, annullata_il__isnull=True).first()


def anno_prossimo(monkeypatch) -> None:
    monkeypatch.setattr(tirocinio, "anno_scout_corrente", lambda: ANNO + 1)


class TestSezioni:
    @pytest.mark.parametrize(
        ("ingresso", "sezione"),
        [
            (str(ANNO), Sezione.TIROCINANTI),
            (str(ANNO + 1), Sezione.TIROCINANTI),
            (str(ANNO - 1), Sezione.POTENZIALI),
            ("", Sezione.POTENZIALI),
            (f"{ANNO}/{ANNO + 1}", Sezione.POTENZIALI),
            (f" {ANNO}", Sezione.POTENZIALI),
            (str(ANNO)[2:], Sezione.POTENZIALI),
            ("٢٠٢٧", Sezione.POTENZIALI),
        ],
    )
    def test_noti_a_livello_1(self, gruppo, segreteria, ingresso, sezione):
        censisci("1", gruppo, ingresso=ingresso)
        assert dove("1", segreteria) == sezione

    @pytest.mark.parametrize("livello", [2, 3, 5, 0, 9])
    def test_altri_livelli_fuori(self, gruppo, segreteria, livello):
        censisci("1", gruppo, livello, ingresso=str(ANNO))
        assert dove("1", segreteria) is None

    def test_noto_con_censimento_provvisorio_non_e_da_verificare(self, gruppo, segreteria):
        censisci("1", gruppo, anno=ANNO - 1, ingresso="2015")
        censisci("1", gruppo, provvisorio=True)
        assert dove("1", segreteria) == Sezione.POTENZIALI

    def test_livello_mancante_di_un_noto(self, gruppo, segreteria):
        censisci("1", gruppo, anno=ANNO - 1, ingresso=str(ANNO))
        censisci("1", gruppo, None, provvisorio=True)
        assert dove("1", segreteria) == Sezione.TIROCINANTI
        censisci("2", gruppo, None, anno=ANNO - 1)
        censisci("2", gruppo, None, provvisorio=True)
        censisci("3", gruppo, None)
        assert dove("2", segreteria) is None
        assert dove("3", segreteria) is None

    def test_vale_il_livello_dell_ultimo_censimento(self, gruppo, segreteria):
        censisci("1", gruppo, 1, anno=ANNO - 1)
        censisci("1", gruppo, 2, provvisorio=True)
        assert dove("1", segreteria) is None

    def test_mai_confermati(self, gruppo, segreteria):
        censisci("1", gruppo, 1, provvisorio=True)
        censisci("2", gruppo, None, provvisorio=True)
        censisci("3", gruppo, 3, provvisorio=True)
        assert dove("1", segreteria) == Sezione.DA_VERIFICARE
        assert dove("2", segreteria) == Sezione.DA_VERIFICARE
        assert dove("3", segreteria) is None
        (riga,) = (r for r in tirocinio.elenco(segreteria).righe if r.capo.pk == "2")
        assert riga.livello_esteso == "1 - Nulla (non indicato nell'autorizzazione)"

    def test_in_archivio_non_compare(self, gruppo, segreteria):
        capo = censisci("1", gruppo)
        tirocinio.segna_completato(segreteria, "1", OGGI)
        capo.attivo = False
        capo.save()
        assert dove("1", segreteria) is None

    def test_cambio_d_anno(self, gruppo, segreteria, monkeypatch):
        censisci("1", gruppo, ingresso=str(ANNO))
        censisci("2", gruppo)
        censisci("3", gruppo)
        tirocinio.segna_in_corso(segreteria, "2")
        tirocinio.segna_completato(segreteria, "3", OGGI)
        assert dove("2", segreteria) == Sezione.TIROCINANTI
        anno_prossimo(monkeypatch)
        assert dove("1", segreteria) == Sezione.POTENZIALI
        assert dove("2", segreteria) == Sezione.POTENZIALI
        assert dove("3", segreteria) == Sezione.COMPLETATI

    def test_unita_una_riga_per_persona(self, gruppo, altro, segreteria):
        capo = censisci("1", gruppo)
        for g, codice, funzione in (
            (gruppo, "L1", FunzioneIncarico.CAPO_UNITA),
            (gruppo, "L1", FunzioneIncarico.MAESTRO_NOVIZI),
            (altro, "T1", FunzioneIncarico.AIUTO_CAPO_UNITA),
        ):
            IncaricoUnita.objects.create(
                capo=capo,
                anno_scout=ANNO,
                gruppo_servizio=g,
                codice_unita=codice,
                nome_unita="BRANCO",
                branca=BrancaUnita.LC,
                funzione=funzione,
                origine=OrigineIncarico.IMPORT,
            )
        (riga,) = tirocinio.elenco(segreteria).righe
        assert riga.unita == [
            "BRANCO (L1), Lupetti/Coccinelle",
            "BRANCO (T1), Lupetti/Coccinelle - AVELLINO 2",
        ]


class TestIngressoDallAutorizzazione:
    def _nuovo(self, livello=1, ingresso=str(ANNO), codice="1"):
        return _autorizza(codice, livello_foca=livello, ingresso_coca=ingresso)

    def test_entrato_quest_anno_e_subito_tirocinante(self, gruppo, segreteria):
        self._nuovo()
        (riga,) = tirocinio.elenco(segreteria).righe
        assert riga.sezione == Sezione.TIROCINANTI
        assert riga.ingresso_esteso == str(ANNO)
        assert riga.correggibile

    @pytest.mark.parametrize(
        ("livello", "ingresso", "sezione"),
        [
            (1, str(ANNO - 1), Sezione.DA_VERIFICARE),
            (1, "", Sezione.DA_VERIFICARE),
            (0, str(ANNO), Sezione.DA_VERIFICARE),
            (3, str(ANNO), None),
        ],
    )
    def test_gli_altri_come_prima(self, gruppo, segreteria, livello, ingresso, sezione):
        self._nuovo(livello, ingresso)
        assert dove("1", segreteria) == sezione

    def test_il_capogruppo_puo_correggere_il_livello(self, gruppo, cg):
        self._nuovo()
        tirocinio.correggi_livello(cg, "1", 3)
        assert dove("1", cg) is None
        assert [r.capo.pk for r in tirocinio.elenco(cg).ancora_correggibili] == ["1"]

    def test_un_nuovo_import_non_perde_il_livello_a_mano(self, gruppo, segreteria):
        self._nuovo(ingresso="")
        tirocinio.correggi_livello(segreteria, "1", 3)
        self._nuovo()
        censimento = CensimentoCapo.objects.get()
        assert (censimento.livello_foca, censimento.ingresso_coca) == (3, str(ANNO))

    def test_vince_la_ricerca_soci(self, gruppo, segreteria):
        censisci("1", gruppo, anno=ANNO - 1, ingresso="2015")
        self._nuovo()
        assert dove("1", segreteria) == Sezione.POTENZIALI
        CensimentoCapo.objects.filter(anno_scout=ANNO).update(
            provvisorio=False, ingresso_coca="2016"
        )
        self._nuovo()
        assert CensimentoCapo.objects.get(anno_scout=ANNO).ingresso_coca == "2016"

    def test_recupero_dai_pdf_salvati(self, gruppo, segreteria, monkeypatch):
        from apps.anagrafica import importazione_autorizzazioni as modulo_import

        piano, _ = self._nuovo(ingresso="")
        censisci("2", gruppo)
        ((pdf),) = piano.pdf_vincitori.values()
        for record in pdf.risultato.records:
            record["ingresso_coca"] = str(ANNO)
        monkeypatch.setattr(modulo_import, "parse_pdf", lambda _file: pdf.risultato)
        assert dove("1", segreteria) == Sezione.DA_VERIFICARE

        call_command("recupera_ingressi_coca")
        assert dove("1", segreteria) == Sezione.DA_VERIFICARE
        call_command("recupera_ingressi_coca", "--conferma")
        assert dove("1", segreteria) == Sezione.TIROCINANTI
        assert CensimentoCapo.objects.get(capo_id="2").ingresso_coca == ""
        assert modulo_import.recupera_ingressi_dai_pdf(scrivi=True).recuperati == 0

    def test_recupero_con_un_pdf_illeggibile(self, gruppo):
        self._nuovo(ingresso="")
        esito = recupera_ingressi_dai_pdf(scrivi=True)
        assert (esito.pdf_illeggibili, esito.recuperati) == (1, 0)


class TestDecisioni:
    def test_completato_prevale_e_non_tocca_il_livello(self, gruppo, segreteria):
        censisci("1", gruppo, ingresso=str(ANNO))
        tirocinio.segna_completato(segreteria, "1", OGGI)
        assert dove("1", segreteria) == Sezione.COMPLETATI
        censimento = CensimentoCapo.objects.get()
        assert censimento.livello_foca == 1
        for livello in (4, None):
            CensimentoCapo.objects.update(livello_foca=livello)
            assert dove("1", segreteria) == Sezione.COMPLETATI

    @pytest.mark.parametrize("data", [None, OGGI + GIORNO])
    def test_data_mancante_o_futura(self, gruppo, segreteria, data):
        censisci("1", gruppo)
        with pytest.raises(ValidationError):
            tirocinio.segna_completato(segreteria, "1", data)
        assert not DecisioneTirocinio.objects.exists()

    def test_una_nuova_decisione_annulla_la_precedente(self, gruppo, segreteria):
        censisci("1", gruppo)
        prima = tirocinio.segna_in_corso(segreteria, "1")
        seconda = tirocinio.segna_completato(segreteria, "1", OGGI)
        prima.refresh_from_db()
        assert (prima.annullata_da, bool(prima.annullata_il)) == (segreteria, True)
        assert valida("1") == seconda
        assert (seconda.decisa_da, seconda.anno_scout) == (segreteria, ANNO)
        assert DecisioneTirocinio.objects.count() == 2

    def test_ancora_in_tirocinio_si_rinnova_ogni_anno(self, gruppo, segreteria, monkeypatch):
        censisci("1", gruppo)
        tirocinio.segna_in_corso(segreteria, "1")
        anno_prossimo(monkeypatch)
        tirocinio.segna_in_corso(segreteria, "1")
        assert valida("1").anno_scout == ANNO + 1
        assert dove("1", segreteria) == Sezione.TIROCINANTI

    def test_annulla(self, gruppo, segreteria):
        censisci("1", gruppo)
        for decidi in (
            lambda: tirocinio.segna_in_corso(segreteria, "1"),
            lambda: tirocinio.segna_completato(segreteria, "1", OGGI),
        ):
            tirocinio.annulla_decisione(segreteria, "1", decidi().pk)
            assert dove("1", segreteria) == Sezione.POTENZIALI
        assert DecisioneTirocinio.objects.count() == 2

    def test_annulla_solo_la_decisione_che_si_ha_davanti(self, gruppo, segreteria):
        censisci("1", gruppo)
        vecchia = tirocinio.segna_in_corso(segreteria, "1")
        tirocinio.segna_completato(segreteria, "1", OGGI)
        for pk in (vecchia.pk, None):
            with pytest.raises(ValidationError):
                tirocinio.annulla_decisione(segreteria, "1", pk)
        assert dove("1", segreteria) == Sezione.COMPLETATI

    def test_solo_dalla_sezione_giusta(self, gruppo, segreteria):
        censisci("1", gruppo, ingresso=str(ANNO))
        censisci("2", gruppo, 3)
        censisci("3", gruppo, provvisorio=True)
        with pytest.raises(ValidationError):
            tirocinio.segna_in_corso(segreteria, "1")
        for codice in ("2", "3", "inesistente"):
            with pytest.raises(ValidationError):
                tirocinio.segna_completato(segreteria, codice, OGGI)
        with pytest.raises(ValidationError):
            tirocinio.conferma_tirocinante(segreteria, "1")
        tirocinio.segna_completato(segreteria, "1", OGGI)
        with pytest.raises(ValidationError):
            tirocinio.segna_completato(segreteria, "1", OGGI)

    def test_vincoli_nel_database(self, gruppo, segreteria):
        capo = censisci("1", gruppo)
        tirocinio.segna_in_corso(segreteria, "1")
        Stato = DecisioneTirocinio.Stato
        for dati in (
            {"stato": Stato.IN_CORSO},
            {"stato": Stato.COMPLETATO, "annullata_il": timezone.now()},
            {
                "stato": Stato.IN_CORSO,
                "annullata_il": timezone.now(),
                "data_completamento": OGGI,
            },
        ):
            with pytest.raises(IntegrityError), transaction.atomic():
                DecisioneTirocinio.objects.create(capo=capo, anno_scout=ANNO, **dati)

    def test_auditlog(self, gruppo, segreteria):
        censisci("1", gruppo)
        decisione = tirocinio.segna_in_corso(segreteria, "1")
        tirocinio.annulla_decisione(segreteria, "1", decisione.pk)
        azioni = LogEntry.objects.get_for_object(decisione).values_list("action", flat=True)
        assert sorted(azioni) == [LogEntry.Action.CREATE, LogEntry.Action.UPDATE]


class TestLivelloAMano:
    def test_conferma(self, gruppo, segreteria):
        censisci("1", gruppo, None, provvisorio=True)
        tirocinio.conferma_tirocinante(segreteria, "1")
        assert dove("1", segreteria) == Sezione.TIROCINANTI
        assert [r.capo.pk for r in tirocinio.elenco(segreteria).ancora_correggibili] == ["1"]
        voce = LogEntry.objects.get_for_model(CensimentoCapo).get()
        assert voce.actor == segreteria
        assert voce.changes == {
            "livello_foca": ["None", "1"],
            "livello_foca_manuale": ["False", "True"],
        }

    def test_correggi_e_ripensaci(self, gruppo, segreteria):
        censisci("1", gruppo, provvisorio=True)
        tirocinio.correggi_livello(segreteria, "1", 3)
        elenco = tirocinio.elenco(segreteria)
        assert dove("1", segreteria) is None
        assert [r.capo.pk for r in elenco.ancora_correggibili] == ["1"]
        tirocinio.correggi_livello(segreteria, "1", 1)
        assert dove("1", segreteria) == Sezione.TIROCINANTI

    @pytest.mark.parametrize("livello", [None, 0, 6])
    def test_livello_non_valido(self, gruppo, segreteria, livello):
        censisci("1", gruppo, provvisorio=True)
        with pytest.raises(ValidationError):
            tirocinio.correggi_livello(segreteria, "1", livello)

    def test_un_noto_non_si_corregge(self, gruppo, segreteria):
        censisci("1", gruppo, anno=ANNO - 1)
        censisci("1", gruppo, provvisorio=True)
        with pytest.raises(ValidationError):
            tirocinio.correggi_livello(segreteria, "1", 4)

    def test_reimport_autorizzazione(self, gruppo, segreteria):
        _autorizza("999", livello_foca=1)
        tirocinio.correggi_livello(segreteria, "999", 4)
        _autorizza("999", livello_foca=2)
        censimento = CensimentoCapo.objects.get()
        assert (censimento.livello_foca, censimento.livello_foca_manuale) == (4, True)

        _autorizza("999", livello_foca=1, anno=ANNO + 1)
        nuovo = CensimentoCapo.objects.get(anno_scout=ANNO + 1)
        assert (nuovo.livello_foca, nuovo.livello_foca_manuale) == (1, False)

    def test_ricerca_soci_vince(self, gruppo, segreteria):
        _autorizza("999", livello_foca=1)
        tirocinio.correggi_livello(segreteria, "999", 5)
        _importa(_csv_testo(_riga(anno=str(ANNO), codice_socio="999")))
        censimento = CensimentoCapo.objects.get()
        assert (censimento.livello_foca, censimento.livello_foca_manuale) == (3, False)
        assert not tirocinio.elenco(segreteria).righe
        with pytest.raises(ValidationError):
            tirocinio.correggi_livello(segreteria, "999", 1)


def incaricato(codice, nomina, gruppo, *, area=AreaIncarico.DELEGHE, posto="UNICO", **date):
    utente = persona(f"foca{codice}@example.org")
    capo = censisci(codice, gruppo, 5)
    capo.utente = utente
    capo.save()
    incarico = crea_incarico(
        f"Formazione Capi {codice}",
        area=area,
        ruolo_tipo="",
        ruolo_branca="",
        diarchia=False,
        gestisce_foca=True,
    )
    return utente, nomina(incarico, capo, posto, **date)


@pytest.fixture
def scena(gruppo, altro):
    """Nei due gruppi: un potenziale, un completato e uno da verificare."""
    chi = persona("rdz0@campania.agesci.it", Tipo.RDZ)
    for prefisso, g in (("1", gruppo), ("2", altro)):
        censisci(f"{prefisso}0", g)
        censisci(f"{prefisso}1", g)
        censisci(f"{prefisso}2", g, provvisorio=True)
        tirocinio.segna_completato(chi, f"{prefisso}1", OGGI)


def azioni(utente, prefisso):
    """Ogni azione, su una persona del gruppo di quel prefisso."""
    completata = valida(f"{prefisso}1").pk
    decide = [
        lambda: tirocinio.segna_in_corso(utente, f"{prefisso}0"),
        lambda: tirocinio.segna_completato(utente, f"{prefisso}0", OGGI),
        lambda: tirocinio.annulla_decisione(utente, f"{prefisso}1", completata),
    ]
    corregge = [
        lambda: tirocinio.conferma_tirocinante(utente, f"{prefisso}2"),
        lambda: tirocinio.correggi_livello(utente, f"{prefisso}2", 2),
    ]
    return decide, corregge


class TestPermessi:
    @pytest.mark.parametrize("ruolo", [Tipo.ADMIN, Tipo.SEGRETERIA, Tipo.RDZ])
    @pytest.mark.parametrize("per_delega", [False, True])
    def test_gestori_tutto(self, scena, ruolo, per_delega):
        utente = persona("chi@campania.agesci.it", ruolo)
        if per_delega:
            delegante, utente = utente, persona("delegato@campania.agesci.it")
            Delega.objects.create(
                delegante=delegante,
                delegato=utente,
                ruolo=delegante.ruoli.get(),
                data_fine=OGGI + GIORNO,
            )
        assert len(tirocinio.elenco(utente).righe) == 6
        for prefisso in "12":
            decide, corregge = azioni(utente, prefisso)
            for azione in decide + corregge:
                azione()

    def test_capogruppo_solo_i_suoi_e_solo_il_livello(self, scena, cg):
        assert {r.capo.pk for r in tirocinio.elenco(cg).righe} == {"10", "11", "12"}
        decide, corregge = azioni(cg, "1")
        for azione in decide:
            with pytest.raises(PermissionDenied):
                azione()
        for azione in corregge:
            azione()
        decide, corregge = azioni(cg, "2")
        for azione in decide + corregge:
            with pytest.raises(PermissionDenied):
                azione()
        with pytest.raises(PermissionDenied):
            tirocinio.conferma_tirocinante(cg, "inesistente")

    def test_capogruppo_vede_i_censiti_non_chi_presta_servizio(self, scena, cg, gruppo):
        IncaricoUnita.objects.create(
            capo_id="20",
            anno_scout=ANNO,
            gruppo_servizio=gruppo,
            codice_unita="L1",
            branca=BrancaUnita.LC,
            funzione=FunzioneIncarico.CAPO_UNITA,
            origine=OrigineIncarico.IMPORT,
        )
        assert dove("20", cg) is None

    @pytest.mark.parametrize("ruolo", [None, Tipo.AEZ, Tipo.MCZ, Tipo.CGZ, Tipo.IABZ, Tipo.ISZ])
    def test_gli_altri_niente(self, client, scena, ruolo):
        utente = persona("altro@campania.agesci.it", ruolo)
        decide, corregge = azioni(utente, "1")
        for azione in [*decide, *corregge, lambda: tirocinio.elenco(utente)]:
            with pytest.raises(PermissionDenied):
                azione()
        with pytest.raises(PermissionDenied):
            tirocinio.esporta(utente, Formato.PDF)
        assert "Tirocinanti" not in voci(utente)
        client.force_login(utente)
        assert client.get(reverse("anagrafica:tirocinanti")).status_code == 403
        assert client.post(reverse("anagrafica:tirocinanti_esporta")).status_code == 403
        url = reverse("anagrafica:tirocinio_conferma", args=["12"])
        assert client.post(url).status_code == 403

    def test_conta_il_ruolo_in_uso(self, scena, cg):
        """Capogruppo e membro del Comitato: da capogruppo il suo gruppo, da membro
        niente, e insieme mai tutta la Zona."""
        Ruolo.objects.create(utente=cg, tipo=Tipo.MCZ)
        per_tipo = {s.chiave.split(":")[0]: s.chiave for s in scelte(cg)}
        assert not tirocinio.puo_vedere(con_ruolo_in_uso(cg, per_tipo["MCZ"]))
        for chiave in (per_tipo["CG"], None):
            suo = tirocinio.perimetro(con_ruolo_in_uso(cg, chiave))
            assert suo == tirocinio.Perimetro(frozenset({"E0133"}), decide=False)

    def test_segreteria_che_opera_da_capogruppo_non_decide(self, scena, cg):
        Ruolo.objects.create(utente=cg, tipo=Tipo.SEGRETERIA)
        per_tipo = {s.chiave.split(":")[0]: s.chiave for s in scelte(cg)}
        with pytest.raises(PermissionDenied):
            tirocinio.segna_in_corso(con_ruolo_in_uso(cg, per_tipo["CG"]), "10")
        tirocinio.segna_in_corso(con_ruolo_in_uso(cg, per_tipo["SEGRETERIA"]), "20")


def voci(utente) -> list[str]:
    return [v.etichetta for s in sezioni_menu(utente) for v in s.voci]


class TestIncaricatiFoca:
    @pytest.mark.parametrize(
        "area", [AreaIncarico.DELEGHE, AreaIncarico.SETTORI, AreaIncarico.SUPPORTO]
    )
    def test_come_la_segreteria(self, scena, nomina, gruppo, area):
        utente, _n = incaricato("90", nomina, gruppo, area=area)
        assert "Tirocinanti" in voci(utente)
        decide, corregge = azioni(utente, "2")
        for azione in decide + corregge:
            azione()

    def test_modulo_spento(self, scena, nomina, gruppo, segreteria):
        utente, _n = incaricato("90", nomina, gruppo)
        modulo.imposta(richiesta(segreteria), acceso=False)
        assert not tirocinio.puo_vedere(utente)
        assert "Tirocinanti" not in voci(utente)
        assert tirocinio.puo_vedere(segreteria)

    def test_nomina_futura(self, scena, nomina, gruppo):
        utente, _n = incaricato("90", nomina, gruppo, data_inizio=OGGI + GIORNO)
        assert not tirocinio.puo_vedere(utente)

    def test_nomina_cessata(self, scena, nomina, gruppo, segreteria):
        utente, n = incaricato("90", nomina, gruppo)
        nomine.cessa(richiesta(segreteria), n)
        assert not tirocinio.puo_vedere(utente)

    def test_incarico_senza_la_casella(self, scena, nomina, gruppo):
        utente, n = incaricato("90", nomina, gruppo)
        IncaricoZona.objects.filter(pk=n.incarico_id).update(gestisce_foca=False)
        assert not tirocinio.puo_vedere(utente)

    def test_con_un_ruolo_vale_solo_da_quel_ruolo(self, scena, gruppo, nomina):
        """L'incaricato ai settori che è anche capogruppo (D-73)."""
        utente, n = incaricato("90", nomina, gruppo, area=AreaIncarico.SETTORI)
        IncaricoZona.objects.filter(pk=n.incarico_id).update(
            ruolo_tipo=RuoloInZona.ISZ, ruolo_settore="Formazione Capi"
        )
        Ruolo.objects.create(utente=utente, tipo=Tipo.ISZ, settore="Formazione Capi")
        Ruolo.objects.create(utente=utente, tipo=Tipo.CG, gruppo=gruppo)
        per_tipo = {s.chiave.split(":")[0]: s.chiave for s in scelte(utente)}
        assert tirocinio.perimetro(con_ruolo_in_uso(utente, per_tipo["ISZ"])).gruppi is None
        da_cg = tirocinio.perimetro(con_ruolo_in_uso(utente, per_tipo["CG"]))
        assert (da_cg.gruppi, da_cg.decide) == (frozenset({"E0133"}), False)

    @pytest.mark.parametrize("area", [AreaIncarico.BRANCHE, AreaIncarico.COMITATO])
    def test_aree_non_ammesse(self, area):
        crea = crea_comitato if area == AreaIncarico.COMITATO else crea_incarico
        with pytest.raises(ValidationError) as errore:
            crea("Prova", gestisce_foca=True)
        assert set(errore.value.message_dict) == {"gestisce_foca"}

    def test_si_copia_all_anno_dopo(self, segreteria):
        crea_incarico(
            "Formazione Capi",
            area=AreaIncarico.DELEGHE,
            ruolo_tipo="",
            ruolo_branca="",
            gestisce_foca=True,
        )
        organigramma.duplica_anno(richiesta(segreteria), ANNO + 1)
        assert IncaricoZona.objects.get(anno_scout=ANNO + 1, nome="Formazione Capi").gestisce_foca

    def test_gli_accessi_si_vedono_prima_di_confermare(self, client, gruppo, segreteria):
        capo = censisci("90", gruppo, 5)
        incarico = crea_incarico(
            "Formazione Capi",
            area=AreaIncarico.DELEGHE,
            ruolo_tipo="",
            ruolo_branca="",
            diarchia=False,
            gestisce_foca=True,
        )
        client.force_login(segreteria)
        risposta = client.post(
            reverse("pattuglie:nomina", args=[incarico.pk, "UNICO"]),
            {"codice_socio": capo.pk, "data_inizio": OGGI, "data_fine": OGGI + GIORNO},
        )
        testo = risposta.content.decode()
        assert "Accessi dell'incarico" in testo
        assert "Elenco dei tirocinanti di tutta la Zona" in testo

    def test_casella_nel_form(self, client, segreteria):
        client.force_login(segreteria)
        assert (
            "Gestisce la Formazione Capi"
            in client.get(reverse("pattuglie:incarico_crea")).content.decode()
        )
        client.get(reverse("pattuglie:organigramma"))
        fisso = IncaricoZona.objects.filter(anno_scout=ANNO).exclude(fisso="").first()
        url = reverse("pattuglie:incarico_modifica", args=[fisso.pk])
        assert "Gestisce la Formazione Capi" not in client.get(url).content.decode()


class TestNominaConLivelloAMano:
    @pytest.fixture
    def corretto(self, gruppo, segreteria) -> Capo:
        capo = censisci("1", gruppo, provvisorio=True)
        capo.sesso = "M"
        capo.save()
        tirocinio.correggi_livello(segreteria, "1", 5)
        return capo

    def test_in_comitato_blocca(self, corretto, nomina):
        incarico = crea_comitato()
        esito = nomine.verifica_nomina(incarico, corretto, "M", OGGI, OGGI + GIORNO)
        assert [b for b in esito.blocchi if "indicato a mano" in b]
        with pytest.raises(ValidationError):
            nomina(incarico, corretto)

    def test_assistente_ecclesiastico_senza_livello_registrato(self, corretto, nomina):
        """Per lui il livello non si controlla, ma quello a mano non deve restare
        nella nomina: varrebbe cambiando poi il ruolo dell'incarico."""
        n = nomina(crea_comitato(ruolo_tipo=RuoloInZona.AEZ), corretto)
        assert n.livello_foca_alla_nomina is None

    def test_fuori_dal_comitato_solo_un_avviso(self, corretto, nomina):
        incarico = crea_incarico()
        esito = nomine.verifica_nomina(incarico, corretto, "M", OGGI, OGGI + GIORNO)
        assert not esito.blocchi and not esito.serve_motivo
        assert [a for a in esito.avvisi if "indicato a mano" in a]
        assert nomina(incarico, corretto).livello_foca_alla_nomina == 5


def excel(utente, scelta=Scelta.CONFERMATI) -> list[tuple]:
    file = tirocinio.esporta(utente, Formato.EXCEL, scelta)
    return list(load_workbook(io.BytesIO(file.contenuto)).active.iter_rows(values_only=True))


class TestEsportazioni:
    @pytest.fixture
    def persone(self, gruppo, altro, segreteria):
        censisci("1", gruppo, ingresso=str(ANNO))
        censisci("2", altro)
        censisci("3", gruppo, None, provvisorio=True)
        censisci("4", gruppo)
        tirocinio.segna_completato(segreteria, "4", OGGI)

    def test_excel_predefinito(self, persone, segreteria):
        intestazione, *righe = excel(segreteria)
        assert list(intestazione) == tirocinio.INTESTAZIONI
        assert righe == [
            (
                "1",
                "COGNOME1",
                "NOME1",
                "AVELLINO 1",
                "Nessun incarico",
                "1 - Nulla",
                str(ANNO),
                "Tirocinante",
            )
        ]

    def test_excel_tutti(self, persone, segreteria):
        righe = excel(segreteria, Scelta.TUTTI)[1:]
        assert [(r[0], r[-1]) for r in righe] == [
            ("1", "Tirocinante"),
            ("2", "Potenziale tirocinante"),
            ("3", "Da verificare"),
        ]
        assert not [v for r in righe for v in r if "@" in v or "333" in v]

    def test_excel_senza_formule(self, gruppo, segreteria):
        capo = censisci("1", gruppo, ingresso=str(ANNO))
        capo.cognome = "=1+1"
        capo.save()
        assert excel(segreteria)[1][1] == "'=1+1"

    @pytest.mark.parametrize("scelta", list(Scelta))
    def test_pdf(self, persone, segreteria, scelta, monkeypatch):
        import weasyprint

        html = []
        vero = weasyprint.HTML

        def spia(*, string):
            html.append(string)
            return vero(string=string)

        monkeypatch.setattr(weasyprint, "HTML", spia)
        file = tirocinio.esporta(segreteria, Formato.PDF, scelta)
        assert file.contenuto.startswith(b"%PDF")
        tutti = scelta == Scelta.TUTTI
        assert "COGNOME1" in html[0]
        assert ("COGNOME2" in html[0], "COGNOME3" in html[0]) == (tutti, tutti)
        assert "COGNOME4" not in html[0]
        assert "example.org" not in html[0] and "3330000000" not in html[0]

    def test_perimetro_e_registro(self, client, persone, cg):
        assert [r[0] for r in excel(cg, Scelta.TUTTI)[1:]] == ["1", "3"]
        traccia = EsportazioneAnagrafica.objects.get()
        assert (traccia.utente, traccia.numero_righe, traccia.numero_capi) == (cg, 2, 2)
        assert traccia.descrizione == "Tirocinanti, tutti, gruppo E0133, Excel"
        client.force_login(persona("admin@campania.agesci.it", Tipo.ADMIN))
        pagina = client.get(reverse("anagrafica:esportazione_lista"))
        assert traccia.descrizione in pagina.content.decode()

    @pytest.mark.parametrize(
        ("dati", "nome"),
        [
            ({}, f"tirocinanti_{ANNO}.pdf"),
            ({"formato": "xlsx"}, f"tirocinanti_{ANNO}.xlsx"),
            ({"formato": "xlsx", "scelta": "tutti"}, f"tirocinanti_{ANNO}_tutti.xlsx"),
        ],
    )
    def test_dalla_pagina(self, client, persone, segreteria, dati, nome):
        client.force_login(segreteria)
        risposta = client.post(reverse("anagrafica:tirocinanti_esporta"), dati)
        assert risposta["Content-Disposition"] == f'attachment; filename="{nome}"'
        assert EsportazioneAnagrafica.objects.count() == 1

    def test_scelta_sconosciuta(self, client, persone, segreteria):
        client.force_login(segreteria)
        url = reverse("anagrafica:tirocinanti_esporta")
        assert client.post(url, {"scelta": "completati"}).status_code == 302
        assert not EsportazioneAnagrafica.objects.exists()


class TestPagina:
    def test_segreteria(self, client, scena, segreteria):
        client.force_login(segreteria)
        testo = client.get(reverse("anagrafica:tirocinanti")).content.decode()
        for atteso in ("Conferma tirocinante", "Ancora in tirocinio", "Nessuna persona in questa"):
            assert atteso in testo
        assert "D-76" not in testo and "example.org" not in testo

    def test_capogruppo_non_vede_i_pulsanti_di_decisione(self, client, scena, cg):
        client.force_login(cg)
        testo = client.get(reverse("anagrafica:tirocinanti")).content.decode()
        assert "COGNOME10" in testo and "COGNOME20" not in testo
        assert "Conferma tirocinante" in testo
        assert reverse("anagrafica:tirocinio_completato", args=["10"]) not in testo
        assert reverse("anagrafica:tirocinio_in_corso", args=["10"]) not in testo
        assert reverse("anagrafica:tirocinio_annulla", args=["11"]) not in testo

    def test_azioni(self, client, scena, segreteria):
        client.force_login(segreteria)

        def invia(nome, codice, **dati):
            url = reverse(f"anagrafica:{nome}", args=[codice])
            assert client.get(url).status_code == 405
            risposta = client.post(url, dati, follow=True)
            assert risposta.status_code == 200
            return risposta.content.decode()

        assert "Indica la data" in invia(
            "tirocinio_completato", "10", data_completamento="31/31/2026"
        )
        assert "non può essere futura" in invia(
            "tirocinio_completato", "10", data_completamento=OGGI + GIORNO
        )
        invia("tirocinio_in_corso", "10")
        assert dove("10", segreteria) == Sezione.TIROCINANTI
        invia("tirocinio_annulla", "10", decisione=valida("10").pk)
        assert dove("10", segreteria) == Sezione.POTENZIALI
        invia("tirocinio_completato", "10", data_completamento=OGGI)
        assert valida("10").data_completamento == OGGI
        assert "Livello che si può ancora correggere" in invia("tirocinio_conferma", "12")
        invia("tirocinio_livello", "12", livello="4")
        assert CensimentoCapo.objects.get(capo_id="12").livello_foca == 4
        assert "Scegli un livello" in invia("tirocinio_livello", "12", livello="8")

    def test_audit_dalla_pagina_con_il_ruolo(self, client, scena, cg):
        client.force_login(cg)
        client.post(reverse("anagrafica:tirocinio_livello", args=["12"]), {"livello": "3"})
        voce = LogEntry.objects.get_for_model(CensimentoCapo).get()
        assert (voce.actor, voce.actor_email) == (cg, cg.email)
        assert voce.changes["livello_foca"] == ["1", "3"]
        assert "Capogruppo" in voce.additional_data["con_ruolo"]

    def test_query_indipendenti_dai_capi(
        self, gruppo, segreteria, django_assert_max_num_queries, django_assert_num_queries
    ):
        def aggiungi(da, a):
            for n in range(da, a):
                capo = censisci(str(n), gruppo, provvisorio=n % 2 == 0)
                IncaricoUnita.objects.create(
                    capo=capo,
                    anno_scout=ANNO,
                    gruppo_servizio=gruppo,
                    codice_unita="L1",
                    branca=BrancaUnita.LC,
                    funzione=FunzioneIncarico.CAPO_UNITA,
                    origine=OrigineIncarico.IMPORT,
                )

        def leggi():
            return [r.unita for r in tirocinio.elenco(segreteria).righe]

        aggiungi(0, 2)
        with django_assert_max_num_queries(8) as prima:
            assert len(leggi()) == 2
        aggiungi(2, 20)
        with django_assert_num_queries(len(prima.captured_queries)):
            assert len(leggi()) == 20
