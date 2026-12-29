"""Email al gruppo per i documenti richiesti e per il respingimento: a chi arrivano,
quando partono, che cosa succede se non possono partire."""

import datetime

import pytest
from django.core import mail
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Ruolo, StatoUtente, Utente
from apps.contributi.avvisi_email import destinatari
from apps.contributi.models import Campagna, Partecipazione, StatoPartecipazione
from apps.contributi.valutazione import respingi_partecipazione, richiedi_documenti
from apps.core.models import CodiceTemplateEmail, TemplateEmail
from apps.organizzazione.gruppi import disattiva_gruppo
from apps.organizzazione.models import anno_scout_corrente


def _pagina(nome: str, p: Partecipazione) -> str:
    return reverse(f"contributi:partecipazione_{nome}", args=[p.campagna_id, p.pk])


def _stato(p: Partecipazione) -> str:
    return Partecipazione.objects.get(pk=p.pk).stato


class TestDestinatari:
    def test_chi_ha_inserito_e_capogruppo_senza_doppioni(self, scena):
        assert destinatari(scena.partecipazione) == [scena.cg.email]
        scena.partecipazione.inserita_da = scena.segreteria
        assert destinatari(scena.partecipazione) == [scena.segreteria.email, scena.cg.email]

    def test_due_account_con_la_stessa_email(self, scena):
        altro = scena.crea_utente("cg2", Ruolo.Tipo.CG, scena.gruppo)
        Utente.objects.filter(pk=altro.pk).update(email=scena.cg.email.upper())
        assert len(destinatari(scena.partecipazione)) == 1

    @pytest.mark.parametrize("campi", [{"is_active": False}, {"stato": StatoUtente.SOSPESO}])
    def test_account_non_attivo_escluso(self, scena, campi):
        Utente.objects.filter(pk=scena.cg.pk).update(**campi)
        assert destinatari(Partecipazione.objects.get(pk=scena.partecipazione.pk)) == []

    def test_capogruppo_cessato_escluso(self, scena):
        ieri = timezone.localdate() - datetime.timedelta(days=1)
        Ruolo.objects.filter(utente=scena.cg).update(data_inizio=ieri, data_fine=ieri)
        scena.partecipazione.inserita_da = None
        assert destinatari(scena.partecipazione) == []


class TestInvio:
    def test_documenti_richiesti(self, scena, client, django_capture_on_commit_callbacks):
        client.force_login(scena.mcz)
        with django_capture_on_commit_callbacks(execute=True):
            risposta = client.post(
                _pagina("richiedi_documenti", scena.partecipazione),
                {"motivo": "Manca l'attestato del campo."},
                follow=True,
            )
        assert "non è partita" not in risposta.text
        (messaggio,) = mail.outbox
        assert messaggio.to == [scena.cg.email]
        assert "Manca l'attestato del campo." in messaggio.body
        assert _pagina("allegato_carica", scena.partecipazione) in messaggio.body

    def test_respinta(self, scena, django_capture_on_commit_callbacks):
        with django_capture_on_commit_callbacks(execute=True):
            respingi_partecipazione(
                utente=scena.mcz,
                partecipazione=scena.partecipazione,
                motivazione="Campo non riconosciuto.",
            )
            assert mail.outbox == []  # solo dopo il commit
        (messaggio,) = mail.outbox
        assert "Campo non riconosciuto." in messaggio.body

    @pytest.mark.parametrize(
        ("pagina", "dati"),
        [("richiedi_documenti", {"motivo": "Attestato"}), ("respingi", {"motivazione": "No"})],
    )
    def test_nessun_destinatario_la_pagina_lo_dice(
        self, scena, client, pagina, dati, django_capture_on_commit_callbacks
    ):
        Utente.objects.filter(pk=scena.cg.pk).update(stato=StatoUtente.SOSPESO)
        client.force_login(scena.mcz)
        with django_capture_on_commit_callbacks(execute=True):
            risposta = client.post(_pagina(pagina, scena.partecipazione), dati, follow=True)
        assert "non è partita" in risposta.text
        assert mail.outbox == []
        assert _stato(scena.partecipazione) != StatoPartecipazione.INSERITA

    def test_un_errore_d_invio_non_annulla(
        self, scena, monkeypatch, django_capture_on_commit_callbacks
    ):
        def rotto(**kwargs):
            raise RuntimeError("posta ferma")

        monkeypatch.setattr("apps.contributi.avvisi_email.invia_email_template", rotto)
        with django_capture_on_commit_callbacks(execute=False) as da_fare:
            respingi_partecipazione(
                utente=scena.mcz, partecipazione=scena.partecipazione, motivazione="No"
            )
        with pytest.raises(RuntimeError):
            da_fare[0]()
        assert _stato(scena.partecipazione) == StatoPartecipazione.RESPINTA

    def test_niente_email_se_il_gruppo_si_disattiva(
        self, scena, django_capture_on_commit_callbacks
    ):
        # La disattivazione vale per l'anno in corso.
        anno = anno_scout_corrente()
        Campagna.objects.filter(pk=scena.campagna.pk).update(anno=anno)
        Partecipazione.objects.filter(pk=scena.partecipazione.pk).update(
            data_inizio=datetime.date(anno, 6, 1), data_fine=datetime.date(anno, 6, 8)
        )
        with django_capture_on_commit_callbacks(execute=True):
            disattiva_gruppo(
                utente=scena.segreteria,
                gruppo=scena.gruppo,
                motivo="Gruppo chiuso",
            )
        assert _stato(scena.partecipazione) == StatoPartecipazione.RESPINTA
        assert mail.outbox == []


@pytest.mark.django_db(transaction=True)
def test_errore_d_invio_nella_pagina_vera(scena, client, monkeypatch):
    """Con il commit vero: la pagina risponde e il respingimento resta."""

    def rotto(**kwargs):
        raise RuntimeError("posta ferma")

    monkeypatch.setattr("apps.contributi.avvisi_email.invia_email_template", rotto)
    client.force_login(scena.mcz)
    risposta = client.post(_pagina("respingi", scena.partecipazione), {"motivazione": "No"})
    assert risposta.status_code == 302
    assert _stato(scena.partecipazione) == StatoPartecipazione.RESPINTA


class TestTemplate:
    @pytest.mark.parametrize("corpo", ["Servono: {{ motivo }}", "Vai a {{ link }}"])
    def test_documenti_servono_motivo_e_link(self, scena, corpo):
        TemplateEmail.objects.filter(codice=CodiceTemplateEmail.CONTRIBUTO_DOCUMENTI).update(
            corpo_testo=corpo
        )
        with pytest.raises(ValidationError):
            richiedi_documenti(
                utente=scena.mcz, partecipazione=scena.partecipazione, motivo="Attestato"
            )
        assert _stato(scena.partecipazione) == StatoPartecipazione.INSERITA

    def test_respinta_serve_la_causale(self, scena):
        TemplateEmail.objects.filter(codice=CodiceTemplateEmail.CONTRIBUTO_RESPINTA).update(
            corpo_testo="Respinta. {{ link }}"
        )
        with pytest.raises(ValidationError):
            respingi_partecipazione(
                utente=scena.mcz, partecipazione=scena.partecipazione, motivazione="No"
            )
        assert _stato(scena.partecipazione) == StatoPartecipazione.INSERITA

    @pytest.mark.parametrize(
        ("codice", "file"),
        [
            ("contributo_documenti", "documenti_richiesti.txt"),
            ("contributo_respinta", "partecipazione_respinta.txt"),
        ],
    )
    def test_la_migrazione_ha_i_testi_predefiniti(self, db, settings, codice, file):
        predefinito = settings.BASE_DIR / "templates/contributi/email" / file
        salvato = TemplateEmail.objects.get(codice=codice).corpo_testo
        assert salvato.strip() == predefinito.read_text().strip()

    def test_motivo_vuoto_rifiutato(self, scena):
        with pytest.raises(ValidationError):
            richiedi_documenti(utente=scena.mcz, partecipazione=scena.partecipazione, motivo="  ")
