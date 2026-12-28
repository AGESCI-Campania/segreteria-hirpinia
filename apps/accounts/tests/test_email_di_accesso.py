"""Le email di allauth si presentano come «Segreteria Hirpinia», mai con l'host."""

import re
from pathlib import Path

import allauth
import pytest
from allauth.account.adapter import get_adapter
from allauth.account.models import EmailAddress
from allauth.core import context
from allauth.mfa.models import Authenticator
from allauth.mfa.totp.internal import auth
from django.core import mail
from django.urls import reverse

from apps.accounts.models import StatoUtente, Utente

pytestmark = pytest.mark.django_db

HOST = "catello.example.org"
INTESTAZIONI = {"host": HOST}
MODELLI = Path(allauth.__file__).parent / "templates"
PREFISSI = sorted(
    str(f.relative_to(MODELLI)).removesuffix("_subject.txt")
    for app in ("account", "mfa")
    for f in (MODELLI / app / "email").glob("*_subject.txt")
)


@pytest.fixture(autouse=True)
def host(settings):
    settings.ALLOWED_HOSTS = [HOST]


@pytest.fixture
def ada() -> Utente:
    utente = Utente.objects.create_user(
        username="ada", email="ada@example.org", password="Segretissima!123"
    )
    utente.stato = StatoUtente.ATTIVO
    utente.save()
    EmailAddress.objects.create(user=utente, email=utente.email, primary=True, verified=True)
    return utente


def controlla(messaggio) -> str:
    """Saluto, chiusura e oggetto; restituisce il corpo senza i link."""
    assert messaggio.subject.startswith("[Segreteria Hirpinia] ")
    corpo = messaggio.body.strip()
    assert corpo.startswith("Ciao da Segreteria Hirpinia!\n")
    assert corpo.endswith("\nGrazie per aver usato Segreteria Hirpinia!")
    senza_link = re.sub(r"https?://\S+", "", corpo)
    assert HOST not in messaggio.subject + senza_link
    assert "example.com" not in messaggio.subject + senza_link
    return corpo


def test_recupero_password(client, ada):
    client.post(reverse("account_reset_password"), {"email": ada.email}, headers=INTESTAZIONI)
    (messaggio,) = mail.outbox
    (link,) = re.findall(r"https?://\S+", controlla(messaggio))
    assert link.startswith(f"http://{HOST}/accounts/password/reset/key/")
    assert client.get(link, headers=INTESTAZIONI, follow=True).status_code == 200


def test_conferma_dell_indirizzo(client):
    dati = {"email": "nuova@example.org"}
    dati |= dict.fromkeys(("password1", "password2"), "Segretissima!123")
    client.post(reverse("account_signup"), dati, headers=INTESTAZIONI)
    (messaggio,) = mail.outbox
    corpo = controlla(messaggio)
    assert "registrare un account su Segreteria Hirpinia." in corpo
    (link,) = re.findall(r"https?://\S+", corpo)
    assert link.startswith(f"http://{HOST}/accounts/confirm-email/")
    client.post(link, headers=INTESTAZIONI)
    assert EmailAddress.objects.get(email="nuova@example.org").verified


@pytest.mark.django_db(transaction=True)  # l'invio parte al commit, dentro la richiesta
def test_notifica_mfa(client, ada, settings):
    """Dall'attivazione vera del secondo fattore. Oggi la piattaforma tiene spente
    queste notifiche: il testo è già giusto se un giorno si accendono."""
    settings.ACCOUNT_EMAIL_NOTIFICATIONS = True
    client.force_login(ada)
    password = {"password": "Segretissima!123"}
    client.post(reverse("account_reauthenticate"), password, headers=INTESTAZIONI)
    url = reverse("mfa_activate_totp")
    segreto = client.get(url, headers=INTESTAZIONI).context["form"].secret
    contatore = next(auth.yield_hotp_counters_from_time())
    codice = auth.format_hotp_value(auth.hotp_value(segreto, contatore))
    client.post(url, {"code": codice}, headers=INTESTAZIONI)
    assert Authenticator.objects.filter(user=ada, type="totp").exists()
    assert mail.outbox
    for messaggio in mail.outbox:
        controlla(messaggio)


@pytest.mark.parametrize("prefisso", PREFISSI)
def test_ogni_email_di_allauth(client, prefisso, ada):
    """Anche quelle aggiunte da una versione futura."""
    richiesta = client.get(reverse("account_login"), headers=INTESTAZIONI).wsgi_request
    with context.request_context(richiesta):
        get_adapter().send_mail(prefisso, ada.email, {"user": ada, "code": "123456"})
    controlla(mail.outbox[0])
