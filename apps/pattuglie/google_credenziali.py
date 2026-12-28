"""Accesso a Google con un account di servizio: unico punto che legge le chiavi
del modulo (Calendar e gruppi). `google-auth` si importa solo dentro le funzioni
(extra opzionale `calendar`)."""

from __future__ import annotations

import json
from collections.abc import Sequence

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


def chiave_presente(prefisso: str) -> bool:
    return bool(
        getattr(settings, f"{prefisso}_SERVICE_ACCOUNT_JSON")
        or getattr(settings, f"{prefisso}_SERVICE_ACCOUNT_FILE")
    )


def chiave(prefisso: str, servizio: str) -> dict:
    """La chiave JSON da `<prefisso>_SERVICE_ACCOUNT_JSON` o `_FILE`."""
    nome = f"{prefisso}_SERVICE_ACCOUNT_JSON"
    testo = getattr(settings, nome)
    if not testo:
        nome = f"{prefisso}_SERVICE_ACCOUNT_FILE"
        percorso = getattr(settings, nome)
        if not percorso:
            raise ImproperlyConfigured(
                f"Serve {prefisso}_SERVICE_ACCOUNT_JSON o {nome} per {servizio}."
            )
        with open(percorso) as file:
            testo = file.read()
    try:
        return json.loads(testo)
    except json.JSONDecodeError as exc:
        # `from None`: l'errore originale contiene il testo della chiave.
        raise ImproperlyConfigured(f"{nome} non è un JSON valido (posizione {exc.pos}).") from None


def token(prefisso: str, servizio: str, ambiti: Sequence[str]) -> str:
    """Un token nuovo a ogni chiamata, mai salvato."""
    from google.auth.transport.requests import Request
    from google.oauth2 import service_account

    credenziali = service_account.Credentials.from_service_account_info(
        chiave(prefisso, servizio), scopes=list(ambiti)
    )
    credenziali.refresh(Request())
    if not credenziali.token:
        raise ImproperlyConfigured(f"Impossibile ottenere un token di accesso a {servizio}.")
    return credenziali.token
