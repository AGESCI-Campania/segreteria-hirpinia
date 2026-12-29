"""Gruppi di Google Workspace (D-74): solo le chiamate HTTP, senza regole. Chi ne
fa parte e quando scrivere lo decide `mailing_list.py`.

Due servizi con un solo token: Admin SDK Directory (gruppi e membri) e Groups
Settings (impostazioni). Niente SDK: `google-auth` e `requests` si importano solo
dentro le funzioni, dall'extra opzionale `calendar`.

I messaggi di `ErroreGoogle` li legge l'utente e finiscono negli esiti: mai
indirizzi, token, URL o risposte di Google. Le eccezioni di `requests` contengono
l'URL, quindi l'indirizzo: si fermano tutte qui."""

from __future__ import annotations

import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

from django.core.exceptions import ImproperlyConfigured

from . import google_credenziali

if TYPE_CHECKING:
    from requests import Response

AMBITI = (
    "https://www.googleapis.com/auth/admin.directory.group",
    "https://www.googleapis.com/auth/apps.groups.settings",
)
GRUPPI_URL = "https://admin.googleapis.com/admin/directory/v1/groups"
IMPOSTAZIONI_URL = "https://www.googleapis.com/groups/v1/groups"
DIRECTORY = "Admin SDK API"
SETTINGS = "Groups Settings API"
TEMPO_MASSIMO = 20
ATTESE = (1, 2, 4, 8)
# Nelle pagine non si può far aspettare: un solo nuovo tentativo.
ATTESE_BREVI = (1,)

OWNER, MANAGER, MEMBER = "OWNER", "MANAGER", "MEMBER"
CONSEGNA_TUTTO, CONSEGNA_NESSUNA = "ALL_MAIL", "NONE"

_CREDENZIALI = "Google non accetta le credenziali: controlla la chiave dell'account di servizio."
_NON_RISPONDE = (
    "Google non risponde o ha ricevuto troppe richieste: la piattaforma riproverà da sola."
)


class ErroreGoogle(Exception):
    """Il messaggio è per l'utente."""


class IndirizzoOccupato(ErroreGoogle):
    def __init__(self) -> None:
        super().__init__("L'indirizzo è già usato su Google: scegline un altro.")


class GruppoSparito(ErroreGoogle):
    def __init__(self) -> None:
        super().__init__(
            "Il gruppo non c'è più su Google e non viene ricreato da solo. Se va rifatto, "
            "spegni la lista e riaccendila."
        )


class GiaMembro(ErroreGoogle):
    pass


class IndirizzoRifiutato(ErroreGoogle):
    pass


@dataclass(frozen=True)
class Gruppo:
    id: str
    indirizzo: str
    descrizione: str = ""


@dataclass(frozen=True)
class Membro:
    id: str
    indirizzo: str
    ruolo: str
    # Google la restituisce solo leggendo un membro alla volta, non nell'elenco.
    consegna: str = ""


def configurato() -> bool:
    return google_credenziali.chiave_presente("GRUPPI")


def _gruppo(dati: dict) -> Gruppo:
    return Gruppo(dati["id"], dati["email"].lower(), dati.get("description", ""))


def _membro(dati: dict) -> Membro:
    """Aggiungendo un indirizzo esterno al dominio Google non restituisce l'id: resta
    vuoto e lo si legge dopo dall'elenco (`mailing_list._Aggiornamento._rileggi()`)."""
    return Membro(
        dati.get("id", ""),
        dati.get("email", "").lower(),
        dati.get("role", MEMBER),
        dati.get("delivery_settings", ""),
    )


def _motivi(risposta: Response) -> str:
    """Codici e testo dell'errore, solo per riconoscerlo: mai da mostrare."""
    try:
        errore = risposta.json()["error"]
        voci = [errore.get("message", ""), errore.get("status", "")]
        for elenco in (errore.get("errors"), errore.get("details")):
            voci += [voce.get("reason", "") for voce in elenco or []]
    except Exception:
        return ""
    return " ".join(str(v) for v in voci).lower()


def _di_quota(risposta: Response) -> bool:
    if risposta.status_code != 403:
        return False
    motivi = _motivi(risposta)
    return "quota" in motivi or "ratelimit" in motivi


def _api_spenta(risposta: Response) -> bool:
    if risposta.status_code != 403:
        return False
    motivi = _motivi(risposta)
    return "accessnotconfigured" in motivi or "service_disabled" in motivi


class ClientGruppi:
    """Uno per esecuzione: il token si chiede alla prima chiamata e non si salva."""

    def __init__(self, dominio: str, attese: Sequence[float] = ATTESE) -> None:
        self.dominio = dominio
        self.attese = attese
        self._token = ""

    # --- Trasporto ---

    def _chiedi_token(self) -> str:
        try:
            from google.auth.exceptions import GoogleAuthError, TransportError
        except ImportError:
            raise ErroreGoogle(
                "Sul server mancano le librerie di Google: si installano con "
                "CALENDAR_EXTRA=calendar."
            ) from None
        messaggio = _NON_RISPONDE
        for attesa in (*self.attese, None):
            try:
                return google_credenziali.token("GRUPPI", "i gruppi Google", AMBITI)
            except TransportError:
                if attesa is not None:
                    time.sleep(attesa)
            except GoogleAuthError, ImproperlyConfigured, OSError, ValueError, KeyError:
                messaggio = _CREDENZIALI
                break
        raise ErroreGoogle(messaggio)

    def _chiama(self, metodo: str, url: str, *, nuovo: bool = False, **kwargs: Any) -> Response:
        """La risposta, dopo i nuovi tentativi. A chi chiama restano gli errori che
        dipendono dalla richiesta (400, 403, 404, 409, 412). Con `nuovo` si riprova
        anche il 404: un gruppo appena creato non è subito visibile ovunque."""
        import requests

        rinnovato = False
        attese = iter(self.attese)
        while True:
            if not self._token:
                self._token = self._chiedi_token()
            risposta = None
            try:
                risposta = requests.request(
                    metodo,
                    url,
                    headers={"Authorization": f"Bearer {self._token}"},
                    timeout=TEMPO_MASSIMO,
                    **kwargs,
                )
            except requests.RequestException:
                pass
            if risposta is not None:
                stato = risposta.status_code
                if stato == 401:
                    if rinnovato:
                        raise ErroreGoogle(_CREDENZIALI)
                    rinnovato, self._token = True, ""
                    continue
                if _api_spenta(risposta):
                    nome = SETTINGS if url.startswith(IMPOSTAZIONI_URL) else DIRECTORY
                    raise ErroreGoogle(f"Nel progetto Google Cloud va attivata «{nome}».")
                da_ripetere = stato == 429 or stato >= 500 or _di_quota(risposta)
                if not da_ripetere and not (nuovo and stato == 404):
                    return risposta
            attesa = next(attese, None)
            if attesa is None:
                if risposta is not None and risposta.status_code == 404:
                    return risposta
                raise ErroreGoogle(_NON_RISPONDE)
            time.sleep(attesa)

    @staticmethod
    def _verifica(risposta: Response) -> None:
        stato = risposta.status_code
        if stato == 403:
            raise ErroreGoogle(
                "L'account di servizio non può gestire i gruppi: serve il ruolo «Groups "
                "Admin». Se è stato assegnato da poco, possono servire fino a 24 ore."
            )
        if stato >= 400:
            raise ErroreGoogle(f"Google ha rifiutato la richiesta (errore {stato}).")

    # --- Gruppi ---

    @staticmethod
    def _url(*parti: str) -> str:
        return "/".join([GRUPPI_URL, *(quote(p, safe="") for p in parti)])

    def _pagine(self, url: str, campo: str, **filtri: Any) -> Iterator[dict]:
        """Tutte le voci di un elenco, pagina per pagina."""
        params: dict[str, Any] = {"maxResults": 200, **filtri}
        while True:
            risposta = self._chiama("GET", url, params=params)
            self._verifica(risposta)
            dati = risposta.json()
            yield from dati.get(campo, [])
            if not dati.get("nextPageToken"):
                return
            params["pageToken"] = dati["nextPageToken"]

    def gruppi(self) -> list[Gruppo]:
        """Quelli del dominio. Con `domain`, mai con `customer`, che a un account di
        servizio risponde 404."""
        return [_gruppo(g) for g in self._pagine(GRUPPI_URL, "groups", domain=self.dominio)]

    def cerca(self, chiave: str, *, nuovo: bool = False) -> tuple[Gruppo | None, bool]:
        """Il gruppo con quell'indirizzo o id, e se la risposta è certa. Un 403 può
        voler dire «non esiste» o «è di una persona»: decide l'elenco del dominio,
        che senza permesso fallisce a sua volta."""
        risposta = self._chiama("GET", self._url(chiave), nuovo=nuovo)
        if risposta.status_code == 404:
            return None, True
        if risposta.status_code == 403:
            trovati = [g for g in self.gruppi() if chiave in (g.id, g.indirizzo)]
            return (trovati[0], True) if trovati else (None, False)
        self._verifica(risposta)
        return _gruppo(risposta.json()), True

    def crea(self, indirizzo: str, nome: str, descrizione: str) -> Gruppo:
        corpo = {"email": indirizzo, "name": nome, "description": descrizione}
        risposta = self._chiama("POST", GRUPPI_URL, json=corpo)
        if risposta.status_code == 409:
            raise IndirizzoOccupato
        self._verifica(risposta)
        return _gruppo(risposta.json())

    # --- Impostazioni ---

    def _url_impostazioni(self, indirizzo: str) -> str:
        return f"{IMPOSTAZIONI_URL}/{quote(indirizzo, safe='')}"

    def impostazioni(self, indirizzo: str) -> dict[str, str]:
        risposta = self._chiama("GET", self._url_impostazioni(indirizzo), params={"alt": "json"})
        self._verifica(risposta)
        return risposta.json()

    def imposta(self, indirizzo: str, valori: dict[str, str], *, nuovo: bool = False) -> None:
        """Solo i campi indicati: gli altri restano come sono."""
        risposta = self._chiama(
            "PATCH",
            self._url_impostazioni(indirizzo),
            params={"alt": "json"},
            json=valori,
            nuovo=nuovo,
        )
        self._verifica(risposta)

    # --- Membri ---

    def membri(self, gruppo_id: str) -> list[Membro]:
        return [_membro(m) for m in self._pagine(self._url(gruppo_id, "members"), "members")]

    def _esito_membro(self, gruppo_id: str, risposta: Response) -> Membro:
        stato = risposta.status_code
        if stato == 404 and self.cerca(gruppo_id)[0] is None:
            raise GruppoSparito
        if stato in (400, 404, 412):
            raise IndirizzoRifiutato("Google non accetta l'indirizzo.")
        self._verifica(risposta)
        return _membro(risposta.json())

    def membro(self, gruppo_id: str, chiave: str) -> Membro:
        """Per indirizzo o id: Google riconosce anche le altre grafie di un Gmail."""
        risposta = self._chiama("GET", self._url(gruppo_id, "members", chiave))
        return self._esito_membro(gruppo_id, risposta)

    def aggiungi(
        self, gruppo_id: str, indirizzo: str, ruolo: str, consegna: str, *, nuovo: bool = False
    ) -> Membro:
        corpo = {"email": indirizzo, "role": ruolo, "delivery_settings": consegna}
        url = self._url(gruppo_id, "members")
        risposta = self._chiama("POST", url, json=corpo, nuovo=nuovo)
        if risposta.status_code == 409:
            raise GiaMembro("È già nel gruppo.")
        return self._esito_membro(gruppo_id, risposta)

    def modifica(self, gruppo_id: str, membro: Membro, ruolo: str, consegna: str) -> Membro:
        """L'indirizzo resta nella grafia che ha su Google."""
        corpo = {"email": membro.indirizzo, "role": ruolo, "delivery_settings": consegna}
        url = self._url(gruppo_id, "members", membro.id)
        return self._esito_membro(gruppo_id, self._chiama("PUT", url, json=corpo))

    def togli(self, gruppo_id: str, membro_id: str) -> None:
        risposta = self._chiama("DELETE", self._url(gruppo_id, "members", membro_id))
        if risposta.status_code != 404:
            self._verifica(risposta)

    # --- Verifica del collegamento ---

    def controlla(self) -> list[str]:
        """Che cosa manca, in sola lettura. Vuoto se funziona tutto."""
        problemi: list[str] = []
        gruppi: list[Gruppo] = []
        try:
            gruppi = self.gruppi()
        except ErroreGoogle as errore:
            problemi.append(str(errore))
            if not self._token:
                return problemi  # senza token anche il secondo controllo fallirebbe
        # Senza un gruppo da leggere basta che l'API risponda, anche con un rifiuto.
        indirizzo = gruppi[0].indirizzo if gruppi else f"verifica-collegamento@{self.dominio}"
        try:
            url = self._url_impostazioni(indirizzo)
            risposta = self._chiama("GET", url, params={"alt": "json"})
            if gruppi:
                self._verifica(risposta)
        except ErroreGoogle as errore:
            if str(errore) not in problemi:
                problemi.append(str(errore))
        return problemi
