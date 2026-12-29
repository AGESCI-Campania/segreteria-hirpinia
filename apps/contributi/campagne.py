"""Apertura di una campagna (§7 passo 1). Chi imposta budget/tetto/finestra è
ristretto ai ruoli da SEGRETERIA in su, **esclusi i delegati** (D-11) — un
vincolo diverso dal solito perimetro per gruppo, quindi verificato qui nel
service layer come difesa in profondità, non solo nel mixin della view."""

from __future__ import annotations

import datetime
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.accounts.audit import vieta_in_impersonificazione
from apps.accounts.models import Ruolo, Utente
from apps.accounts.permessi import ruoli_effettivi
from apps.organizzazione.iban import valida_iban
from apps.organizzazione.models import Gruppo

from .calcolo import calcola_importi
from .models import (
    Campagna,
    ContributoPartecipazione,
    Partecipazione,
    StatoCampagna,
    StatoPartecipazione,
)

RUOLI_GESTIONE_CAMPAGNA = frozenset({Ruolo.Tipo.ADMIN, Ruolo.Tipo.SEGRETERIA, Ruolo.Tipo.RDZ})


def _verifica_ruolo_diretto_gestione_campagna(utente: Utente) -> None:
    ruoli = ruoli_effettivi(utente)
    if not any(r.tipo in RUOLI_GESTIONE_CAMPAGNA and not r.is_delega for r in ruoli):
        raise PermissionDenied(
            f"{utente}: i parametri di campagna sono riservati a "
            "Segreteria, amministratori e Responsabili di Zona, "
            "esclusi i delegati."
        )


def verifica_ruolo_gestione_campagna(utente: Utente) -> None:
    """Come `_verifica_ruolo_diretto_gestione_campagna`, ma senza escludere i
    delegati: l'esclusione (D-11) vale solo per budget/tetto/finestra, non per
    avviare la valutazione, simulare o chiudere la campagna (D-12: "Segreteria+"
    senza la clausola "esclusi i delegati")."""
    ruoli = ruoli_effettivi(utente)
    if not any(r.tipo in RUOLI_GESTIONE_CAMPAGNA for r in ruoli):
        raise PermissionDenied(
            f"{utente}: azione riservata a Segreteria, amministratori e Responsabili di Zona "
            "(anche per delega)."
        )


def blocca_campagna(campagna: Campagna) -> Campagna:
    """La campagna riletta e bloccata fino alla fine della transazione: due
    richieste insieme si mettono in fila e la seconda vede lo stato nuovo. Una
    copia nuova, non `refresh_from_db()`: con django-fsm quella sblocca per un
    momento il campo `stato` di tutti i thread del processo."""
    return Campagna.objects.select_for_update().get(pk=campagna.pk)


def _verifica_stato(campagna: Campagna, *, da: str, a: str, azione: str) -> None:
    """La transizione `da` → `a` è possibile, altrimenti un messaggio per chi
    ripete un'operazione già fatta o la fa da una pagina vecchia."""
    if campagna.stato == da:
        return
    stato = campagna.get_stato_display()
    if campagna.stato == a:
        raise ValidationError(f"Questa campagna è già {stato.lower()}.")
    raise ValidationError(f"La campagna è «{stato}»: non si può {azione}.")


def puo_gestire_campagna(utente: Utente) -> bool:
    """Versione non-raising di `verifica_ruolo_gestione_campagna`, per
    decidere in UI se mostrare le azioni di gestione campagna (avvia
    valutazione, simula, chiudi, genera bonifici, riepilogo PDF, liquida):
    l'unico punto di verità per l'autorizzazione resta la funzione raising,
    invocata dalle view/servizi target ad ogni richiesta."""
    ruoli = ruoli_effettivi(utente)
    return any(r.tipo in RUOLI_GESTIONE_CAMPAGNA for r in ruoli)


def apri_campagna(
    *,
    utente: Utente,
    anno: int,
    budget: Decimal,
    tetto_per_partecipazione: Decimal,
    data_inizio_inserimento: datetime.date,
    data_fine_inserimento: datetime.date,
) -> Campagna:
    _verifica_ruolo_diretto_gestione_campagna(utente)
    campagna = Campagna(
        anno=anno,
        budget=budget,
        tetto_per_partecipazione=tetto_per_partecipazione,
        data_inizio_inserimento=data_inizio_inserimento,
        data_fine_inserimento=data_fine_inserimento,
        creata_da=utente,
    )
    # exclude=["stato"]: FSMField(protected=True) blocca qualunque secondo
    # `setattr`, incluso quello che clean_fields() esegue per ogni campo del
    # form di validazione anche quando il valore non cambia (verificato sul
    # sorgente di django-fsm-2). `stato` non è mai un input qui (resta il
    # default APERTA), quindi escluderlo dalla validazione non perde nulla.
    campagna.full_clean(exclude=["stato"])
    campagna.save()
    return campagna


STATI_MODIFICABILI = frozenset({StatoCampagna.APERTA, StatoCampagna.IN_VALUTAZIONE})


def puo_modificare_campagna(utente: Utente, campagna: Campagna) -> bool:
    """Per mostrare «Modifica»: stessi ruoli di chi crea (mai per delega), a
    campagna non ancora chiusa. Il controllo vero è in `modifica_campagna()`."""
    try:
        _verifica_ruolo_diretto_gestione_campagna(utente)
    except PermissionDenied:
        return False
    return campagna.stato in STATI_MODIFICABILI


def anno_modificabile(campagna: Campagna) -> bool:
    """Gruppo, censimento e date delle partecipazioni dipendono dall'anno: con
    almeno una partecipazione l'anno non si cambia più."""
    return not campagna.partecipazioni.exists()


# L'azione dell'impersonificazione è quella della chiusura: l'elenco delle azioni
# precluse sta in `accounts/audit.py` e non ne ha una per la modifica.
@vieta_in_impersonificazione("campagna_chiudi")
@transaction.atomic
def modifica_campagna(
    request,
    *,
    utente: Utente,
    campagna: Campagna,
    anno: int,
    budget: Decimal,
    tetto_per_partecipazione: Decimal,
    data_inizio_inserimento: datetime.date,
    data_fine_inserimento: datetime.date,
) -> Campagna:
    """Corregge i dati finché gli importi non sono congelati: dopo la chiusura
    il riepilogo si calcola ancora da budget e tetto e non tornerebbe più con
    gli importi scritti. Prima esistono solo le simulazioni: se cambiano budget
    o tetto si cancellano, come alla riapertura, perché non valgono più."""
    _verifica_ruolo_diretto_gestione_campagna(utente)
    campagna = blocca_campagna(campagna)
    if campagna.stato not in STATI_MODIFICABILI:
        raise ValidationError(
            f"La campagna è «{campagna.get_stato_display()}»: i suoi dati non si possono "
            "più cambiare."
        )
    if anno != campagna.anno and not anno_modificabile(campagna):
        raise ValidationError(
            {"anno": "Ci sono già partecipazioni: l'anno non si può più cambiare."}
        )

    if (budget, tetto_per_partecipazione) != (campagna.budget, campagna.tetto_per_partecipazione):
        ContributoPartecipazione.objects.filter(
            partecipazione__campagna=campagna, is_simulazione=True
        ).delete()

    campagna.anno = anno
    campagna.budget = budget
    campagna.tetto_per_partecipazione = tetto_per_partecipazione
    campagna.data_inizio_inserimento = data_inizio_inserimento
    campagna.data_fine_inserimento = data_fine_inserimento
    campagna.full_clean(exclude=["stato"])
    campagna.save()
    return campagna


@transaction.atomic
def avvia_valutazione(*, utente: Utente, campagna: Campagna) -> Campagna:
    """APERTA → IN_VALUTAZIONE (D-12, §7 passo 3). Il blocco dell'inserimento
    è già garantito da `inserimento.py`/`importazione_partecipazioni.py`, che
    richiedono `stato == APERTA`: qui basta cambiare stato. Le tipologie ad
    approvazione automatica (CFM/CFA/CCG, D-11) passano subito ad APPROVATA,
    una per una così che ognuna passi da `full_clean(exclude=["stato"])`."""
    verifica_ruolo_gestione_campagna(utente)
    campagna = blocca_campagna(campagna)
    _verifica_stato(
        campagna,
        da=StatoCampagna.APERTA,
        a=StatoCampagna.IN_VALUTAZIONE,
        azione="avviare la valutazione",
    )

    campagna.avvia_valutazione()
    campagna.full_clean(exclude=["stato"])
    campagna.save()

    ora = timezone.now()
    auto_approvabili = Partecipazione.objects.filter(
        campagna=campagna,
        stato=StatoPartecipazione.INSERITA,
        tipologia__approvazione_automatica=True,
    )
    for partecipazione in auto_approvabili:
        partecipazione.approva()
        partecipazione.valutata_da = utente
        partecipazione.data_valutazione = ora
        partecipazione.full_clean(exclude=["stato"])
        partecipazione.save()

    return campagna


@transaction.atomic
def riapri_campagna(*, utente: Utente, campagna: Campagna) -> Campagna:
    """IN_VALUTAZIONE → APERTA (issue #18). Le valutazioni già fatte
    (`Partecipazione.stato`) non sono toccate per costruzione: nessuna
    transizione le referenzia. Le simulazioni (`is_simulazione=True`)
    diventano stale con la riapertura e vanno ripulite — stesso pattern già
    in uso in `chiudi_campagna`/`simula_calcolo`. Nessun
    `@vieta_in_impersonificazione`: a differenza di chiudere/liquidare, non è
    un'operazione economicamente sensibile."""
    verifica_ruolo_gestione_campagna(utente)
    campagna = blocca_campagna(campagna)
    _verifica_stato(
        campagna, da=StatoCampagna.IN_VALUTAZIONE, a=StatoCampagna.APERTA, azione="riaprire"
    )

    ContributoPartecipazione.objects.filter(
        partecipazione__campagna=campagna, is_simulazione=True
    ).delete()

    campagna.riapri()
    campagna.full_clean(exclude=["stato"])
    campagna.save()
    return campagna


@vieta_in_impersonificazione("campagna_chiudi")
@transaction.atomic
def chiudi_campagna(request, *, utente: Utente, campagna: Campagna) -> Campagna:
    """IN_VALUTAZIONE → CHIUSA (D-12, D-14, §7 passo 5). Firma con `request`
    come primo argomento posizionale (diversa dalle altre funzioni di questo
    modulo): `vieta_in_impersonificazione` lo richiede per riconoscere una
    sessione impersonata (D-27)."""
    verifica_ruolo_gestione_campagna(utente)
    campagna = blocca_campagna(campagna)
    _verifica_stato(
        campagna, da=StatoCampagna.IN_VALUTAZIONE, a=StatoCampagna.CHIUSA, azione="chiudere"
    )

    if Partecipazione.objects.filter(
        campagna=campagna,
        stato__in=[StatoPartecipazione.INSERITA, StatoPartecipazione.DOCUMENTI_RICHIESTI],
    ).exists():
        raise ValidationError(
            "Ci sono partecipazioni non ancora valutate (inserite o con documenti richiesti): "
            "la chiusura non è consentita finché non sono tutte valutate."
        )

    gruppi_da_pagare = Gruppo.objects.filter(
        partecipazioni__campagna=campagna,
        partecipazioni__stato=StatoPartecipazione.APPROVATA,
    ).distinct()
    non_validi = []
    for gruppo in gruppi_da_pagare:
        try:
            valida_iban(gruppo.iban)
        except ValidationError:
            non_validi.append(gruppo.codice)
    if non_validi:
        raise ValidationError(
            "IBAN mancante o non valido per i gruppi: " + ", ".join(sorted(non_validi)) + "."
        )

    risultato = calcola_importi(campagna)
    ContributoPartecipazione.objects.filter(
        partecipazione__campagna=campagna, is_simulazione=True
    ).delete()
    ContributoPartecipazione.objects.bulk_create(
        ContributoPartecipazione(
            partecipazione_id=partecipazione_id, importo=importo, is_simulazione=False
        )
        for partecipazione_id, importo in risultato.importi.items()
    )

    campagna.chiudi()
    campagna.chiusa_il = timezone.now()
    campagna.full_clean(exclude=["stato"])
    campagna.save()
    return campagna


@vieta_in_impersonificazione("campagna_liquida")
@transaction.atomic
def liquida_campagna(
    request,
    *,
    utente: Utente,
    campagna: Campagna,
    data_liquidazione: datetime.date,
    riferimento_bonifico: str,
) -> Campagna:
    """CHIUSA → LIQUIDATA (D-12, D-14, §7 passo 7). `data_liquidazione` è la
    data reale del bonifico eseguito in banca, inserita a mano dalla
    segreteria: il bonifico è un'operazione manuale fuori da Catello (D-14),
    non il momento in cui si preme questo bottone."""
    verifica_ruolo_gestione_campagna(utente)
    campagna = blocca_campagna(campagna)
    _verifica_stato(
        campagna, da=StatoCampagna.CHIUSA, a=StatoCampagna.LIQUIDATA, azione="liquidare"
    )
    if not riferimento_bonifico.strip():
        raise ValidationError("Il riferimento del bonifico è obbligatorio.")

    campagna.liquida()
    campagna.liquidata_il = timezone.make_aware(
        datetime.datetime.combine(data_liquidazione, datetime.time.min)
    )
    campagna.riferimento_bonifico = riferimento_bonifico
    campagna.full_clean(exclude=["stato"])
    campagna.save()
    return campagna
