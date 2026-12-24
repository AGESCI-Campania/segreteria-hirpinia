"""Ruoli in Zona nati dalle nomine e collegamento capo-account (D-72, D-30)."""

import datetime

import pytest
from django.core import mail
from django.core.exceptions import ValidationError
from django.utils import timezone

from apps.accounts.inviti import crea_invito, verifica_e_completa
from apps.accounts.models import InvitoAttivazione, Ruolo, StatoUtente, Utente
from apps.accounts.permessi import ruoli_effettivi
from apps.accounts.ruoli import crea_ruolo_esplicito, revoca_ruolo_esplicito
from apps.anagrafica.collegamento import collega_capo, collega_da_account
from apps.anagrafica.models import BrancaUnita, FunzioneIncarico, IncaricoUnita, OrigineIncarico
from apps.organizzazione.models import Gruppo
from apps.pattuglie import nomine
from apps.pattuglie.models import RuoloInZona

from .conftest import ANNO, crea_capo, crea_comitato, crea_incarico, persona, richiesta

pytestmark = pytest.mark.django_db


def _tipi(utente):
    return sorted((r.tipo, r.branca) for r in ruoli_effettivi(utente))


class TestRuoloDaNomina:
    def test_vale_anche_con_email_personale_e_scade_con_l_incarico(self, nomina):
        utente = persona("luca@example.it")
        capo = crea_capo("1", "Luca", email="Luca@example.it")
        fatta = nomina(crea_incarico(), capo)

        ruolo = utente.ruoli.get()
        assert (ruolo.tipo, ruolo.branca, ruolo.origine) == ("IABZ", "EG", "DERIVATO")
        assert ruolo.data_fine == fatta.data_fine
        assert ruoli_effettivi(utente, alla_data=fatta.data_fine + datetime.timedelta(1)) == []
        capo.refresh_from_db()
        assert capo.utente == utente

    def test_a_mano_il_dominio_resta_obbligatorio(self, segreteria):
        with pytest.raises(ValidationError, match="domini ammessi"):
            crea_ruolo_esplicito(
                utente_assegnante=segreteria,
                utente_destinatario=persona("luca@example.it"),
                tipo=Ruolo.Tipo.MCZ,
            )

    def test_rdz_anche_alla_persona_con_cg_di_zona_che_scade(self, nomina, segreteria):
        utente = persona("luca@example.it", codice_socio="1")
        incarico = crea_comitato("Responsabili di Zona", ruolo_tipo=RuoloInZona.RDZ)
        fatta = nomina(incarico, crea_capo("1", "Luca"))
        assert [t for t, _ in _tipi(utente)] == ["CG", "RDZ"]
        cg = utente.ruoli.get(tipo=Ruolo.Tipo.CG)
        assert cg.gruppo_id == "E9001"
        assert cg.data_fine == fatta.data_fine

        nomine.cessa(richiesta(segreteria), fatta)
        assert _tipi(utente) == []

    def test_due_incarichi_con_lo_stesso_ruolo(self, nomina, segreteria):
        utente, capo = persona("l@example.it", codice_socio="1"), crea_capo("1", "Luca")
        prima = nomina(crea_comitato("Uno"), capo)
        dopo = prima.data_fine + datetime.timedelta(days=90)
        nomina(crea_comitato("Due"), capo, data_fine=dopo)
        assert utente.ruoli.get().data_fine == dopo
        nomine.cessa(richiesta(segreteria), prima)
        assert _tipi(utente) == [("MCZ", "")]

    def test_il_ruolo_assegnato_a_mano_non_si_tocca(self, nomina, segreteria):
        utente = persona("luca@campania.agesci.it", codice_socio="1")
        a_mano = crea_ruolo_esplicito(
            utente_assegnante=segreteria, utente_destinatario=utente, tipo=Ruolo.Tipo.MCZ
        )
        fatta = nomina(crea_comitato(), crea_capo("1", "Luca"))
        nomine.cessa(richiesta(segreteria), fatta)
        a_mano.refresh_from_db()
        assert a_mano.attivo and a_mano.data_fine is None

        nuova = nomina(crea_comitato("Altro"), crea_capo("2", "Marco"))
        assert nuova.capo.utente is None
        revoca_ruolo_esplicito(utente=segreteria, ruolo=a_mano)
        assert _tipi(utente) == []

    def test_incarico_senza_ruolo(self, nomina):
        utente = persona("luca@example.it", codice_socio="1")
        nomina(crea_incarico(ruolo_tipo="", ruolo_branca=""), crea_capo("1", "Luca"))
        assert not utente.ruoli.exists()


class TestRiconoscimentoAccount:
    def test_email_condivisa_da_due_capi_non_identifica(self, nomina):
        utente = persona("famiglia@example.it")
        crea_capo("2", "Anna", "F", email="famiglia@example.it")
        nomina(crea_incarico(), crea_capo("1", "Luca", email="famiglia@example.it"))
        assert not utente.ruoli.exists()

    def test_account_in_attesa_non_riceve_ruoli(self, nomina):
        utente = persona("luca@example.it", stato=StatoUtente.IN_ATTESA)
        nomina(crea_incarico(), crea_capo("1", "Luca", email="luca@example.it"))
        assert not utente.ruoli.exists()

    def test_account_con_un_altro_codice_socio(self, nomina):
        utente = persona("luca@example.it", codice_socio="999")
        nomina(crea_incarico(), crea_capo("1", "Luca", email="luca@example.it"))
        assert not utente.ruoli.exists()

    def test_collegamenti_non_ammessi(self):
        capo, altro = crea_capo("1", "Luca"), crea_capo("2", "Marco")
        utente = persona("luca@example.it")
        collega_capo(capo, utente)
        with pytest.raises(ValidationError, match="un altro capo"):
            collega_capo(altro, utente)
        with pytest.raises(ValidationError, match="un altro account"):
            collega_capo(capo, persona("b@example.it"))


class TestAttivazione:
    def _attiva(self, segreteria, email, monkeypatch):
        monkeypatch.setattr("apps.accounts.inviti.genera_codice_otp", lambda: "CODICE22")
        crea_invito(email=email, creato_da=segreteria)
        return verifica_e_completa(email=email, codice="CODICE22", password="Prova-prova-1")

    def test_il_ruolo_si_apre_quando_arriva_l_account(self, nomina, segreteria, monkeypatch):
        nomina(crea_incarico(), crea_capo("1", "Luca", email="luca@example.it"))
        utente = self._attiva(segreteria, "luca@example.it", monkeypatch)
        assert utente.capo.pk == "1"
        assert _tipi(utente) == [("IABZ", "EG")]

    @pytest.mark.parametrize(
        ("email", "attesi"), [("l@campania.agesci.it", ["CG"]), ("l@example.it", [])]
    )
    def test_cg_da_incarico_solo_con_dominio_ammesso(self, segreteria, monkeypatch, email, attesi):
        IncaricoUnita.objects.create(
            capo=crea_capo("1", "Luca", email=email),
            anno_scout=ANNO,
            gruppo_servizio=Gruppo.objects.get(codice="E0133"),
            codice_unita="X",
            branca=BrancaUnita.ADULTI,
            funzione=FunzioneIncarico.CAPO_GRUPPO,
            origine=OrigineIncarico.MANUALE,
        )
        utente = self._attiva(segreteria, email, monkeypatch)
        assert [t for t, _ in _tipi(utente)] == attesi

    def test_dubbio_nessun_collegamento(self):
        crea_capo("1", "Luca", email="casa@example.it")
        crea_capo("2", "Anna", "F", email="casa@example.it")
        assert collega_da_account(persona("casa@example.it")) is None


class TestDaiAccesso:
    def test_crea_l_account_e_invita(self, nomina, segreteria):
        fatta = nomina(crea_incarico(), crea_capo("1", "Luca", email="luca@example.it"))
        assert nomine.dai_accesso(richiesta(segreteria), fatta) is True
        utente = Utente.objects.get(email="luca@example.it")
        assert not utente.has_usable_password()
        assert utente.codice_socio == "1"
        assert _tipi(utente) == [("IABZ", "EG")]
        assert mail.outbox[-1].to == ["luca@example.it"]

    def test_account_gia_attivo_si_collega_senza_invito(self, nomina, segreteria):
        fatta = nomina(crea_incarico(), crea_capo("1", "Luca", email="luca@example.it"))
        persona("luca@example.it")
        assert nomine.dai_accesso(richiesta(segreteria), fatta) is False
        assert not InvitoAttivazione.objects.exists()

    @pytest.mark.parametrize("email", ["", "attesa@example.it", "casa@example.it"])
    def test_casi_che_non_creano_nulla(self, nomina, segreteria, email):
        persona("attesa@example.it", stato=StatoUtente.IN_ATTESA)
        persona("casa@example.it")
        crea_capo("2", "Anna", "F", email="casa@example.it")
        fatta = nomina(crea_incarico(), crea_capo("1", "Luca", email=email))
        prima = Utente.objects.count()
        with pytest.raises(ValidationError):
            nomine.dai_accesso(richiesta(segreteria), fatta)
        assert Utente.objects.count() == prima
        assert not InvitoAttivazione.objects.exists()

    def test_invito_non_partito_l_account_resta(self, nomina, segreteria, monkeypatch):
        fatta = nomina(crea_incarico(), crea_capo("1", "Luca", email="luca@example.it"))

        def guasto(**kwargs):
            raise OSError

        monkeypatch.setattr(nomine, "crea_invito", guasto)
        with pytest.raises(nomine.InvitoNonInviato):
            nomine.dai_accesso(richiesta(segreteria), fatta)
        assert Utente.objects.filter(email="luca@example.it").exists()


def test_cg_di_zona_segue_la_scadenza_di_un_rdz_a_mano(segreteria):
    """Prima il CG di E9001 restava attivo dopo la scadenza dell'RdZ."""
    utente = persona("rdz@campania.agesci.it")
    fine = timezone.localdate() + datetime.timedelta(days=10)
    crea_ruolo_esplicito(
        utente_assegnante=segreteria,
        utente_destinatario=utente,
        tipo=Ruolo.Tipo.RDZ,
        data_fine=fine,
    )
    assert ruoli_effettivi(utente, alla_data=fine + datetime.timedelta(days=1)) == []
