"""Chi ha più ruoli opera con uno solo alla volta (D-73): elenco delle scelte,
ordine, scelta predefinita, lettura e scrittura in sessione.

In sessione sta solo la chiave della scelta, verificata a ogni richiesta contro i
ruoli attuali. L'effetto sui permessi è tutto in `permessi.ruoli_effettivi()`."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from django.contrib import messages
from django.contrib.auth.signals import user_logged_in
from django.dispatch import receiver
from django.http import HttpRequest

from .models import Ruolo, Utente
from .permessi import RuoloEffettivo, con_ruolo_in_uso, ha_rdz_diretto, tutti_i_ruoli

CHIAVE_SESSIONE = "ruolo_in_uso"

# Dal più ampio: decisione di Andrea.
ORDINE = (
    Ruolo.Tipo.ADMIN,
    Ruolo.Tipo.SEGRETERIA,
    Ruolo.Tipo.RDZ,
    Ruolo.Tipo.AEZ,
    Ruolo.Tipo.MCZ,
    Ruolo.Tipo.CGZ,
    Ruolo.Tipo.IABZ,
    Ruolo.Tipo.ISZ,
    Ruolo.Tipo.CG,
)

# Pagine senza login: i permessi non servono, quindi nessuna query e nessun
# ruolo. `/voto/gestione/` è invece del banco e dei gestori.
PERCORSI_PUBBLICI = ("/voto/", "/organi-di-zona/ical/")
PERCORSI_VOTO_CON_LOGIN = "/voto/gestione/"
NESSUN_RUOLO = ""


@dataclass(frozen=True)
class Scelta:
    chiave: str
    etichetta: str


class SceltaNonValida(LookupError):
    """La chiave non corrisponde a un ruolo attuale dell'utente."""


def _etichetta(ruolo: RuoloEffettivo) -> str:
    nome = str(Ruolo.Tipo(ruolo.tipo).label)
    if ruolo.gruppo is not None:
        nome += f" — {ruolo.gruppo.nome}"
    elif ruolo.branca:
        nome += f" — {Ruolo.Branca(ruolo.branca).label}"
    elif ruolo.settore:
        nome += f" — {ruolo.settore}"
    return f"{nome} (per delega)" if ruolo.is_delega else nome


def scelte(utente: Utente) -> list[Scelta]:
    """Dalla più ampia; a parità di tipo il ruolo diretto precede la delega. Il CG
    di E9001 che segue l'RdZ diretto non è una scelta: vale insieme a quello. Un
    superutente senza un proprio ruolo ADMIN non ha scelte: resta come prima."""
    ruoli = tutti_i_ruoli(utente)
    if utente.is_superuser and not any(
        r.tipo == Ruolo.Tipo.ADMIN and not r.is_delega for r in ruoli
    ):
        return []
    if ha_rdz_diretto(ruoli):
        ruoli = [r for r in ruoli if not r.segue_rdz]
    ruoli.sort(key=lambda r: (ORDINE.index(Ruolo.Tipo(r.tipo)), r.is_delega, _etichetta(r)))
    return list(dict.fromkeys(Scelta(r.chiave, _etichetta(r)) for r in ruoli))


def _senza_login(percorso: str) -> bool:
    return percorso.startswith(PERCORSI_PUBBLICI) and not percorso.startswith(
        PERCORSI_VOTO_CON_LOGIN
    )


def applica(request: HttpRequest) -> None:
    """Il ruolo scelto se è ancora valido, altrimenti il più ampio. Non scrive in
    sessione. `request.scelte_ruolo` serve solo a mostrare menu e avvisi, mai a
    decidere un permesso."""
    # `request.user` è un SimpleLazyObject: assegnare l'attributo lo mette
    # sull'utente vero, che django-hijack poi copia.
    utente = request.user
    assert isinstance(utente, Utente)
    if _senza_login(request.path):
        utente.ruolo_in_uso = NESSUN_RUOLO
        return
    elenco = scelte(utente)
    chiavi = [s.chiave for s in elenco]
    scelta = request.session.get(CHIAVE_SESSIONE)
    decaduta = scelta is not None and scelta not in chiavi
    if scelta not in chiavi:
        scelta = chiavi[0] if chiavi else None
    utente.ruolo_in_uso = scelta
    request.scelte_ruolo = elenco  # type: ignore[attr-defined]
    request.ruolo_decaduto = decaduta  # type: ignore[attr-defined]


def scelta_in_uso(request: HttpRequest) -> Scelta | None:
    in_uso = getattr(request.user, "ruolo_in_uso", None)
    return next((s for s in getattr(request, "scelte_ruolo", []) if s.chiave == in_uso), None)


def altre_scelte(request: HttpRequest) -> list[Scelta]:
    """I ruoli a cui si può passare: vuoto per chi ne ha uno solo."""
    in_uso = getattr(request.user, "ruolo_in_uso", None)
    return [s for s in getattr(request, "scelte_ruolo", []) if s.chiave != in_uso]


def altre_scelte_che(request: HttpRequest, puo: Callable[[Utente], bool]) -> list[Scelta]:
    """Fra gli altri ruoli, quelli con cui `puo` sarebbe vero: per l'avviso «passa
    a un altro ruolo»."""
    utente = request.user
    assert isinstance(utente, Utente)
    return [s for s in altre_scelte(request) if puo(con_ruolo_in_uso(utente, s.chiave))]


def cambia(request: HttpRequest, chiave: str) -> Scelta:
    utente = request.user
    assert isinstance(utente, Utente)
    scelta = next((s for s in scelte(utente) if s.chiave == chiave), None)
    if scelta is None:
        raise SceltaNonValida
    request.session[CHIAVE_SESSIONE] = chiave
    utente.ruolo_in_uso = chiave
    return scelta


def avvisa_se_decaduto(request: HttpRequest) -> None:
    if not getattr(request, "ruolo_decaduto", False):
        return
    request.session.pop(CHIAVE_SESSIONE, None)
    testo = "Il ruolo che avevi scelto non è più disponibile."
    attuale = scelta_in_uso(request)
    if attuale is not None:
        testo += f" Ora operi come {attuale.etichetta}."
    messages.warning(request, testo)


@receiver(user_logged_in)
def riparti_dal_piu_ampio(sender, *, request, **kwargs) -> None:
    """A ogni accesso, anche rifatto nella stessa sessione. Un cambio di utente
    (impersonificazione compresa, all'inizio e alla fine) svuota già la sessione."""
    request.session.pop(CHIAVE_SESSIONE, None)
