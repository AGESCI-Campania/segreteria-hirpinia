"""Sincronizzazione dei ruoli derivati: `CG` dall'incarico di capogruppo
(D-30), `CG` di `E9001` dal ruolo `RDZ` (D-35), ruoli di Zona dalle nomine
nell'organigramma (D-72). Vive in `accounts` e non
in `anagrafica` per evitare un import circolare: `apps.anagrafica.importazione*`
importa già `apps.accounts.models`, e queste funzioni devono poter chiamare
`revoca_deleghe_di_ruolo` (in `apps/accounts/deleghe.py`). `sincronizza_ruoli_cg`
è disaccoppiata da `Capo`: opera solo su `Utente`, il chiamante in `anagrafica`
risolve `capo.utente` prima di chiamarla."""

from __future__ import annotations

import datetime
from collections.abc import Callable, Iterable, Mapping
from typing import NamedTuple

from django.db import transaction
from django.utils import timezone

from apps.organizzazione.models import Gruppo

from .deleghe import revoca_deleghe_di_ruolo
from .models import Delega, Ruolo, Utente

# Ruoli che una nomina nell'organigramma può assegnare (D-72): mai ADMIN,
# SEGRETERIA o CG. Nessun'altra regola crea ruoli DERIVATO di questi tipi.
TIPI_RUOLO_DA_NOMINA = frozenset(
    {
        Ruolo.Tipo.RDZ,
        Ruolo.Tipo.AEZ,
        Ruolo.Tipo.MCZ,
        Ruolo.Tipo.CGZ,
        Ruolo.Tipo.IABZ,
        Ruolo.Tipo.ISZ,
    }
)


class ChiaveRuolo(NamedTuple):
    tipo: str
    branca: str = ""
    settore: str = ""


class Periodo(NamedTuple):
    inizio: datetime.date
    fine: datetime.date | None  # None = senza scadenza


def unisci_periodi(periodi: Iterable[Periodo]) -> list[Periodo]:
    """Periodi in ordine, uniti se si sovrappongono o si toccano: due incarichi
    di seguito con lo stesso ruolo sono un ruolo solo, senza interruzioni."""
    uniti: list[Periodo] = []
    for p in sorted(periodi, key=lambda p: p.inizio):
        if uniti:
            ultimo = uniti[-1]
            if ultimo.fine is None:
                break
            if p.inizio <= ultimo.fine + datetime.timedelta(days=1):
                fine = None if p.fine is None else max(p.fine, ultimo.fine)
                uniti[-1] = Periodo(ultimo.inizio, fine)
                continue
        uniti.append(p)
    return uniti


def _chiudi(ruolo: Ruolo, oggi: datetime.date) -> None:
    ruolo.attivo = False
    ruolo.data_fine = min(oggi, ruolo.data_fine or oggi)
    ruolo.save(update_fields=["attivo", "data_fine"])
    revoca_deleghe_di_ruolo(ruolo)


@transaction.atomic
def chiudi_tutti_i_ruoli(utente: Utente) -> None:
    """Il titolare è uscito dalla Zona (D-75): si chiudono tutti i ruoli, anche
    quelli assegnati a mano, con le deleghe date e ricevute."""
    oggi = timezone.localdate()
    for ruolo in Ruolo.objects.filter(utente=utente, attivo=True):
        _chiudi(ruolo, oggi)
    Delega.objects.filter(delegato=utente, attiva=True).update(attiva=False)


def _allinea_periodi(
    ruoli: Iterable[Ruolo],
    periodi: Iterable[Periodo],
    nuovo: Callable[[datetime.date, datetime.date | None], Ruolo],
) -> None:
    """Porta `ruoli` (attivi, tutti dello stesso tipo e perimetro) a coincidere
    con `periodi`, non ancora finiti: uno in corso al massimo, gli altri futuri.
    Un ruolo futuro ha già la sua `data_inizio` e fino ad allora non conta
    (`permessi.ruoli_effettivi()`): nessun processo deve attivarlo quel giorno."""
    oggi = timezone.localdate()
    da_chiudere = list(ruoli)
    for periodo in unisci_periodi(periodi):
        inizio = max(periodo.inizio, oggi)
        ruolo = next(
            (r for r in da_chiudere if not r.is_scaduto and max(r.data_inizio, oggi) == inizio),
            None,
        )
        if ruolo is None:
            ruolo = nuovo(inizio, periodo.fine)
            ruolo.full_clean()
            ruolo.save()
            continue
        da_chiudere.remove(ruolo)
        if ruolo.data_fine != periodo.fine:
            ruolo.data_fine = periodo.fine
            ruolo.save(update_fields=["data_fine"])
    for ruolo in da_chiudere:
        _chiudi(ruolo, oggi)


@transaction.atomic
def sincronizza_ruoli_cg(
    *, utente: Utente | None, gruppi_capogruppo: frozenset[str], assegnato_da: Utente | None = None
) -> None:
    """Allinea i Ruolo(tipo=CG, origine=DERIVATO) di `utente` all'insieme
    corrente di gruppi in cui il capo collegato è CAPO_GRUPPO. Se `utente` è
    None non c'è nulla da aprire/chiudere (D-30: "la sincronizzazione agisce
    sul Ruolo solo se il capo ha un account collegato"). Un capo può avere
    incarichi CAPO_GRUPPO attivi in più gruppi di servizio contemporaneamente:
    `gruppi_capogruppo` è un insieme, non una coppia vecchio/nuovo gruppo."""
    if utente is None:
        return

    oggi = timezone.localdate()

    ruoli_cg_attivi = list(
        Ruolo.objects.filter(
            utente=utente, tipo=Ruolo.Tipo.CG, origine=Ruolo.Origine.DERIVATO, attivo=True
        )
    )
    gruppi_con_ruolo = {r.gruppo_id for r in ruoli_cg_attivi}

    for ruolo in ruoli_cg_attivi:
        if ruolo.gruppo_id not in gruppi_capogruppo:
            _chiudi(ruolo, oggi)

    for gruppo_codice in gruppi_capogruppo - gruppi_con_ruolo:
        ruolo = Ruolo(
            utente=utente,
            tipo=Ruolo.Tipo.CG,
            gruppo_id=gruppo_codice,
            attivo=True,
            data_inizio=oggi,
            origine=Ruolo.Origine.DERIVATO,
            assegnato_da=assegnato_da,
        )
        # D-04: con un'email personale il CG da incarico non si apre. Non è un
        # errore: non deve interrompere un import né l'attivazione dell'account.
        if not ruolo.email_su_dominio_ammesso():
            continue
        ruolo.full_clean()
        ruolo.save()


@transaction.atomic
def sincronizza_cg_comitato_zona(*, utente: Utente) -> None:
    """Allinea il Ruolo(tipo=CG, gruppo=E9001, origine=DERIVATO) di `utente`
    al possesso di un ruolo RDZ attivo **diretto** (D-35, corregge D-33): un
    RDZ per delega non fa nascere un CG derivato, coerente con
    `_e_admin_diretto()` in `permessi.py` per lo stesso genere di distinzione.
    E9001 non è un gruppo reale (D-35): questo CG derivato può coesistere con
    l'eventuale CG (derivato o amministrativo) dell'utente sul proprio gruppo
    di censimento, è l'unica eccezione al vincolo "un solo gruppo reale".
    Inizia e scade con l'RDZ che lo genera: un RDZ da nomina ha sempre una
    scadenza e può iniziare più avanti."""
    e9001 = Gruppo.objects.filter(is_comitato_zona=True).first()
    if e9001 is None:
        return

    rdz = Ruolo.objects.filter(utente=utente, tipo=Ruolo.Tipo.RDZ, attivo=True)
    _allinea_periodi(
        Ruolo.objects.filter(
            utente=utente,
            tipo=Ruolo.Tipo.CG,
            gruppo=e9001,
            origine=Ruolo.Origine.DERIVATO,
            attivo=True,
        ),
        [Periodo(r.data_inizio, r.data_fine) for r in rdz if not r.is_scaduto],
        lambda inizio, fine: Ruolo(
            utente=utente,
            tipo=Ruolo.Tipo.CG,
            gruppo=e9001,
            attivo=True,
            data_inizio=inizio,
            data_fine=fine,
            origine=Ruolo.Origine.DERIVATO,
        ),
    )


@transaction.atomic
def sincronizza_ruoli_nomina(
    *,
    utente: Utente,
    attesi: Mapping[ChiaveRuolo, list[Periodo]],
    assegnato_da: Utente | None = None,
) -> None:
    """Allinea i ruoli DERIVATO di Zona di `utente` alle sue nomine in corso e a
    quelle già preparate (D-72): `attesi` associa a ogni ruolo i periodi degli
    incarichi. Apre, aggiorna la scadenza e chiude con cascata sulle deleghe
    (D-26). Non tocca mai i ruoli assegnati a mano, nemmeno se identici:
    revocarne uno non deve togliere l'altro."""
    esistenti: dict[ChiaveRuolo, list[Ruolo]] = {}
    for ruolo in Ruolo.objects.filter(
        utente=utente,
        tipo__in=TIPI_RUOLO_DA_NOMINA,
        origine=Ruolo.Origine.DERIVATO,
        attivo=True,
    ):
        chiave = ChiaveRuolo(ruolo.tipo, ruolo.branca, ruolo.settore)
        esistenti.setdefault(chiave, []).append(ruolo)

    for chiave in esistenti.keys() | attesi.keys():
        if chiave.tipo not in TIPI_RUOLO_DA_NOMINA:
            raise ValueError(f"{chiave.tipo}: non assegnabile da una nomina.")

        def nuovo(inizio, fine, chiave=chiave) -> Ruolo:
            return Ruolo(
                utente=utente,
                tipo=chiave.tipo,
                branca=chiave.branca,
                settore=chiave.settore,
                attivo=True,
                data_inizio=inizio,
                data_fine=fine,
                origine=Ruolo.Origine.DERIVATO,
                assegnato_da=assegnato_da,
            )

        _allinea_periodi(esistenti.get(chiave, []), attesi.get(chiave, []), nuovo)

    sincronizza_cg_comitato_zona(utente=utente)
