"""Calendari in formato iCal, ciascuno da un proprio link personale (D-72): Zona,
Comitato e Comitato Allargato. Sono pagine senza login: nei calendari esterni escono
solo titolo, orario e luogo."""

from __future__ import annotations

import datetime
import hashlib
import secrets
from urllib.parse import quote

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import QuerySet
from django.urls import reverse
from django.utils import timezone

from apps.accounts.audit import vieta_in_impersonificazione
from apps.accounts.models import StatoUtente, Utente

from .models import RISERVATI, Appuntamento, StatoAppuntamento, TipoCalendario, TokenCalendario
from .permessi import accede_al_modulo, organi_visibili
from .riunioni import appuntamenti_visibili

GIORNI_PASSATI = 365


def _hash(token: str) -> str:
    # Il token è casuale, di 256 bit: un hash veloce basta.
    return hashlib.sha256(token.encode()).hexdigest()


@vieta_in_impersonificazione("link_calendario")
def crea_link(request, calendario: TipoCalendario) -> str:
    """Il link da mostrare subito e mai più. Resterebbe valido anche finita
    un'impersonificazione: per questo lì non si crea."""
    token = crea_token(request.user, calendario)
    return f"{settings.SITE_URL}{reverse('pattuglie:ical', args=[token])}"


def link_iphone(link: str) -> str:
    """Lo stesso indirizzo: lo schema `webcal` fa aprire l'app Calendario."""
    return f"webcal://{link.split('://', 1)[1]}"


def link_google(link: str) -> str:
    return f"https://calendar.google.com/calendar/r?cid={quote(link_iphone(link), safe='')}"


def calendari_visibili(utente: Utente) -> list[TipoCalendario]:
    """Quello di Zona c'è per tutti; gli altri per chi vede l'organo."""
    riservati = set(
        organi_visibili(utente).filter(tipo__in=RISERVATI).values_list("tipo", flat=True)
    )
    return [t for t in TipoCalendario if t == TipoCalendario.ZONA or t.value in riservati]


@transaction.atomic
def crea_token(utente: Utente, calendario: TipoCalendario) -> str:
    """Il precedente dello stesso calendario non vale più; gli altri restano."""
    if calendario not in calendari_visibili(utente):
        raise PermissionDenied("Calendario non disponibile.")
    revoca_token(utente, calendario)
    token = secrets.token_urlsafe(32)
    TokenCalendario.objects.create(utente=utente, calendario=calendario, token_hash=_hash(token))
    return token


def _validi(utente: Utente) -> QuerySet[TokenCalendario]:
    return TokenCalendario.objects.filter(utente=utente, revocato_il__isnull=True)


def revoca_token(utente: Utente, calendario: TipoCalendario) -> None:
    for token in _validi(utente).filter(calendario=calendario):
        token.revocato_il = timezone.now()
        token.save(update_fields=["revocato_il"])


def token_validi(utente: Utente) -> dict[str, TokenCalendario]:
    return {t.calendario: t for t in _validi(utente)}


def trova_token(token: str) -> TokenCalendario | None:
    """I permessi si rileggono a ogni richiesta. Chi non accede più al modulo non trova
    nulla; chi non vede più l'organo riceve un calendario vuoto (`ical_per()`), così il
    telefono toglie gli appuntamenti che aveva già scaricato."""
    trovato = (
        TokenCalendario.objects.filter(token_hash=_hash(token), revocato_il__isnull=True)
        .select_related("utente")
        .first()
    )
    if trovato is None:
        return None
    utente = trovato.utente
    attivo = utente.is_active and utente.stato == StatoUtente.ATTIVO
    return trovato if attivo and accede_al_modulo(utente) else None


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


def _appuntamenti(utente: Utente, calendario: TipoCalendario) -> QuerySet[Appuntamento]:
    """Ogni appuntamento sta in un solo calendario."""
    visibili = appuntamenti_visibili(utente)
    if calendario == TipoCalendario.ZONA:
        return visibili.exclude(organo__tipo__in=RISERVATI)
    return visibili.filter(organo__tipo=calendario)


def ical_per(utente: Utente, calendario: TipoCalendario) -> str:
    """Gli appuntamenti del calendario visibili all'utente, dall'ultimo anno in poi.
    Quelli annullati non ci sono: i calendari li tolgono al primo aggiornamento."""
    adesso = timezone.now()
    righe = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//AGESCI Zona Hirpinia//Segreteria Hirpinia//IT",
        "CALSCALE:GREGORIAN",
        f"X-WR-CALNAME:{calendario.label}",
    ]
    for a in (
        _appuntamenti(utente, calendario)
        .exclude(stato=StatoAppuntamento.ANNULLATA)
        .filter(fine__gte=adesso - datetime.timedelta(days=GIORNI_PASSATI))
    ):
        righe += _evento(a, adesso)
    righe.append("END:VCALENDAR")
    return "\r\n".join(_riga(r) for r in righe) + "\r\n"
