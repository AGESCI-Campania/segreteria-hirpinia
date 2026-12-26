"""Registrazione con email e codice socio (D-72)."""

import datetime

import pytest
from django.contrib.messages import get_messages
from django.core import mail
from django.urls import reverse
from django.utils import timezone

from apps.accounts.inviti import crea_invito
from apps.accounts.models import InvitoAttivazione, Ruolo, StatoUtente, TipoUtente, Utente
from apps.anagrafica.models import Capo
from apps.core.models import ImpostazioniPiattaforma

pytestmark = pytest.mark.django_db
URL = reverse("accounts:registrazione_capo")


@pytest.fixture(autouse=True)
def modulo_acceso(db):
    ImpostazioniPiattaforma.objects.create(modulo_pattuglie_attivo=True)


@pytest.fixture
def capo():
    return Capo.objects.create(
        codice_socio="123456", nome="Ada", cognome="Prova", email="ada@example.org"
    )


def registra(client, email="ada@example.org", codice="123456"):
    r = client.post(URL, {"email": email, "codice_socio": codice})
    return r.status_code, r.url, [str(m) for m in get_messages(r.wsgi_request)]


def test_dai_dati_giusti_all_account_collegato(client, capo):
    registra(client, email="ADA@example.org")
    (messaggio,) = mail.outbox
    codice = InvitoAttivazione.objects.get()
    assert messaggio.to == ["ada@example.org"] and codice.creato_da is None
    otp = next(p for p in messaggio.body.split() if codice.verifica_codice(p))
    client.post(
        reverse("accounts:attiva"),
        {
            "email": "ada@example.org",
            "codice": otp,
            "password1": "una-Frase-lunga-9",
            "password2": "una-Frase-lunga-9",
        },
    )
    capo.refresh_from_db()
    assert capo.utente is not None and capo.utente.tipo == TipoUtente.PERSONA
    assert not Ruolo.objects.filter(utente=capo.utente).exists()


def test_la_risposta_e_sempre_la_stessa(client, capo):
    buona = registra(client)
    assert len(mail.outbox) == 1
    client.session.flush()
    for email, codice in (
        ("ada@example.org", "999999"),
        ("altro@example.org", "123456"),
        ("altro@example.org", "999999"),
    ):
        assert registra(type(client)(), email, codice) == buona
    assert len(mail.outbox) == 1


@pytest.mark.parametrize("caso", ["condivisa", "inattivo", "attivo", "sospeso"])
def test_casi_senza_invito(client, capo, caso):
    if caso == "condivisa":
        Capo.objects.create(codice_socio="2", nome="B", cognome="P", email="ada@example.org")
    elif caso == "inattivo":
        Capo.objects.update(attivo=False)
    else:
        Utente.objects.create(
            username="ada",
            email="ada@example.org",
            stato=StatoUtente.ATTIVO if caso == "attivo" else StatoUtente.SOSPESO,
        )
    registra(client)
    assert not mail.outbox and not InvitoAttivazione.objects.exists()


def test_richieste_ripetute(client, capo):
    registra(client)
    registra(client)
    assert len(mail.outbox) == 1
    InvitoAttivazione.objects.update(inviato_il=timezone.now() - datetime.timedelta(minutes=11))
    registra(client)
    assert len(mail.outbox) == 2


def test_un_invito_della_zona_conserva_il_ruolo(client, capo):
    crea_invito(email="ada@example.org", creato_da=None, ruolo_proposto=Ruolo.Tipo.SEGRETERIA)
    InvitoAttivazione.objects.update(inviato_il=timezone.now() - datetime.timedelta(hours=1))
    registra(client)
    ultimo = InvitoAttivazione.objects.order_by("-pk").first()
    assert ultimo.ruolo_proposto == Ruolo.Tipo.SEGRETERIA and ultimo.stato == "INVIATO"


def test_raggiungibile_dall_accesso(client):
    assert URL in client.get(reverse("account_login")).content.decode()
