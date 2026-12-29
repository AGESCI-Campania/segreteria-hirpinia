"""Un Google finto con gli stessi metodi di `google_gruppi.ClientGruppi`: gruppi,
membri, impostazioni, alias di Gmail, guasti a comando e un diario delle chiamate."""

from __future__ import annotations

import itertools
from collections.abc import Callable
from typing import Any

from apps.pattuglie.google_gruppi import (
    MEMBER,
    GiaMembro,
    Gruppo,
    GruppoSparito,
    IndirizzoOccupato,
    IndirizzoRifiutato,
    Membro,
)

SCRITTURE = {"crea", "imposta", "aggiungi", "modifica", "togli"}


def _canonico(indirizzo: str) -> str:
    """Le grafie che Google considera la stessa casella Gmail."""
    nome, _, dominio = indirizzo.partition("@")
    if dominio == "gmail.example.org":
        nome = nome.split("+")[0].replace(".", "")
    return f"{nome}@{dominio}"


class GoogleInMemoria:
    def __init__(self) -> None:
        self._id = itertools.count(1)
        self.elenco: dict[str, Gruppo] = {}
        self.iscritti: dict[str, dict[str, Membro]] = {}
        self.valori: dict[str, dict[str, str]] = {}
        self.persone: set[str] = set()  # indirizzi di utenti del dominio
        self.rifiutati: set[str] = set()
        self.diario: list[tuple[Any, ...]] = []
        # Nome del metodo → errore da sollevare, o funzione chiamata prima.
        self.guasti: dict[str, Exception | Callable[..., None]] = {}

    def __call__(self, dominio: str, attese=()) -> GoogleInMemoria:
        """Si mette al posto della classe `ClientGruppi`."""
        return self

    def _registra(self, metodo: str, *dati: Any) -> None:
        self.diario.append((metodo, *dati))
        guasto = self.guasti.get(metodo)
        if isinstance(guasto, Exception):
            raise guasto
        if guasto is not None:
            guasto(*dati)

    # --- Per le prove ---

    @property
    def scritture(self) -> list[tuple[Any, ...]]:
        return [c for c in self.diario if c[0] in SCRITTURE]

    def membri_di(self, indirizzo: str) -> dict[str, str]:
        """Indirizzo → ruolo."""
        gruppo = next(g for g in self.elenco.values() if g.indirizzo == indirizzo)
        return {m.indirizzo: m.ruolo for m in self.iscritti[gruppo.id].values()}

    def metti(self, gruppo_id: str, indirizzo: str, ruolo: str = MEMBER) -> Membro:
        """Come se qualcuno lo aggiungesse a mano su Google."""
        membro = Membro(f"m{next(self._id)}", indirizzo, ruolo, "ALL_MAIL")
        self.iscritti[gruppo_id][membro.id] = membro
        return membro

    def esce(self, gruppo_id: str, indirizzo: str) -> None:
        del self.iscritti[gruppo_id][self._trova(gruppo_id, indirizzo).id]

    def elimina_gruppo(self, gruppo_id: str) -> None:
        self.valori.pop(self.elenco.pop(gruppo_id).indirizzo)
        self.iscritti.pop(gruppo_id)

    def _trova(self, gruppo_id: str, chiave: str) -> Membro:
        if gruppo_id not in self.iscritti:
            raise GruppoSparito
        for m in self.iscritti[gruppo_id].values():
            if chiave == m.id or _canonico(chiave) == _canonico(m.indirizzo):
                return m
        raise IndirizzoRifiutato("Google non accetta l'indirizzo.")

    # --- Gli stessi metodi del client ---

    def gruppi(self) -> list[Gruppo]:
        self._registra("gruppi")
        return list(self.elenco.values())

    def cerca(self, chiave: str, *, nuovo: bool = False) -> tuple[Gruppo | None, bool]:
        self._registra("cerca", chiave)
        for gruppo in self.elenco.values():
            if chiave in (gruppo.id, gruppo.indirizzo):
                return gruppo, True
        return None, chiave not in self.persone

    def crea(self, indirizzo: str, nome: str, descrizione: str) -> Gruppo:
        self._registra("crea", indirizzo)
        if indirizzo in self.persone | {g.indirizzo for g in self.elenco.values()}:
            raise IndirizzoOccupato
        gruppo = Gruppo(f"g{next(self._id)}", indirizzo, descrizione)
        self.elenco[gruppo.id] = gruppo
        self.iscritti[gruppo.id] = {}
        self.valori[indirizzo] = {"whoCanJoin": "ANYONE_CAN_JOIN", "replyTo": "REPLY_TO_IGNORE"}
        return gruppo

    def impostazioni(self, indirizzo: str) -> dict[str, str]:
        self._registra("impostazioni", indirizzo)
        return dict(self.valori[indirizzo])

    def imposta(self, indirizzo: str, valori: dict[str, str], *, nuovo: bool = False) -> None:
        self._registra("imposta", indirizzo, valori)
        self.valori[indirizzo].update(valori)

    def membri(self, gruppo_id: str) -> list[Membro]:
        self._registra("membri", gruppo_id)
        if gruppo_id not in self.iscritti:
            raise GruppoSparito
        # Come Google: nell'elenco la consegna non c'è.
        return [Membro(m.id, m.indirizzo, m.ruolo) for m in self.iscritti[gruppo_id].values()]

    def membro(self, gruppo_id: str, chiave: str) -> Membro:
        self._registra("membro", chiave)
        return self._trova(gruppo_id, chiave)

    def aggiungi(
        self, gruppo_id: str, indirizzo: str, ruolo: str, consegna: str, *, nuovo: bool = False
    ) -> Membro:
        self._registra("aggiungi", indirizzo, ruolo, consegna)
        if indirizzo in self.rifiutati:
            raise IndirizzoRifiutato("Google non accetta l'indirizzo.")
        try:
            self._trova(gruppo_id, indirizzo)
        except IndirizzoRifiutato:
            membro = Membro(f"m{next(self._id)}", indirizzo, ruolo, consegna)
            self.iscritti[gruppo_id][membro.id] = membro
            # Come Google: di un indirizzo esterno al dominio non dice l'id.
            dominio = self.elenco[gruppo_id].indirizzo.partition("@")[2]
            interno = indirizzo.endswith(f"@{dominio}")
            return membro if interno else Membro("", indirizzo, ruolo, consegna)
        raise GiaMembro("È già nel gruppo.")

    def modifica(self, gruppo_id: str, membro: Membro, ruolo: str, consegna: str) -> Membro:
        self._registra("modifica", membro.indirizzo, ruolo, consegna)
        attuale = self._trova(gruppo_id, membro.id)
        nuovo = Membro(attuale.id, attuale.indirizzo, ruolo, consegna)
        self.iscritti[gruppo_id][nuovo.id] = nuovo
        return nuovo

    def togli(self, gruppo_id: str, membro_id: str) -> None:
        membro = self.iscritti[gruppo_id].pop(membro_id, None)
        self._registra("togli", membro.indirizzo if membro else membro_id)

    def controlla(self) -> list[str]:
        self._registra("controlla")
        return []
