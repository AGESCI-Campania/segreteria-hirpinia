"""Permessi del modulo Pattuglie e Consiglio di Zona (D-72). Riusa
`apps.accounts.permessi.ruoli_effettivi()`: nessuna query diretta su `Ruolo`."""

from __future__ import annotations

from apps.accounts.models import Ruolo, Utente
from apps.accounts.permessi import ruoli_effettivi
from apps.anagrafica.models import Capo

RUOLI_GESTIONE_ORGANIGRAMMA = frozenset({Ruolo.Tipo.ADMIN, Ruolo.Tipo.SEGRETERIA, Ruolo.Tipo.RDZ})


def puo_gestire_organigramma(utente: Utente) -> bool:
    """Solo ruoli diretti, mai per delega: una nomina assegna un ruolo, quindi
    vale la stessa regola di `accounts.ruoli.crea_ruolo_esplicito()`."""
    if utente.is_superuser:
        return True
    return any(
        r.tipo in RUOLI_GESTIONE_ORGANIGRAMMA for r in ruoli_effettivi(utente) if not r.is_delega
    )


def puo_vedere_organigramma(utente: Utente) -> bool:
    """Chiunque abbia un ruolo in piattaforma e ogni capo con il suo account.
    Livello Fo.Ca. e motivi restano ai gestori."""
    return (
        utente.is_superuser
        or bool(ruoli_effettivi(utente))
        or Capo.objects.filter(utente=utente, attivo=True).exists()
    )
