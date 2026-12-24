"""Convocazione, promemoria, verbale pubblicato e comando periodico (D-72)."""

import datetime
from io import StringIO

import pytest
from django.core import mail
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Ruolo, StatoUtente
from apps.anagrafica.models import BrancaUnita, FunzioneIncarico
from apps.core.models import TemplateEmail
from apps.pattuglie import avvisi_email, composizione, documenti, presenze, riunioni, verbali
from apps.pattuglie.models import AvvisoEmail
from apps.pattuglie.verbali import ContenutoPunto

from .conftest import crea_capo, persona, richiesta
from .test_composizione import in_unita
from .test_riunioni import (  # noqa: F401  (fixture)
    DOMANI,
    alle,
    capi,
    composizione_da_ieri,
    crea_riunione,
    eg,
)
from .test_verbali import ORE

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def senza_libreoffice(monkeypatch):
    monkeypatch.setattr(documenti, "in_pdf", lambda word: b"%PDF-finto")


@pytest.fixture
def persone(capi):  # noqa: F811
    """Ada ha un account; Bea solo l'email, tutta sua; Carlo niente."""
    ada, bea = capi
    ada.email = "ada@example.org"
    ada.save()
    bea.utente.delete()
    bea.refresh_from_db()
    bea.email = "bea@example.org"
    bea.save()
    in_unita(crea_capo("3", "Carlo"), BrancaUnita.EG)
    composizione.ricalcola_tutto()
    return ada, bea


@pytest.fixture
def invia(django_capture_on_commit_callbacks):
    def _invia(azione):
        with django_capture_on_commit_callbacks(execute=True):
            return azione()

    return _invia


def a_chi() -> dict[str, mail.EmailMessage]:
    return {m.to[0]: m for m in mail.outbox}


class TestConvocazione:
    def test_un_messaggio_a_testa(self, segreteria, eg, persone, invia):  # noqa: F811
        r = crea_riunione(segreteria, eg, DOMANI, promemoria_giorni=3)
        assert invia(lambda: avvisi_email.invia_convocazione(segreteria, r)) == 2
        messaggi = a_chi()
        assert set(messaggi) == {"ada@example.org", "bea@example.org"}
        assert all(len(m.to) == 1 and not m.cc and not m.bcc for m in mail.outbox)
        ada, bea = messaggi["ada@example.org"].body, messaggi["bea@example.org"].body
        assert "1. Uno" in ada and "Sede" in ada and f"/pattuglie/calendario/{r.pk}/" in ada
        assert "codice socio" not in ada
        assert reverse("accounts:registrazione_capo") in bea and "/calendario/" not in bea
        assert avvisi_email.senza_email(r)[0].nome == "Carlo"
        assert avvisi_email.riepilogo(r)[0]["stati"]

    def test_solo_riunioni_future_e_chi_gestisce(self, segreteria, eg, persone):  # noqa: F811
        with pytest.raises(ValidationError):
            avvisi_email.invia_convocazione(segreteria, crea_riunione(segreteria, eg))
        futura = crea_riunione(segreteria, eg, DOMANI)
        with pytest.raises(PermissionDenied):
            avvisi_email.invia_convocazione(persone[0].utente, futura)

    def test_template_incompleto(self, segreteria, eg, persone):  # noqa: F811
        TemplateEmail.objects.filter(codice="pattuglie_convocazione").update(corpo_testo="Ciao")
        with pytest.raises(ValidationError, match="ordine_del_giorno"):
            avvisi_email.invia_convocazione(segreteria, crea_riunione(segreteria, eg, DOMANI))
        assert not AvvisoEmail.objects.exists()

    def test_annullata_prima_dell_invio(self, segreteria, eg, persone):  # noqa: F811
        r = crea_riunione(segreteria, eg, DOMANI)
        avvisi_email.invia_convocazione(segreteria, r)
        riunioni.annulla(segreteria, r)
        assert avvisi_email.invia_in_coda() == 0
        assert not mail.outbox
        assert not AvvisoEmail.objects.filter(stato="DA_INVIARE").exists()

    def test_un_errore_si_riprova_e_non_ferma_gli_altri(
        self, segreteria, eg, persone, monkeypatch  # noqa: F811
    ):
        r = crea_riunione(segreteria, eg, DOMANI)
        avvisi_email.invia_convocazione(segreteria, r)
        vero = avvisi_email.invia_email_template

        def guasto(**kwargs):
            if kwargs["destinatari"] == ["ada@example.org"]:
                raise OSError
            vero(**kwargs)

        monkeypatch.setattr(avvisi_email, "invia_email_template", guasto)
        assert avvisi_email.invia_in_coda() == 1
        monkeypatch.setattr(avvisi_email, "invia_email_template", vero)
        assert avvisi_email.invia_in_coda() == 1
        assert avvisi_email.invia_in_coda() == 0
        assert len(mail.outbox) == 2

    def test_dopo_cinque_errori_si_ferma(self, segreteria, eg, persone, monkeypatch):  # noqa: F811
        avvisi_email.invia_convocazione(segreteria, crea_riunione(segreteria, eg, DOMANI))

        def guasto(**kwargs):
            raise OSError

        monkeypatch.setattr(avvisi_email, "invia_email_template", guasto)
        for _ in range(6):
            avvisi_email.invia_in_coda()
        assert set(
            AvvisoEmail.objects.exclude(stato="SENZA_EMAIL").values_list("stato", "tentativi")
        ) == {("NON_INVIATO", 5)}


class TestPromemoria:
    MATTINA = alle(timezone.localdate(), 9)

    def _riunione(self, segreteria, eg, fra: int, **kwargs):  # noqa: F811
        giorno = timezone.localdate() + datetime.timedelta(days=fra)
        return crea_riunione(segreteria, eg, giorno, dalle=22, a=23, **kwargs)

    def test_una_volta_sola(self, segreteria, eg, persone, invia):  # noqa: F811
        self._riunione(segreteria, eg, 3, promemoria_giorni=3)
        assert invia(lambda: avvisi_email.invia_promemoria(self.MATTINA)) == 2
        assert invia(lambda: avvisi_email.invia_promemoria(self.MATTINA)) == 0
        assert len(mail.outbox) == 2 and "ricordiamo" in mail.outbox[0].body

    @pytest.mark.parametrize(
        ("fra", "campi", "ora"),
        [
            (4, {"promemoria_giorni": 3}, 9),
            (3, {"promemoria_giorni": None}, 9),
            (3, {"promemoria_giorni": 3}, 3),
            (3, {"promemoria_giorni": 3, "stato": "ANNULLATA"}, 9),
            (3, {"promemoria_giorni": 3, "tipo": "EVENTO"}, 9),
        ],
    )
    def test_quando_non_parte(self, segreteria, eg, persone, fra, campi, ora):  # noqa: F811
        self._riunione(segreteria, eg, fra, **campi)
        assert avvisi_email.invia_promemoria(alle(timezone.localdate(), ora)) == 0

    def test_non_segue_una_convocazione_di_oggi(self, segreteria, eg, persone):  # noqa: F811
        r = self._riunione(segreteria, eg, 2, promemoria_giorni=3)
        avvisi_email.invia_convocazione(segreteria, r)
        assert avvisi_email.invia_promemoria(self.MATTINA) == 0
        r.refresh_from_db()
        assert r.promemoria_inviato_il is not None


class TestVerbale:
    @pytest.fixture
    def bozza(self, segreteria, eg, persone):  # noqa: F811
        capogruppo = crea_capo("7", "Gina")
        capogruppo.email = "gina@example.org"
        capogruppo.save()
        in_unita(
            capogruppo, BrancaUnita.ADULTI, gruppo="E0200", funzione=FunzioneIncarico.CAPO_GRUPPO
        )
        composizione.ricalcola_tutto()
        r = crea_riunione(segreteria, eg)
        presenze.segna(segreteria, r, {"1": "P", "2": "A", "3": "P"})
        r.refresh_from_db()
        punto = r.punti.first()
        return verbali.salva_bozza(
            segreteria, r, {punto.pk: ContenutoPunto("Discusso", "", "")}, **ORE
        )

    def test_link_a_chi_ha_l_account_allegato_agli_altri(
        self, client, segreteria, bozza, django_capture_on_commit_callbacks
    ):
        client.force_login(segreteria)
        with django_capture_on_commit_callbacks(execute=True):
            client.post(
                reverse("pattuglie:verbale_pubblica", args=[bozza.appuntamento_id]),
                {"ai_componenti": "on", "ai_capigruppo": "on"},
            )
        messaggi = a_chi()
        assert set(messaggi) == {"ada@example.org", "bea@example.org", "gina@example.org"}
        assert not messaggi["ada@example.org"].attachments
        assert "/pattuglie/calendario/" in messaggi["ada@example.org"].body
        for senza_account in ("bea@example.org", "gina@example.org"):
            (allegato,) = messaggi[senza_account].attachments
            assert allegato.filename.endswith(".pdf")
            assert "in allegato" in messaggi[senza_account].body

    def test_senza_avvisi(self, client, segreteria, bozza):
        client.force_login(segreteria)
        client.post(reverse("pattuglie:verbale_pubblica", args=[bozza.appuntamento_id]))
        bozza.refresh_from_db()
        assert bozza.pubblicato and not AvvisoEmail.objects.exists()

    def test_template_incompleto_non_pubblica(self, client, segreteria, bozza):
        TemplateEmail.objects.filter(codice="pattuglie_verbale").update(corpo_testo="Ciao")
        client.force_login(segreteria)
        client.post(
            reverse("pattuglie:verbale_pubblica", args=[bozza.appuntamento_id]),
            {"ai_componenti": "on"},
        )
        bozza.refresh_from_db()
        assert not bozza.pubblicato

    def test_ritirato_prima_dell_invio(self, segreteria, bozza):
        verbali.pubblica(richiesta(segreteria), bozza)
        bozza.refresh_from_db()
        avvisi_email.invia_verbale(segreteria, bozza, ai_componenti=True, ai_capigruppo=False)
        verbali.riporta_in_bozza(richiesta(segreteria), bozza)
        assert avvisi_email.invia_in_coda() == 0 and not mail.outbox

    def test_un_account_sospeso_riceve_l_allegato(
        self, segreteria, bozza, persone, invia  # noqa: F811
    ):
        persone[0].utente.stato = StatoUtente.SOSPESO
        persone[0].utente.save()
        verbali.pubblica(richiesta(segreteria), bozza)
        bozza.refresh_from_db()
        invia(
            lambda: avvisi_email.invia_verbale(
                segreteria, bozza, ai_componenti=True, ai_capigruppo=False
            )
        )
        assert a_chi()["ada@example.org"].attachments


def test_comando_periodico(segreteria, eg, persone):  # noqa: F811
    avvisi_email.invia_convocazione(segreteria, crea_riunione(segreteria, eg, DOMANI))
    uscita = StringIO()
    call_command("pattuglie_periodico", stdout=uscita)
    assert "Email riprese: 2" in uscita.getvalue()
    assert len(mail.outbox) == 2


def test_un_passo_guasto_non_ferma_gli_altri(monkeypatch, segreteria, eg, persone):  # noqa: F811
    avvisi_email.invia_convocazione(segreteria, crea_riunione(segreteria, eg, DOMANI))

    def guasto():
        raise RuntimeError

    monkeypatch.setattr(composizione, "ricalcola_tutto", guasto)
    with pytest.raises(SystemExit):
        call_command("pattuglie_periodico", stdout=StringIO(), stderr=StringIO())
    assert len(mail.outbox) == 2


def test_ruolo_scaduto_chiuso_dal_comando(segreteria, nomina):
    from .conftest import crea_incarico

    capo = crea_capo("20", "Rita")
    capo.utente = persona("rita@example.org")
    capo.save()
    oggi = timezone.localdate()
    n = nomina(crea_incarico(), capo, data_inizio=oggi - datetime.timedelta(days=10))
    type(n).objects.filter(pk=n.pk).update(data_fine=oggi - datetime.timedelta(days=1))
    call_command("pattuglie_periodico", stdout=StringIO())
    assert not Ruolo.objects.filter(utente=capo.utente, attivo=True).exists()
