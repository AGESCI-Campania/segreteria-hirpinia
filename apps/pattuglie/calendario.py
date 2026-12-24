"""Calendario in formato iCal, da un link personale (D-72). È una pagina senza
login: nei calendari esterni escono solo titolo, orario e luogo."""

from __future__ import annotations

import datetime
import hashlib
import secrets

from django.conf import settings
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from apps.accounts.audit import vieta_in_impersonificazione
from apps.accounts.models import StatoUtente, Utente

from .models import Appuntamento, StatoAppuntamento, TokenCalendario
from .permessi import accede_al_modulo
from .riunioni import appuntamenti_visibili

GIORNI_PASSATI = 365


def _hash(token: str) -> str:
    # Il token è casuale, di 256 bit: un hash veloce basta.
    return hashlib.sha256(token.encode()).hexdigest()


@vieta_in_impersonificazione("link_calendario")
def crea_link(request) -> str:
    """Il link da mostrare subito e mai più. Resterebbe valido anche finita
    un'impersonificazione: per questo lì non si crea."""
    token = crea_token(request.user)
    return f"{settings.SITE_URL}{reverse('pattuglie:ical', args=[token])}"


@transaction.atomic
def crea_token(utente: Utente) -> str:
    """Il precedente non vale più."""
    revoca_token(utente)
    token = secrets.token_urlsafe(32)
    TokenCalendario.objects.create(utente=utente, token_hash=_hash(token))
    return token


def revoca_token(utente: Utente) -> None:
    for token in TokenCalendario.objects.filter(utente=utente, revocato_il__isnull=True):
        token.revocato_il = timezone.now()
        token.save(update_fields=["revocato_il"])


def token_valido(utente: Utente) -> TokenCalendario | None:
    return TokenCalendario.objects.filter(utente=utente, revocato_il__isnull=True).first()


def utente_del_token(token: str) -> Utente | None:
    """I permessi si rileggono a ogni richiesta: chi li perde non vede più nulla."""
    trovato = (
        TokenCalendario.objects.filter(token_hash=_hash(token), revocato_il__isnull=True)
        .select_related("utente")
        .first()
    )
    if trovato is None:
        return None
    utente = trovato.utente
    attivo = utente.is_active and utente.stato == StatoUtente.ATTIVO
    return utente if attivo and accede_al_modulo(utente) else None


# --- iCal ------------------------------------------------------------------


def _testo(valore: str) -> str:
    valore = valore.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
    return valore.replace("\r\n", "\\n").replace("\n", "\\n").replace("\r", "")


def _riga(testo: str) -> str:
    """Al massimo 75 byte per riga, senza spezzare un carattere (RFC 5545)."""
    parti: list[str] = []
    corrente = ""
    for carattere in testo:
        limite = 75 if not parti else 74
        if len((corrente + carattere).encode()) > limite:
            parti.append(corrente)
            corrente = ""
        corrente += carattere
    parti.append(corrente)
    return "\r\n ".join(parti)


def _utc(istante: datetime.datetime) -> str:
    return f"{istante.astimezone(datetime.UTC):%Y%m%dT%H%M%SZ}"


def titolo_pubblico(a: Appuntamento) -> str:
    return f"{a.organo.nome}: {a.titolo}"


def _evento(a: Appuntamento, adesso: datetime.datetime) -> list[str]:
    if a.giornata_intera:
        # La fine è il primo giorno in cui l'evento non c'è più.
        fine = a.ultimo_giorno + datetime.timedelta(days=1)
        orari = [f"DTSTART;VALUE=DATE:{a.giorno:%Y%m%d}", f"DTEND;VALUE=DATE:{fine:%Y%m%d}"]
    else:
        orari = [f"DTSTART:{_utc(a.inizio)}", f"DTEND:{_utc(a.fine)}"]
    return [
        "BEGIN:VEVENT",
        f"UID:appuntamento-{a.pk}@segreteriahirpinia",
        f"DTSTAMP:{_utc(adesso)}",
        *orari,
        f"SUMMARY:{_testo(titolo_pubblico(a))}",
        *([f"LOCATION:{_testo(a.dove)}"] if a.dove else []),
        "END:VEVENT",
    ]


def ical_per(utente: Utente) -> str:
    """Gli appuntamenti visibili all'utente, dall'ultimo anno in poi. Quelli
    annullati non ci sono: i calendari li tolgono al primo aggiornamento."""
    adesso = timezone.now()
    righe = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//AGESCI Zona Hirpinia//Segreteria Hirpinia//IT",
        "CALSCALE:GREGORIAN",
        "X-WR-CALNAME:Zona Hirpinia",
    ]
    for a in (
        appuntamenti_visibili(utente)
        .exclude(stato=StatoAppuntamento.ANNULLATA)
        .filter(fine__gte=adesso - datetime.timedelta(days=GIORNI_PASSATI))
    ):
        righe += _evento(a, adesso)
    righe.append("END:VCALENDAR")
    return "\r\n".join(_riga(r) for r in righe) + "\r\n"
