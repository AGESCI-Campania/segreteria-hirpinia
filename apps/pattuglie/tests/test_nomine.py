"""Regole di nomina (D-72): diarchia, livello Fo.Ca., posti, cessazione."""

import datetime

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from apps.accounts.models import Delega, Ruolo
from apps.anagrafica.foca import etichetta_livello
from apps.pattuglie import nomine
from apps.pattuglie.models import NominaZona, RuoloInZona

from .conftest import ANNO, IERI, crea_capo, crea_comitato, crea_incarico, persona, richiesta

pytestmark = pytest.mark.django_db


def _verifica(incarico, capo, posto="M"):
    return nomine.verifica_nomina(
        incarico, capo, posto, timezone.localdate(), nomine.fine_predefinita(incarico)
    )


@pytest.mark.parametrize(
    ("livello", "testo"),
    [(3, "3 - CFM"), (5, "5 - Brevetto Nomina a Capo"), (9, "9"), (None, "Non indicato")],
)
def test_etichetta_livello(livello, testo):
    assert etichetta_livello(livello) == testo


class TestDiarchia:
    def test_un_uomo_e_una_donna(self, nomina):
        incarico = crea_incarico()
        nomina(incarico, crea_capo("1", "Luca"), "M")
        nomina(incarico, crea_capo("2", "Anna", "F"), "F")
        assert NominaZona.objects.aperte().count() == 2

    def test_stesso_sesso_bloccato(self, nomina):
        incarico = crea_incarico()
        nomina(incarico, crea_capo("1", "Luca"), "M")
        with pytest.raises(ValidationError, match="un uomo e una donna"):
            nomina(incarico, crea_capo("2", "Marco"), "F")

    @pytest.mark.parametrize("sesso", ["", "X"])
    def test_sesso_non_noto_e_solo_un_avviso(self, nomina, sesso):
        incarico, capo = crea_incarico(), crea_capo("1", "Luca", sesso)
        esito = _verifica(incarico, capo)
        assert not esito.blocchi
        assert "sesso" in esito.avvisi[0]
        assert nomina(incarico, capo).posto == "M"

    def test_senza_diarchia_una_sola_persona(self, nomina):
        incarico = crea_incarico(diarchia=False)
        nomina(incarico, crea_capo("1", "Luca"), "UNICO")
        with pytest.raises(ValidationError, match="occupato"):
            nomina(incarico, crea_capo("2", "Anna", "F"), "UNICO")
        with pytest.raises(ValidationError, match="non è previsto"):
            nomina(incarico, crea_capo("3", "Sara", "F"), "F")

    def test_la_stessa_persona_non_occupa_due_posti(self, nomina):
        incarico, capo = crea_incarico(), crea_capo("1", "Luca", "")
        nomina(incarico, capo, "M")
        with pytest.raises(ValidationError, match="ha già questo incarico"):
            nomina(incarico, capo, "F")


class TestLivelloFoca:
    @pytest.mark.parametrize("livello", [2, None, 0, 9])
    def test_sotto_soglia_o_ignoto_serve_il_motivo(self, nomina, livello):
        incarico, capo = crea_incarico(), crea_capo("1", "Luca", livello=livello)
        with pytest.raises(ValidationError, match="motivo"):
            nomina(incarico, capo, motivo="  ")
        fatta = nomina(incarico, capo, motivo="Campo a marzo")
        assert fatta.motivo_deroga == "Campo a marzo"
        assert fatta.livello_foca_alla_nomina == livello

    def test_a_soglia_il_motivo_non_si_registra(self, nomina):
        fatta = nomina(crea_incarico(), crea_capo("1", "Luca", livello=3), motivo="inutile")
        assert fatta.motivo_deroga == ""

    @pytest.mark.parametrize("livello", [4, None, 9])
    def test_comitato_senza_brevetto_bloccato_anche_con_motivo(self, nomina, livello):
        with pytest.raises(ValidationError, match="Brevetto"):
            nomina(crea_comitato(), crea_capo("1", "Luca", livello=livello), motivo="Urgente")

    def test_assistente_ecclesiastico_unica_eccezione(self, nomina):
        incarico = crea_comitato("AE", ruolo_tipo=RuoloInZona.AEZ, diarchia=False)
        nomina(incarico, crea_capo("1", "Luca", livello=None), "UNICO")
        assert NominaZona.objects.count() == 1

    def test_senza_censimento_dell_anno_vale_l_ultimo(self):
        esito = _verifica(crea_incarico(), crea_capo("1", "Luca", livello=4, anno=ANNO - 1))
        assert not esito.blocchi and not esito.serve_motivo
        assert f"{ANNO - 2}/{ANNO - 1}" in esito.avvisi[0]


class TestPersonaEDate:
    def test_capo_disattivato_o_mai_censito(self):
        incarico, capo = crea_incarico(), crea_capo("1", "Luca")
        capo.attivo = False
        capo.save()
        assert _verifica(incarico, capo).blocchi
        # Un censimento successivo all'anno dell'incarico non conta.
        assert _verifica(incarico, crea_capo("2", "Marco", anno=ANNO + 1)).blocchi

    def test_date_non_valide(self, nomina):
        oggi = timezone.localdate()
        incarico, capo = crea_incarico(), crea_capo("1", "Luca")
        with pytest.raises(ValidationError, match="prima dell'inizio"):
            nomina(incarico, capo, data_inizio=oggi, data_fine=IERI)
        with pytest.raises(ValidationError, match="già passata"):
            nomina(incarico, capo, data_inizio=IERI, data_fine=IERI)
        with pytest.raises(ValidationError, match="non può partire prima"):
            nomina(crea_incarico("Futuro", anno_scout=ANNO + 1), capo)
        dopo = nomine.fine_predefinita(incarico) + datetime.timedelta(days=1)
        with pytest.raises(ValidationError, match="anno successivo"):
            nomina(incarico, capo, data_inizio=dopo, data_fine=dopo)

    def test_una_nomina_scaduta_libera_il_posto(self, nomina):
        incarico = crea_incarico()
        vecchia = nomina(incarico, crea_capo("1", "Luca"))
        NominaZona.objects.filter(pk=vecchia.pk).update(data_inizio=IERI, data_fine=IERI)
        nomina(incarico, crea_capo("2", "Marco"))
        vecchia.refresh_from_db()
        assert vecchia.cessata_il == IERI


class TestCessazione:
    def test_chiude_ruolo_e_deleghe_senza_cancellare(self, nomina, segreteria):
        utente = persona("luca@example.it", codice_socio="1")
        fatta = nomina(crea_incarico(), crea_capo("1", "Luca"))
        ruolo = utente.ruoli.get()
        delega = Delega.objects.create(
            delegante=utente,
            delegato=persona("altro@example.it"),
            ruolo=ruolo,
            data_fine=fatta.data_fine,
        )

        nomine.cessa(richiesta(segreteria), fatta)

        for oggetto in (fatta, ruolo, delega):
            oggetto.refresh_from_db()
        assert fatta.cessata_il == timezone.localdate()
        assert ruolo.attivo is False
        assert delega.attiva is False
        with pytest.raises(ValidationError, match="già cessato"):
            nomine.cessa(richiesta(segreteria), fatta)


class TestChiPuo:
    def test_un_delegato_non_nomina(self, nomina, segreteria):
        delegato = persona("delegato@example.it")
        Delega.objects.create(
            delegante=segreteria,
            delegato=delegato,
            ruolo=segreteria.ruoli.get(),
            data_fine=timezone.localdate() + datetime.timedelta(days=30),
        )
        with pytest.raises(PermissionDenied):
            nomina(crea_incarico(), crea_capo("1", "Luca"), utente=delegato)

    def test_un_membro_di_comitato_non_nomina(self, nomina):
        with pytest.raises(PermissionDenied):
            nomina(
                crea_incarico(),
                crea_capo("1", "Luca"),
                utente=persona("m@campania.agesci.it", Ruolo.Tipo.MCZ),
            )

    def test_mai_durante_l_impersonificazione(self, nomina):
        with pytest.raises(PermissionDenied):
            nomina(crea_incarico(), crea_capo("1", "Luca"), impersonata=True)
        assert not NominaZona.objects.exists()
