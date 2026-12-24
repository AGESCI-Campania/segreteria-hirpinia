"""Registrazione di un capo con email e codice socio (D-72): se corrispondono
all'anagrafica parte l'invito di D-20, che verifica l'indirizzo con un codice
monouso. La risposta è sempre la stessa, e non deve rivelare nemmeno con i tempi
se un indirizzo o un codice esistono: per questo l'invio avviene in un thread."""

from __future__ import annotations

import datetime
import logging
import threading
from typing import TYPE_CHECKING

from django.conf import settings
from django.db import close_old_connections
from django.utils import timezone

from .inviti import crea_invito, richiedi_recupero, verifica_template_invito
from .models import InvitoAttivazione, StatoInvito, StatoUtente, Utente

if TYPE_CHECKING:
    from apps.anagrafica.models import Capo

logger = logging.getLogger(__name__)

# Richieste ripetute per lo stesso indirizzo non inondano la casella.
ATTESA_FRA_INVITI = datetime.timedelta(minutes=10)


def puo_registrarsi(capo: Capo) -> bool:
    """L'indirizzo deve essere solo suo: uno di famiglia non dice chi si sta
    registrando. Un account già attivo ha il recupero della password; uno
    sospeso non si riattiva da qui."""
    from apps.anagrafica.models import Capo

    if not capo.email or not capo.attivo or capo.utente_id:
        return False
    if Capo.objects.filter(email__iexact=capo.email, attivo=True).count() != 1:
        return False
    esistente = Utente.objects.filter(email__iexact=capo.email).first()
    return esistente is None or esistente.stato == StatoUtente.IN_ATTESA


def richiedi(email: str, codice_socio: str) -> None:
    """Solleva `ValidationError` solo se il template dell'invito è incompleto, ed
    è uguale per tutti."""
    verifica_template_invito()
    if settings.EMAIL_IN_THREAD:
        threading.Thread(target=_in_thread, args=(email, codice_socio), daemon=True).start()
    else:
        _elabora(email, codice_socio)


def _in_thread(email: str, codice_socio: str) -> None:
    close_old_connections()
    try:
        _elabora(email, codice_socio)
    except Exception:
        # Senza indirizzo né codice socio.
        logger.exception("Registrazione di un capo non riuscita")
    finally:
        close_old_connections()


def _elabora(email: str, codice_socio: str) -> None:
    from apps.anagrafica.models import Capo

    capo = Capo.objects.filter(pk=codice_socio, email__iexact=email, attivo=True).first()
    if capo is None or not puo_registrarsi(capo):
        return
    invito = (
        InvitoAttivazione.objects.filter(
            email__iexact=email, stato__in=[StatoInvito.INVIATO, StatoInvito.SCADUTO]
        )
        .order_by("-id")
        .first()
    )
    if invito is not None:
        if invito.inviato_il and invito.inviato_il > timezone.now() - ATTESA_FRA_INVITI:
            return
        if invito.gruppo_id or invito.ruolo_proposto or invito.delega_pendente_id:
            # Un invito della Zona vale di più: si rimanda quello, con il suo ruolo.
            richiedi_recupero(email)
            return
    crea_invito(email=capo.email, creato_da=None)
