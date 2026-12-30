"""Interruttore del modulo (D-72): spento di default, si accende in Impostazioni.

Da spento il modulo non esiste per nessuno: pagine e link iCal rispondono 404
(`middleware.py`), spariscono menu, registrazione con codice socio e testi delle
email, il comando periodico non fa nulla, le composizioni non si aggiornano e i
ruoli da nomina si chiudono, perché nessuno potrebbe più cessare la nomina che li
apre. I dati restano tutti: riaccendendolo, composizioni e ruoli si riallineano."""

from __future__ import annotations

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.accounts.audit import vieta_in_impersonificazione
from apps.accounts.models import Ruolo
from apps.accounts.permessi import con_ruolo_in_uso
from apps.accounts.ruoli_derivati import TIPI_RUOLO_DA_NOMINA
from apps.core.models import ImpostazioniPiattaforma


def attivo() -> bool:
    """Senza `corrente()`, che scriverebbe la riga a ogni richiesta."""
    return ImpostazioniPiattaforma.objects.filter(pk=1, modulo_pattuglie_attivo=True).exists()


def persone_con_ruolo_da_nomina() -> int:
    """Quante persone perdono il Ruolo in Zona spegnendo il modulo."""
    return (
        Ruolo.objects.filter(
            tipo__in=TIPI_RUOLO_DA_NOMINA, origine=Ruolo.Origine.DERIVATO, attivo=True
        )
        .values("utente")
        .distinct()
        .count()
    )


@vieta_in_impersonificazione("attivazione_modulo")
@transaction.atomic
def imposta(request, *, acceso: bool) -> None:
    """Unico punto che cambia l'interruttore. Precluso in impersonificazione
    come le nomine: apre e chiude ruoli. Chi ha solo un ruolo da nomina non può
    spegnerlo: resterebbe fuori e non potrebbe riaccenderlo."""
    from .composizione import ricalcola_tutto
    from .organigramma import assicura_incarichi_fissi_in_corso
    from .permessi import puo_gestire_organigramma
    from .ruoli import allinea_tutti

    if not puo_gestire_organigramma(request.user):
        raise PermissionDenied("Solo Segreteria, RdZ e amministratori accendono il modulo.")
    impostazioni = ImpostazioniPiattaforma.corrente()
    impostazioni.modulo_pattuglie_attivo = acceso
    impostazioni.save(update_fields=["modulo_pattuglie_attivo"])
    assicura_incarichi_fissi_in_corso()
    ricalcola_tutto()
    allinea_tutti()
    # Con uno qualsiasi dei suoi ruoli (D-73): chi ha anche la Segreteria può
    # riaccenderlo passando a quella.
    if not puo_gestire_organigramma(con_ruolo_in_uso(request.user, None)):
        raise ValidationError(
            "Il tuo ruolo viene da una nomina del modulo Organi di Zona: spegnendolo perderesti "
            "l'accesso a questa pagina. Chiedi alla Segreteria."
        )
