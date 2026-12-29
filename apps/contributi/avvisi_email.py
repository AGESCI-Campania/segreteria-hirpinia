"""Email al gruppo sulla valutazione di una partecipazione: documenti richiesti e
respingimento. Partono dopo il commit e un errore d'invio non annulla l'azione.
Il respingimento automatico di un gruppo disattivato
(`disattivazione_gruppo.py`) non passa da qui e non avvisa nessuno."""

from __future__ import annotations

from functools import partial

from django.conf import settings
from django.db import transaction
from django.urls import reverse

from apps.accounts.models import Ruolo, StatoUtente, Utente
from apps.accounts.permessi import ruoli_effettivi
from apps.core.invio_email import invia_email_template
from apps.core.models import CodiceTemplateEmail
from apps.organizzazione.models import Gruppo

from .models import Partecipazione


def _capigruppo(gruppo: Gruppo) -> list[Utente]:
    """Chi è capogruppo adesso, con un ruolo diretto: le date del ruolo le guarda
    `ruoli_effettivi()`."""
    candidati = Utente.objects.filter(ruoli__tipo=Ruolo.Tipo.CG, ruoli__gruppo=gruppo).distinct()
    return [
        utente
        for utente in candidati.order_by("pk")
        if any(
            r.tipo == Ruolo.Tipo.CG and not r.is_delega and r.ruolo.gruppo_id == gruppo.pk
            for r in ruoli_effettivi(utente)
        )
    ]


def destinatari(partecipazione: Partecipazione) -> list[str]:
    """Chi ha inserito la partecipazione e i capigruppo del suo gruppo, solo con
    un account attivo e senza doppioni."""
    inserita_da = partecipazione.inserita_da
    utenti = ([inserita_da] if inserita_da else []) + _capigruppo(partecipazione.gruppo)
    indirizzi = {
        utente.email.lower(): utente.email
        for utente in utenti
        if utente.email and utente.is_active and utente.stato == StatoUtente.ATTIVO
    }
    return list(indirizzi.values())


def _avvisa(
    partecipazione: Partecipazione, *, codice_template: str, percorso: str, **extra: str
) -> None:
    capo = partecipazione.capo
    contesto = {
        "capo": f"{capo.nome} {capo.cognome}".strip(),
        "gruppo": partecipazione.gruppo.nome,
        "tipologia": partecipazione.tipologia.nome,
        "campagna": str(partecipazione.campagna.anno),
        "link": f"{settings.SITE_URL}{percorso}",
        **extra,
    }
    # Un messaggio per persona: nessuno vede l'indirizzo degli altri.
    for indirizzo in destinatari(partecipazione):
        transaction.on_commit(
            partial(
                invia_email_template,
                codice_template=codice_template,
                destinatari=[indirizzo],
                contesto=contesto,
            ),
            robust=True,
        )


def avvisa_documenti_richiesti(partecipazione: Partecipazione, motivo: str) -> None:
    _avvisa(
        partecipazione,
        codice_template=CodiceTemplateEmail.CONTRIBUTO_DOCUMENTI,
        percorso=reverse(
            "contributi:partecipazione_allegato_carica",
            args=[partecipazione.campagna_id, partecipazione.pk],
        ),
        motivo=motivo,
    )


def avvisa_respinta(partecipazione: Partecipazione) -> None:
    _avvisa(
        partecipazione,
        codice_template=CodiceTemplateEmail.CONTRIBUTO_RESPINTA,
        percorso=reverse("contributi:campagna_dettaglio", args=[partecipazione.campagna_id]),
        causale=partecipazione.motivazione_respingimento,
    )
