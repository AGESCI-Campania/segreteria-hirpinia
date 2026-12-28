"""Copia degli appuntamenti sul calendario Google della Zona (D-72), in sola
scrittura: Google non modifica mai la piattaforma. Stesso schema di
`note_spese/drive.py`: niente SDK, `google-auth` e `requests` importati solo
dentro le funzioni (extra opzionale `calendar`).

Sul calendario vanno solo titolo, orario e luogo. Le riunioni di Comitato e
Comitato Allargato non ci vanno: in piattaforma le vede solo chi ne fa parte, il
calendario Google invece è letto da chiunque ne abbia l'accesso."""

from __future__ import annotations

import datetime
import json
import logging
import threading
from functools import partial
from typing import TYPE_CHECKING
from urllib.parse import quote

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import close_old_connections, transaction
from django.utils import timezone

from .calendario import titolo_pubblico
from .models import RISERVATI, Appuntamento

if TYPE_CHECKING:
    from requests import Response

logger = logging.getLogger(__name__)

CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar.events"
CALENDAR_URL = "https://www.googleapis.com/calendar/v3/calendars"
TEMPO_MASSIMO = 20


def configurato() -> bool:
    return bool(settings.CALENDAR_ID)


def _service_account() -> dict:
    if settings.CALENDAR_SERVICE_ACCOUNT_JSON:
        try:
            return json.loads(settings.CALENDAR_SERVICE_ACCOUNT_JSON)
        except json.JSONDecodeError as exc:
            # `from None`: l'errore originale contiene il testo della chiave.
            raise ImproperlyConfigured(
                f"CALENDAR_SERVICE_ACCOUNT_JSON non è un JSON valido (posizione {exc.pos})."
            ) from None
    if settings.CALENDAR_SERVICE_ACCOUNT_FILE:
        with open(settings.CALENDAR_SERVICE_ACCOUNT_FILE) as file:
            return json.load(file)
    raise ImproperlyConfigured(
        "Serve CALENDAR_SERVICE_ACCOUNT_JSON o CALENDAR_SERVICE_ACCOUNT_FILE per Google Calendar."
    )


def _token() -> str:
    from google.auth.transport.requests import Request
    from google.oauth2 import service_account

    credenziali = service_account.Credentials.from_service_account_info(
        _service_account(), scopes=[CALENDAR_SCOPE]
    )
    credenziali.refresh(Request())
    if not credenziali.token:
        raise ImproperlyConfigured("Impossibile ottenere un token di accesso a Google Calendar.")
    return credenziali.token


def _id_evento(a: Appuntamento) -> str:
    """Sempre lo stesso per un appuntamento, così un secondo tentativo non crea
    un doppione. Google ammette solo lettere da a a v e cifre."""
    return f"appuntamento{a.pk}"


def _corpo(a: Appuntamento) -> dict:
    if a.giornata_intera:
        fine = a.ultimo_giorno + datetime.timedelta(days=1)
        orari = {"start": {"date": f"{a.giorno}"}, "end": {"date": f"{fine}"}}
    else:
        orari = {
            "start": {"dateTime": timezone.localtime(a.inizio).isoformat()},
            "end": {"dateTime": timezone.localtime(a.fine).isoformat()},
        }
    return {
        "id": _id_evento(a),
        "status": "confirmed",
        "summary": titolo_pubblico(a),
        "location": a.dove,
        **orari,
    }


def _scrivi(a: Appuntamento, token: str) -> None:
    import requests

    eventi = f"{CALENDAR_URL}/{quote(settings.CALENDAR_ID, safe='')}/events"
    evento = f"{eventi}/{_id_evento(a)}"

    def chiama(metodo: str, url: str, **kwargs) -> Response:
        intestazioni = {"Authorization": f"Bearer {token}"}
        return requests.request(metodo, url, headers=intestazioni, timeout=TEMPO_MASSIMO, **kwargs)

    if a.annullata:
        risposta = chiama("DELETE", evento)
        if risposta.status_code in (404, 410):
            return
    else:
        risposta = chiama("PUT", evento, json=_corpo(a))
        if risposta.status_code == 404:
            risposta = chiama("POST", eventi, json=_corpo(a))
    risposta.raise_for_status()


def segna_da_sincronizzare(a: Appuntamento) -> None:
    """Da chiamare nella transazione che cambia l'appuntamento."""
    Appuntamento.objects.filter(pk=a.pk).update(google_da_sincronizzare=True)
    if configurato():
        transaction.on_commit(partial(_avvia, a.pk))


def _avvia(pk: int) -> None:
    if settings.EMAIL_IN_THREAD:
        threading.Thread(target=_in_thread, args=(pk,), daemon=True).start()
    else:
        sincronizza(pk)


def _in_thread(pk: int) -> None:
    close_old_connections()
    try:
        sincronizza(pk)
    except Exception:
        logger.exception("Sincronizzazione con Google Calendar non riuscita")
    finally:
        close_old_connections()


def sincronizza(solo: int | None = None) -> int:
    """Manda a Google ciò che è cambiato. Quello che non riesce resta segnato e
    lo riprende il comando orario."""
    if not configurato():
        return 0
    da_fare = Appuntamento.objects.filter(google_da_sincronizzare=True).exclude(
        organo__tipo__in=RISERVATI
    )
    if solo is not None:
        da_fare = da_fare.filter(pk=solo)
    elenco = list(da_fare.values_list("pk", flat=True))
    if not elenco:
        return 0
    try:
        token = _token()
    except Exception:
        logger.exception("Accesso a Google Calendar non riuscito")
        return 0
    fatti = 0
    for pk in elenco:
        with transaction.atomic():
            a = (
                da_fare.select_for_update(of=("self",), skip_locked=True)
                .select_related("organo")
                .filter(pk=pk)
                .first()
            )
            if a is None:
                continue
            try:
                _scrivi(a, token)
            except Exception:
                logger.exception("Appuntamento %s non copiato su Google Calendar", pk)
                continue
            Appuntamento.objects.filter(pk=pk).update(google_da_sincronizzare=False)
            fatti += 1
    return fatti
