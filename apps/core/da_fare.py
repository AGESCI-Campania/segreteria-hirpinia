"""Il riquadro «Da fare» della Home: che cosa aspetta chi ha aperto la pagina.

Nessuna regola propria: ogni voce conta ciò che la pagina collegata mostra già, con le stesse
funzioni di perimetro e di permesso del suo modulo. Una voce senza nulla in attesa non compare."""

from __future__ import annotations

from dataclasses import dataclass

from django.db.models import Q, QuerySet
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Utente
from apps.accounts.permessi import tipi_ruolo_effettivi
from apps.anagrafica import tirocinio
from apps.anagrafica.incarichi import RUOLI_ASSEGNAZIONE_INCARICHI
from apps.anagrafica.visibilita import capi_senza_incarichi
from apps.assemblee.models import Seduta
from apps.assemblee.permessi import accede_assemblee, assemblee_visibili
from apps.contributi.inserimento import RUOLI_GESTIONE_PARTECIPAZIONI
from apps.contributi.models import Campagna, StatoCampagna, StatoPartecipazione
from apps.contributi.valutazione import RUOLI_VALUTAZIONE_PARTECIPAZIONI
from apps.contributi.visibilita import partecipazioni_visibili
from apps.note_spese.models import (
    AutorizzazioneRdzConfig,
    ImpostazioniNoteSpese,
    NotaSpese,
    StatoNota,
)
from apps.note_spese.permessi import accede_note_spese, puo_autorizzare_rdz, puo_gestire_note
from apps.note_spese.verifica import note_in_verifica
from apps.note_spese.visibilita import note_visibili
from apps.pattuglie import modulo as modulo_pattuglie
from apps.pattuglie.models import Appuntamento, StatoAppuntamento
from apps.pattuglie.permessi import accede_al_modulo
from apps.pattuglie.riunioni import appuntamenti_visibili

from . import moduli

APPUNTAMENTI_IN_HOME = 3


@dataclass(frozen=True)
class Voce:
    testo: str
    url: str
    icona: str
    numero: int = 0
    urgente: bool = False


def _quanti(numero: int, uno: str, molti: str) -> str:
    return uno if numero == 1 else molti


def _assemblee(utente: Utente) -> list[Voce]:
    if not moduli.ASSEMBLEE.attivo() or not accede_assemblee(utente):
        return []
    aperte = Seduta.objects.filter(
        assemblea__in=assemblee_visibili(utente),
        aperta_il__isnull=False,
        chiusa_il__isnull=True,
        assemblea__conclusa_il__isnull=True,
    ).select_related("assemblea")
    return [
        Voce(
            f"{seduta.assemblea}: lavori in corso",
            reverse("assemblee:assemblea_dettaglio", args=[seduta.assemblea_id]),
            "megaphone",
            urgente=True,
        )
        for seduta in aperte
    ]


def _note_spese(utente: Utente) -> list[Voce]:
    if not moduli.NOTE_SPESE.attivo() or not accede_note_spese(utente):
        return []
    voci = []
    if utente.codice_socio is not None:
        proprie = note_visibili(utente).filter(beneficiario_id=utente.codice_socio)
        if n := proprie.filter(stato__in=[StatoNota.DA_INTEGRARE, StatoNota.DA_CONFERMARE]).count():
            testo = _quanti(
                n,
                "nota spese che aspetta una tua risposta",
                "note spese che aspettano una tua risposta",
            )
            voci.append(Voce(testo, reverse("note_spese:nota_lista"), "receipt", n, urgente=True))
        if n := proprie.filter(stato=StatoNota.BOZZA).count():
            testo = _quanti(n, "nota spese da inviare", "note spese da inviare")
            voci.append(Voce(testo, reverse("note_spese:nota_lista"), "receipt", n))
    if puo_gestire_note(utente):
        lavorazione: QuerySet[NotaSpese] = note_in_verifica(utente).prefetch_related(None)
        url = reverse("note_spese:nota_verifica_lista")
        if n := lavorazione.filter(stato=StatoNota.IN_VERIFICA).count():
            testo = _quanti(n, "nota spese da verificare", "note spese da verificare")
            voci.append(Voce(testo, url, "clipboard2-check", n))
        # Con la firma degli RdZ attiva, una nota approvata aspetta prima loro.
        config = ImpostazioniNoteSpese.corrente().autorizzazione_rdz
        approvate = lavorazione.filter(stato=StatoNota.APPROVATA).count()
        da_liquidare = lavorazione.filter(stato=StatoNota.AUTORIZZATA_RDZ).count()
        if config == AutorizzazioneRdzConfig.NESSUNA:
            da_liquidare += approvate
        elif approvate and puo_autorizzare_rdz(utente):
            testo = _quanti(approvate, "nota spese da autorizzare", "note spese da autorizzare")
            voci.append(Voce(testo, url, "clipboard2-check", approvate))
        if da_liquidare:
            testo = _quanti(da_liquidare, "nota spese da liquidare", "note spese da liquidare")
            voci.append(Voce(testo, url, "clipboard2-check", da_liquidare))
    return voci


def _contributo(utente: Utente) -> list[Voce]:
    if not moduli.CONTRIBUTO.attivo():
        return []
    ruoli = tipi_ruolo_effettivi(utente)
    voci = []
    for campagna in Campagna.objects.filter(
        stato__in=[StatoCampagna.APERTA, StatoCampagna.IN_VALUTAZIONE]
    ):
        visibili = partecipazioni_visibili(utente, campagna)
        url = reverse("contributi:campagna_dettaglio", args=[campagna.pk])
        if ruoli & RUOLI_VALUTAZIONE_PARTECIPAZIONI:
            if campagna.stato == StatoCampagna.IN_VALUTAZIONE and (
                n := visibili.filter(
                    Q(stato=StatoPartecipazione.INSERITA)
                    | Q(stato=StatoPartecipazione.DOCUMENTI_RICHIESTI, allegati__isnull=False)
                )
                .distinct()
                .count()
            ):
                testo = _quanti(n, "partecipazione da valutare", "partecipazioni da valutare")
                voci.append(Voce(f"{testo} ({campagna.anno})", url, "calendar2-check", n))
        elif ruoli & RUOLI_GESTIONE_PARTECIPAZIONI:
            if n := visibili.filter(
                stato=StatoPartecipazione.DOCUMENTI_RICHIESTI, allegati__isnull=True
            ).count():
                testo = _quanti(
                    n,
                    "partecipazione con un documento da caricare",
                    "partecipazioni con un documento da caricare",
                )
                voci.append(Voce(testo, url, "calendar2-check", n, urgente=True))
    return voci


def _anagrafica(utente: Utente) -> list[Voce]:
    voci = []
    if tipi_ruolo_effettivi(utente) & RUOLI_ASSEGNAZIONE_INCARICHI:
        if n := capi_senza_incarichi(utente).count():
            testo = _quanti(n, "capo senza incarichi", "capi senza incarichi")
            voci.append(Voce(testo, reverse("anagrafica:senza_incarichi"), "person-dash", n))
    if tirocinio.puo_vedere(utente):
        elenco = tirocinio.elenco(utente)
        if n := len(elenco.della_sezione(tirocinio.Sezione.DA_VERIFICARE)):
            testo = _quanti(n, "tirocinante da verificare", "tirocinanti da verificare")
            voci.append(Voce(testo, reverse("anagrafica:tirocinanti"), "book", n))
    return voci


def voci(utente: Utente) -> list[Voce]:
    tutte = [
        *_assemblee(utente),
        *_note_spese(utente),
        *_contributo(utente),
        *_anagrafica(utente),
    ]
    return sorted(tutte, key=lambda voce: not voce.urgente)


def prossimi_appuntamenti(utente: Utente) -> list[Appuntamento]:
    if not modulo_pattuglie.attivo() or not accede_al_modulo(utente):
        return []
    return list(
        appuntamenti_visibili(utente)
        .filter(fine__gte=timezone.now())
        .exclude(stato=StatoAppuntamento.ANNULLATA)
        .order_by("inizio")[:APPUNTAMENTI_IN_HOME]
    )
