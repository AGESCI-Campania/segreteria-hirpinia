"""Un'operazione già fatta su una nota dà un messaggio, mai un errore, e due richieste
insieme non fanno due volte email e numeri."""

import datetime
import threading
from decimal import Decimal

import pytest
from allauth.mfa.models import Authenticator
from django.core import mail
from django.core.exceptions import ValidationError
from django.db import connection
from django.urls import reverse

from apps.accounts.models import Ruolo, StatoUtente, TipoUtente, Utente
from apps.anagrafica.models import Capo
from apps.note_spese.models import CategoriaSpesa, Evento, NotaSpese, RigaSpesa, StatoNota
from apps.note_spese.transizioni import approva, invia_nota, prendi_in_carico
from apps.organizzazione.models import Gruppo


def _utente(nome: str, codice_socio: str | None = None) -> Utente:
    utente = Utente.objects.create(
        username=nome,
        email=f"{nome}@campania.agesci.it",
        tipo=TipoUtente.PERSONA,
        codice_socio=codice_socio,
        stato=StatoUtente.ATTIVO,
    )
    Authenticator.objects.create(user=utente, type=Authenticator.Type.TOTP, data={"secret": "x"})
    return utente


def _crea_nota() -> NotaSpese:
    capo, _ = Capo.objects.get_or_create(
        codice_socio="123456A",
        defaults={"nome": "Mario", "cognome": "Rossi", "email": "mario@example.it"},
    )
    gruppo, _ = Gruppo.objects.get_or_create(codice="E0133", defaults={"nome": "AVELLINO 1"})
    evento, _ = Evento.objects.get_or_create(
        nome="Campo estivo", data_inizio=datetime.date(2027, 7, 1)
    )
    categoria, _ = CategoriaSpesa.objects.get_or_create(
        nome="Vitto di prova", defaults={"richiede_allegato": False}
    )
    nota = NotaSpese.objects.create(
        beneficiario=capo, gruppo_censimento=gruppo, evento=evento, incarico_altro="Cuoco"
    )
    RigaSpesa.objects.create(
        nota=nota, categoria=categoria, data=datetime.date(2027, 7, 2), importo=Decimal("20.00")
    )
    return nota


@pytest.fixture
def nota(db) -> NotaSpese:
    return _crea_nota()


@pytest.fixture
def capo_utente(nota) -> Utente:
    return _utente("mario", codice_socio="123456A")


@pytest.fixture
def segreteria(db) -> Utente:
    utente = _utente("segreteria")
    Ruolo.objects.create(utente=utente, tipo=Ruolo.Tipo.SEGRETERIA)
    return utente


def _due_volte(client, nome: str, nota: NotaSpese, dati: dict[str, str] | None = None) -> str:
    """La pagina dopo la seconda richiesta, uguale alla prima."""
    url = reverse(f"note_spese:nota_{nome}", args=[nota.pk])
    assert client.post(url, dati or {}).status_code == 302
    risposta = client.post(url, dati or {}, follow=True)
    assert risposta.status_code == 200
    return risposta.text


class TestDallePagine:
    def test_giro_completo(self, client, nota, capo_utente, segreteria):
        client.force_login(capo_utente)
        assert "è già stata inviata" in _due_volte(client, "invia", nota)
        client.force_login(segreteria)
        assert "è già in verifica" in _due_volte(client, "prendi_in_carico", nota)
        assert "è già stata approvata" in _due_volte(client, "approva", nota)
        assert len(mail.outbox) == 1
        dati = {
            "anno_liquidazione": "2027",
            "modalita_pagamento": "CONTANTI",
            "data_pagamento": "2027-10-01",
        }
        assert "è già stata liquidata" in _due_volte(client, "liquida", nota, dati)
        assert len(mail.outbox) == 2

    def test_annulla(self, client, nota, capo_utente):
        client.force_login(capo_utente)
        assert "è già stata annullata" in _due_volte(client, "annulla", nota)

    def test_respingi(self, client, nota, capo_utente, segreteria):
        prendi_in_carico(invia_nota(nota, capo_utente), segreteria)
        client.force_login(segreteria)
        assert "è già stata respinta" in _due_volte(client, "respingi", nota, {"causale": "No"})
        assert len(mail.outbox) == 1

    @pytest.mark.parametrize("nome", ["richiedi_integrazione", "richiedi_conferma"])
    def test_rilievi(self, client, nota, capo_utente, segreteria, nome):
        prendi_in_carico(invia_nota(nota, capo_utente), segreteria)
        client.force_login(segreteria)
        pagina = client.get(reverse(f"note_spese:nota_{nome}", args=[nota.pk])).text
        assert "Vitto di prova del 02/07/2027 — 20,00 €" in pagina
        dati = {"riga": str(nota.righe.get().pk), "testo": "Manca lo scontrino"}
        assert "è già stata chiesta" in _due_volte(client, nome, nota, dati)
        assert len(mail.outbox) == 1

    def test_conferme(self, client, nota, capo_utente, segreteria):
        url = reverse("note_spese:nota_dettaglio", args=[nota.pk])
        client.force_login(capo_utente)
        assert client.get(url).text.count("data-conferma=") == 2  # invia, annulla
        prendi_in_carico(invia_nota(nota, capo_utente), segreteria)
        client.force_login(segreteria)
        assert client.get(url).text.count("data-conferma=") == 1  # approva


def _insieme(*azioni) -> list:
    """Le azioni in thread diversi, partite insieme: il valore o l'errore di ognuna."""
    via = threading.Barrier(len(azioni))
    esiti: list = []

    def esegui(azione):
        try:
            via.wait(timeout=10)
            esiti.append(azione())
        except Exception as exc:  # l'errore è l'esito che il test controlla
            esiti.append(exc)
        finally:
            connection.close()

    fili = [threading.Thread(target=esegui, args=[a]) for a in azioni]
    for filo in fili:
        filo.start()
    for filo in fili:
        filo.join(timeout=20)
    return esiti


@pytest.mark.django_db(transaction=True)
def test_due_approvazioni_insieme(nota, capo_utente, segreteria):
    prendi_in_carico(invia_nota(nota, capo_utente), segreteria)
    # Ogni richiesta ha letto la nota prima dell'altra: due copie, entrambe in verifica.
    copie = [NotaSpese.objects.get(pk=nota.pk) for _ in range(2)]
    esiti = _insieme(*[lambda c=copia: approva(c, segreteria) for copia in copie])
    assert {type(e) for e in esiti} == {NotaSpese, ValidationError}, esiti
    assert len(mail.outbox) == 1
    assert NotaSpese.objects.get(pk=nota.pk).stato == StatoNota.APPROVATA


@pytest.mark.django_db(transaction=True)
def test_due_note_inviate_insieme_hanno_numeri_diversi(nota, capo_utente):
    note = [nota, _crea_nota()]
    esiti = _insieme(*[lambda n=n: invia_nota(n, capo_utente) for n in note])
    assert all(isinstance(e, NotaSpese) for e in esiti), esiti
    assert len({e.numero for e in esiti}) == 2
