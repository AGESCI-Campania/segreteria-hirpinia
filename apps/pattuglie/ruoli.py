"""Dalle nomine, in corso o già preparate, ai ruoli in piattaforma (D-72). La scrittura dei ruoli
resta in `accounts.ruoli_derivati.sincronizza_ruoli_nomina()`."""

from __future__ import annotations

from apps.accounts.models import Utente
from apps.accounts.ruoli_derivati import ChiaveRuolo, Periodo, sincronizza_ruoli_nomina
from apps.anagrafica.models import Capo

from . import modulo
from .models import IncaricoZona, NominaZona, RuoloInZona

# Solo ciò che il codice apre davvero fuori da questo modulo: da rivedere se
# cambiano gli insiemi `RUOLI_*` degli altri moduli.
ACCESSI_PER_RUOLO: dict[str, list[str]] = {
    RuoloInZona.RDZ: [
        "Gestione completa di anagrafica, gruppi, contributo Fo.Ca., note spese e assemblee.",
        "Assegnazione dei ruoli, inviti, impostazioni e modifica di questo organigramma.",
        "Gestione delle mailing list della Zona.",
        "Deve configurare il secondo fattore (app di autenticazione) per poter entrare.",
    ],
    RuoloInZona.MCZ: [
        "Consultazione delle campagne e delle richieste di contributo Fo.Ca. di tutti i gruppi.",
        "Valutazione delle partecipazioni: approvazione, respingimento e richiesta di documenti.",
    ],
    RuoloInZona.CGZ: [
        "Consultazione delle campagne e delle richieste di contributo Fo.Ca. di tutti i "
        "gruppi, senza poterle valutare.",
    ],
}


def accessi_del_ruolo(ruolo_tipo: str) -> list[str]:
    if not ruolo_tipo:
        return []
    return ACCESSI_PER_RUOLO.get(
        ruolo_tipo, ["Nessun accesso in più rispetto a questo modulo, per ora."]
    )


# Nasce dalla nomina, non da un ruolo: `permessi.gestisce_foca()` (D-76).
ACCESSI_FOCA = [
    "Elenco dei tirocinanti di tutta la Zona, con le esportazioni.",
    "Decisione su chi è in tirocinio e chi lo ha completato, e correzione del livello Fo.Ca. "
    "di chi non è ancora nella ricerca soci.",
]


def accessi_dell_incarico(incarico: IncaricoZona) -> list[str]:
    """Tutto ciò che la nomina apre, da mostrare prima di confermarla."""
    if not incarico.gestisce_foca:
        return accessi_del_ruolo(incarico.ruolo_tipo)
    return [*ACCESSI_PER_RUOLO.get(incarico.ruolo_tipo, []), *ACCESSI_FOCA]


def ruoli_attesi(capo: Capo) -> dict[ChiaveRuolo, list[Periodo]]:
    """Per ogni ruolo previsto dagli incarichi del capo, in corso o futuri, i
    loro periodi. Nessuno a modulo spento."""
    if not modulo.attivo():
        return {}
    attesi: dict[ChiaveRuolo, list[Periodo]] = {}
    for nomina in NominaZona.objects.aperte().filter(capo=capo).select_related("incarico"):
        chiave = nomina.incarico.chiave_ruolo
        if chiave is not None:
            attesi.setdefault(chiave, []).append(Periodo(nomina.data_inizio, nomina.data_fine))
    return attesi


def allinea_ruoli(capo: Capo, *, assegnato_da: Utente | None = None) -> None:
    """Senza account collegato non c'è nulla da aprire: si richiama al
    collegamento (`anagrafica.collegamento.collega_capo()`)."""
    if capo.utente is None:
        return
    sincronizza_ruoli_nomina(
        utente=capo.utente, attesi=ruoli_attesi(capo), assegnato_da=assegnato_da
    )


def allinea_tutti() -> int:
    """Chiude i ruoli delle nomine finite e recupera quelli mancanti."""
    capi = Capo.objects.filter(utente__isnull=False, nomine_zona__isnull=False).distinct()
    for capo in capi.select_related("utente"):
        allinea_ruoli(capo)
    return capi.count()
