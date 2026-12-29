"""Voci di navigazione principali, filtrate per ruolo effettivo dell'utente.

Riusa le stesse costanti `RUOLI_*` già usate dalle view per il controllo
d'accesso (`apps.accounts.mixins.RuoloRequiredMixin`): una voce compare nel
menu se e solo se l'utente potrebbe davvero accedere alla view corrispondente,
non va duplicata la regola di perimetro qui.
"""

from dataclasses import dataclass

from django.contrib.auth.models import AnonymousUser
from django.urls import reverse

from apps.accounts.models import Ruolo, Utente
from apps.accounts.permessi import ruoli_effettivi
from apps.accounts.ruoli import RUOLI_GESTIONE_RUOLI
from apps.accounts.sessioni import RUOLI_GESTIONE_SESSIONI
from apps.anagrafica.esportazione import RUOLI_EXPORT_ANAGRAFICA, RUOLI_VISUALIZZAZIONE_ESPORTAZIONI
from apps.anagrafica.importazione import RUOLI_IMPORT_ANAGRAFICA
from apps.anagrafica.incarichi import RUOLI_ASSEGNAZIONE_INCARICHI, RUOLI_RICERCA_CAPO
from apps.anagrafica.tirocinio import puo_vedere as puo_vedere_tirocinanti
from apps.anagrafica.visibilita import capi_senza_incarichi
from apps.assemblee.permessi import accede_assemblee, puo_gestire_assemblee
from apps.contributi.inserimento import RUOLI_LETTURA_PARTECIPAZIONI
from apps.core.views import RUOLI_GESTIONE_IMPOSTAZIONI
from apps.note_spese.permessi import accede_note_spese, puo_gestire_note
from apps.note_spese.permessi import (
    puo_modificare_impostazioni as puo_modificare_impostazioni_note_spese,
)
from apps.organizzazione.gruppi import RUOLI_GESTIONE_GRUPPI
from apps.pattuglie import modulo as modulo_pattuglie
from apps.pattuglie.models import TipoOrgano
from apps.pattuglie.permessi import (
    accede_al_modulo,
    capo_collegato,
    gestisce_tutto,
    gruppi_da_capogruppo,
    organi_visibili,
    vede_tutta_la_zona,
)

RUOLI_GESTIONE_DELEGHE_ZONA = frozenset({Ruolo.Tipo.ADMIN, Ruolo.Tipo.SEGRETERIA})


@dataclass(frozen=True)
class VoceMenu:
    etichetta: str
    url: str
    icona: str
    # Un modulo con più funzioni (es. Nota Spese) è una sola voce in
    # `SezioneMenu.voci`, non tante voci affiancate: le funzioni vivono qui,
    # raggiungibili anche dalla landing page a cui punta `url` sopra. Vuoto
    # per una voce semplice (nessun sottomenu).
    sottovoci: tuple[VoceMenu, ...] = ()


def _voce(
    etichetta: str,
    url_name: str,
    icona: str,
    args: list | None = None,
    sottovoci: tuple[VoceMenu, ...] = (),
) -> VoceMenu:
    return VoceMenu(etichetta, reverse(url_name, args=args), icona, sottovoci)


@dataclass(frozen=True)
class SezioneMenu:
    etichetta: str
    icona: str
    voci: list[VoceMenu]


def voce_della_pagina(
    sezioni: list[SezioneMenu], percorso: str
) -> tuple[SezioneMenu, VoceMenu] | None:
    """Sezione e voce di primo livello da tenere aperte nella sidebar per la
    pagina `percorso`: quella col prefisso di URL più lungo fra voci e
    sottovoci, così anche una pagina "sotto" una voce (dettaglio,
    creazione…) apre il suo gruppo, e `/note-spese/impostazioni/`
    (Amministrazione) vince su `/note-spese/` (Moduli). Per una sottovoce si
    restituisce la voce che la contiene.

    Regola diversa, di proposito, da quella del breadcrumb
    (`context_processors.breadcrumb`), che usa solo la corrispondenza esatta."""
    migliore: tuple[int, SezioneMenu, VoceMenu] | None = None
    for sezione in sezioni:
        for voce in sezione.voci:
            for url in (voce.url, *(s.url for s in voce.sottovoci)):
                if url != "/" and percorso.startswith(url):
                    if migliore is None or len(url) > migliore[0]:
                        migliore = (len(url), sezione, voce)
    return (migliore[1], migliore[2]) if migliore else None


def _sottovoci_pattuglie(utente: Utente) -> list[VoceMenu]:
    tipi = set(organi_visibili(utente).order_by().values_list("tipo", flat=True).distinct())
    voci = [
        _voce("Panoramica", "pattuglie:panoramica", "grid-3x3-gap"),
        _voce("Organigramma", "pattuglie:organigramma", "diagram-2"),
    ]
    if tipi:
        voci.append(_voce("Calendario di Zona", "pattuglie:calendario", "calendar3"))
    if tipi & {TipoOrgano.BRANCA, TipoOrgano.INCARICO}:
        voci.append(_voce("Pattuglie", "pattuglie:pattuglie", "people"))
    if TipoOrgano.CONSIGLIO in tipi:
        voci.append(_voce("Consiglio di Zona", "pattuglie:consiglio", "bank"))
    if TipoOrgano.COMITATO in tipi:
        voci.append(_voce("Comitato di Zona", "pattuglie:comitato", "person-workspace"))
    if TipoOrgano.ALLARGATO in tipi:
        voci.append(_voce("Comitato Allargato", "pattuglie:allargato", "people-fill"))
    if vede_tutta_la_zona(utente) or gruppi_da_capogruppo(utente):
        voci.append(_voce("Cruscotto", "pattuglie:cruscotto", "bar-chart"))
    if capo_collegato(utente) is not None:
        voci.append(_voce("Le mie presenze", "pattuglie:mie_presenze", "person-check"))
    if gestisce_tutto(utente):
        voci.append(_voce("Mailing list", "pattuglie:mailing_list", "envelope"))
        voci.append(_voce("Modelli", "pattuglie:modelli", "file-earmark-word"))
    return voci


def sezione_account(utente: Utente | AnonymousUser) -> SezioneMenu | None:
    """Le voci sul proprio account: stanno nel menu dell'avatar, non nella
    sidebar, ma il breadcrumb le legge come le altre sezioni."""
    if not utente.is_authenticated:
        return None
    assert isinstance(utente, Utente)
    voci = [
        _voce("Le mie deleghe", "accounts:deleghe_lista", "person-lines-fill"),
        _voce("Le mie sessioni", "accounts:sessioni_lista", "laptop"),
        _voce("Sicurezza account", "mfa_index", "shield-lock"),
    ]
    if any(
        r.tipo in RUOLI_GESTIONE_DELEGHE_ZONA and not r.is_delega for r in ruoli_effettivi(utente)
    ):
        voci.append(_voce("Deleghe di Zona", "accounts:deleghe_zona", "people"))
    return SezioneMenu("Account", "person-circle", voci)


def sezioni_menu(utente: Utente | AnonymousUser) -> list[SezioneMenu]:
    """Le sezioni della sidebar (Anagrafica include la gestione
    gruppi: sono entrambe informazioni sul censimento, non moduli separati agli
    occhi dell'utente)."""
    if not utente.is_authenticated:
        return []
    assert isinstance(utente, Utente)

    ruoli = ruoli_effettivi(utente)
    tipi_ruolo = {r.tipo for r in ruoli}
    tipi_ruolo_diretti = {r.tipo for r in ruoli if not r.is_delega}

    def consentito(ruoli_ammessi: frozenset[str], *, solo_diretti: bool = False) -> bool:
        tipi = tipi_ruolo_diretti if solo_diretti else tipi_ruolo
        return bool(tipi & ruoli_ammessi)

    sezioni: list[SezioneMenu] = []

    voci_anagrafica = []
    if consentito(RUOLI_IMPORT_ANAGRAFICA):
        voci_anagrafica.append(
            _voce("Importa", "anagrafica:importazione_cruscotto", "cloud-upload")
        )
    if (
        consentito(RUOLI_EXPORT_ANAGRAFICA)
        or consentito(RUOLI_RICERCA_CAPO)
        or consentito(RUOLI_VISUALIZZAZIONE_ESPORTAZIONI)
    ):
        voci_anagrafica.append(
            _voce("Visualizza anagrafica", "anagrafica:esportazione", "cloud-download")
        )
    if consentito(RUOLI_GESTIONE_GRUPPI):
        voci_anagrafica.append(_voce("Gruppi", "organizzazione:gruppo_lista", "diagram-3"))
    else:
        # "Il mio gruppo" (D-35): un CG senza RUOLI_GESTIONE_GRUPPI non vede
        # "Gruppi" e non avrebbe altrimenti un punto di accesso a
        # gruppo_gestione. Grazie a D-35 un CG ha al più un gruppo reale +
        # l'eventuale E9001 derivato (che però implica RDZ, già coperto dal
        # ramo sopra): in pratica qui c'è sempre al più un gruppo, ma il ramo
        # multiplo resta gestito esplicitamente, non assunto.
        gruppi_cg = {
            r.gruppo.codice: r.gruppo for r in ruoli if r.tipo == Ruolo.Tipo.CG and r.gruppo
        }
        if len(gruppi_cg) == 1:
            (codice,) = gruppi_cg
            voci_anagrafica.append(
                _voce("Il mio gruppo", "organizzazione:gruppo_gestione", "diagram-3", args=[codice])
            )
        else:
            for codice, gr in sorted(gruppi_cg.items()):
                voci_anagrafica.append(
                    _voce(
                        f"Il mio gruppo — {gr.nome}",
                        "organizzazione:gruppo_gestione",
                        "diagram-3",
                        args=[codice],
                    )
                )
    # Compare solo se c'è qualcuno (D-75).
    if consentito(RUOLI_ASSEGNAZIONE_INCARICHI) and capi_senza_incarichi(utente).exists():
        voci_anagrafica.append(
            _voce("Senza incarichi", "anagrafica:senza_incarichi", "person-dash")
        )
    if consentito(RUOLI_IMPORT_ANAGRAFICA):
        voci_anagrafica.append(_voce("Archivio capi", "anagrafica:archivio", "archive"))
    if voci_anagrafica:
        sezioni.append(SezioneMenu("Anagrafica", "people-fill", voci_anagrafica))

    voci_contributi = []
    if consentito(RUOLI_LETTURA_PARTECIPAZIONI):
        voci_contributi.append(
            _voce("Contributo Fo.Ca.", "contributi:campagna_lista", "calendar2-check")
        )
    if puo_vedere_tirocinanti(utente):
        voci_contributi.append(_voce("Tirocinanti", "anagrafica:tirocinanti", "book"))
    # Nota Spese è un unico modulo agli occhi dell'utente: una sola voce
    # "Nota Spese" in "Moduli", con le singole funzioni come sottovoci —
    # stesso pattern da riusare per ogni futuro modulo con più funzioni,
    # invece di affiancare le funzioni come voci separate di primo livello.
    sottovoci_note_spese = []
    if accede_note_spese(utente):
        # Non un ruolo (D-65): un capo qualsiasi accede alle proprie note
        # senza bisogno di alcun ruolo di gestione, per questo non passa da
        # `consentito()` come le altre voci di questa sezione.
        sottovoci_note_spese.append(_voce("Note spese", "note_spese:nota_lista", "receipt"))
    if puo_gestire_note(utente):
        sottovoci_note_spese.append(
            _voce("Verifica note spese", "note_spese:nota_verifica_lista", "clipboard2-check")
        )
        sottovoci_note_spese.append(_voce("Eventi", "note_spese:evento_lista", "calendar-event"))
        sottovoci_note_spese.append(
            _voce("Esporta note spese", "note_spese:nota_esporta", "file-earmark-spreadsheet")
        )
    if sottovoci_note_spese:
        sottovoci_note_spese.insert(0, _voce("Panoramica", "note_spese:panoramica", "grid-3x3-gap"))
        voci_contributi.append(
            _voce(
                "Nota Spese",
                "note_spese:panoramica",
                "receipt-cutoff",
                sottovoci=tuple(sottovoci_note_spese),
            )
        )
    if accede_assemblee(utente):
        # Le funzioni di ogni assemblea (aventi diritto, presenze, votazioni,
        # verbali) si raggiungono dalla sua pagina di riepilogo; le
        # statistiche di partecipazione, di tutte le assemblee, sono una
        # sottovoce per i soli gestori.
        sottovoci_assemblee: tuple[VoceMenu, ...] = ()
        if puo_gestire_assemblee(utente):
            sottovoci_assemblee = (
                _voce("Elenco assemblee", "assemblee:assemblea_lista", "list-ul"),
                _voce(
                    "Statistiche di partecipazione",
                    "assemblee:partecipazione_serie",
                    "graph-up",
                ),
            )
        voci_contributi.append(
            _voce(
                "Assemblee",
                "assemblee:assemblea_lista",
                "megaphone",
                sottovoci=sottovoci_assemblee,
            )
        )
    if modulo_pattuglie.attivo() and accede_al_modulo(utente):
        voci_contributi.append(
            _voce(
                "Pattuglie e Consiglio",
                "pattuglie:panoramica",
                "people",
                sottovoci=tuple(_sottovoci_pattuglie(utente)),
            )
        )
    if voci_contributi:
        sezioni.append(SezioneMenu("Moduli", "cash-coin", voci_contributi))

    voci_amministrazione = []
    if consentito(RUOLI_GESTIONE_GRUPPI):
        voci_amministrazione.append(
            _voce("Allowlist gruppi", "organizzazione:allowlist_lista", "shield-check")
        )
    if consentito(RUOLI_GESTIONE_RUOLI, solo_diretti=True):
        voci_amministrazione.append(_voce("Ruoli", "accounts:ruolo_lista", "person-badge"))
    if consentito(RUOLI_GESTIONE_IMPOSTAZIONI, solo_diretti=True):
        voci_amministrazione.append(_voce("Impostazioni", "core:impostazioni", "sliders"))
    if puo_modificare_impostazioni_note_spese(utente):
        voci_amministrazione.append(
            _voce("Impostazioni Nota spese", "note_spese:impostazioni", "sliders")
        )
    if consentito(RUOLI_GESTIONE_SESSIONI, solo_diretti=True):
        voci_amministrazione.append(
            _voce("Sessioni utente", "accounts:sessioni_tutte_lista", "hdd-stack")
        )
    if voci_amministrazione:
        sezioni.append(SezioneMenu("Amministrazione", "gear-fill", voci_amministrazione))

    return sezioni
