"""Service layer dell'export anagrafica (D-23): unico punto che genera le
righe esportabili. View e comandi di gestione devono chiamare
`genera_righe_esportazione()`, mai reimplementare i filtri o il perimetro qui
dentro (CLAUDE.md).

**Inferenza dichiarata** (non specificata letteralmente in D-23): il
"livello Fo.Ca." di riga/filtro/raggruppamento è `CensimentoCapo.livello_foca`
(il livello di formazione della persona, dal CSV anagrafico), non
`IncaricoUnita.livello_foca` (per singolo incarico, dal PDF). La scelta
rende il valore stabile per persona, indipendente da quanti incarichi ha, e
risolve senza ambiguità il caso dei capi "a disposizione" (che non hanno
alcun IncaricoUnita ma un livello Fo.Ca. lo hanno comunque)."""

from __future__ import annotations

import datetime
from collections.abc import Callable
from dataclasses import dataclass

from django.core.exceptions import PermissionDenied
from django.db.models import QuerySet

from apps.accounts.models import Ruolo, Utente
from apps.accounts.permessi import gruppi_visibili, ruoli_effettivi

from .incarichi import RUOLI_RICERCA_CAPO
from .models import (
    A_DISPOSIZIONE,
    BrancaUnita,
    CensimentoCapo,
    FunzioneIncarico,
    IncaricoEsterno,
    IncaricoUnita,
    ProfiloColonneEsportazione,
    RaggruppamentoEsportazione,
)
from .visibilita import capi_visibili

# Testo convenzionale, non ricavato da un IncaricoUnita reale (D-31: nessun
# record sintetico): i capi "a disposizione" non hanno un'unità, ma la
# convenzione AGESCI li considera comunque assegnati alla Comunità Capi.
_UNITA_A_DISPOSIZIONE = "COMUNITA' CAPI"
# Di un incarico esterno (D-78) si conosce il gruppo, non l'unità.
_UNITA_ESTERNA = "Incarico esterno"

# CG incluso (esporta il proprio gruppo, D-23); SEGRETERIA/ADMIN/RDZ tutta la
# Zona via gruppi_visibili().
RUOLI_EXPORT_ANAGRAFICA = frozenset(
    {Ruolo.Tipo.ADMIN, Ruolo.Tipo.SEGRETERIA, Ruolo.Tipo.RDZ, Ruolo.Tipo.CG}
)

# Il registro delle esportazioni è visibile solo ad ADMIN (D-23).
RUOLI_VISUALIZZAZIONE_ESPORTAZIONI = frozenset({Ruolo.Tipo.ADMIN})

# "Visualizza anagrafica" (M4 del piano di sviluppo) è il punto di ingresso unico
# a tre funzioni con perimetri storicamente distinti: l'unione garantisce che chi ha
# uno solo dei tre permessi non perda l'accesso alla pagina una volta che le voci di
# menu indipendenti spariscono. Ogni scheda resta condizionata al proprio permesso
# (vedi `permessi_visualizza_anagrafica`), questa costante serve solo per l'accesso
# alla view.
RUOLI_VISUALIZZA_ANAGRAFICA = (
    RUOLI_EXPORT_ANAGRAFICA | RUOLI_RICERCA_CAPO | RUOLI_VISUALIZZAZIONE_ESPORTAZIONI
)


def permessi_visualizza_anagrafica(utente: Utente) -> dict[str, bool]:
    """Le tre schede di "Visualizza anagrafica", una funzione condivisa dalle
    tre view coinvolte (M4) per non duplicare la stessa regola tre volte."""
    tipi_ruolo = {r.tipo for r in ruoli_effettivi(utente)}
    return {
        "puo_esportare": bool(tipi_ruolo & RUOLI_EXPORT_ANAGRAFICA),
        "puo_cercare_capo": bool(tipi_ruolo & RUOLI_RICERCA_CAPO),
        "puo_vedere_registro": bool(tipi_ruolo & RUOLI_VISUALIZZAZIONE_ESPORTAZIONI),
    }


@dataclass(frozen=True)
class FiltriEsportazione:
    """`gruppo`/`unita`/`funzione`/`livello_foca` sono tuple: una o più
    scelte, tupla vuota = nessun filtro su quel campo (D-23, filtri
    multi-selezione)."""

    anno_scout: int
    gruppo: tuple[str, ...] = ()
    unita: tuple[str, ...] = ()
    branca: tuple[str, ...] = ()
    funzione: tuple[str, ...] = ()
    livello_foca: tuple[int, ...] = ()
    raggruppamento: str = RaggruppamentoEsportazione.NESSUNO
    profilo_colonne: str = ProfiloColonneEsportazione.MINIMO


@dataclass(frozen=True)
class RigaEsportazione:
    codice_socio: str
    cognome: str
    nome: str
    gruppo_censimento_codice: str
    gruppo_censimento_nome: str
    gruppo_servizio_codice: str
    gruppo_servizio_nome: str
    codice_unita: str
    nome_unita: str
    branca: str
    branca_label: str
    funzione: str
    funzione_label: str
    livello_foca: int | None
    censimento_provvisorio: bool = False
    sesso: str = ""
    data_nascita: datetime.date | None = None
    comune_nascita: str = ""
    codice_fiscale: str = ""
    nazionalita: str = ""
    indirizzo: str = ""
    civico: str = ""
    comune_residenza: str = ""
    provincia_residenza: str = ""
    cap: str = ""
    email: str = ""
    cellulare: str = ""
    professione: str = ""


def genera_righe_esportazione(utente: Utente, filtri: FiltriEsportazione) -> list[RigaEsportazione]:
    """Perimetro (D-23: CG solo i propri capi, SEGRETERIA/ADMIN/RDZ tutta la
    Zona) applicato sia sulla selezione dei capi (censimento O servizio,
    `capi_visibili`) sia, se `filtri.gruppo` è valorizzato, come controllo
    esplicito: filtrare per un gruppo fuori perimetro non deve restituire un
    risultato vuoto silenzioso, ma un errore — anche con più gruppi
    selezionati, basta che uno solo sia fuori perimetro."""
    if filtri.gruppo:
        visibili = {g.codice for g in gruppi_visibili(utente, filtri.anno_scout)}
        fuori_perimetro = set(filtri.gruppo) - visibili
        if fuori_perimetro:
            raise PermissionDenied(
                f"{utente}: {', '.join(sorted(fuori_perimetro))} non è/sono nel proprio "
                "perimetro operativo."
            )

    censimenti: QuerySet[CensimentoCapo] = capi_visibili(utente, filtri.anno_scout).select_related(
        "capo", "gruppo"
    )

    if filtri.livello_foca:
        censimenti = censimenti.filter(livello_foca__in=filtri.livello_foca)

    righe: list[RigaEsportazione] = []
    for censimento in censimenti.order_by("capo__cognome", "capo__nome"):
        incarichi = list(
            IncaricoUnita.objects.filter(
                capo_id=censimento.capo_id, anno_scout=filtri.anno_scout, cessato_il__isnull=True
            ).select_related("gruppo_servizio")
        )
        esterni = list(
            IncaricoEsterno.objects.in_vigore(filtri.anno_scout).filter(capo_id=censimento.capo_id)
        )
        righe.extend(_righe_capo(censimento, incarichi, esterni, filtri))
    return righe


def _dati_base(censimento: CensimentoCapo) -> dict:
    capo = censimento.capo
    return {
        "codice_socio": censimento.capo_id,
        "cognome": capo.cognome,
        "nome": capo.nome,
        "gruppo_censimento_codice": censimento.gruppo_id,
        "gruppo_censimento_nome": censimento.gruppo.nome,
        "livello_foca": censimento.livello_foca,
        "censimento_provvisorio": censimento.provvisorio,
        "sesso": capo.sesso,
        "data_nascita": capo.data_nascita,
        "comune_nascita": capo.comune_nascita,
        "codice_fiscale": capo.codice_fiscale,
        "nazionalita": capo.nazionalita,
        "indirizzo": capo.indirizzo,
        "civico": capo.civico,
        "comune_residenza": capo.comune_residenza,
        "provincia_residenza": capo.provincia_residenza,
        "cap": capo.cap,
        "email": capo.email,
        "cellulare": capo.cellulare,
        "professione": capo.professione,
    }


def _righe_capo(
    censimento: CensimentoCapo,
    incarichi: list[IncaricoUnita],
    esterni: list[IncaricoEsterno],
    filtri: FiltriEsportazione,
) -> list[RigaEsportazione]:
    base = _dati_base(censimento)

    if not incarichi and not esterni:
        if not _passa_filtri_a_disposizione(censimento, filtri):
            return []
        return [
            RigaEsportazione(
                **base,
                gruppo_servizio_codice="",
                gruppo_servizio_nome="",
                codice_unita="",
                nome_unita=_UNITA_A_DISPOSIZIONE,
                branca=BrancaUnita.ADULTI,
                branca_label=BrancaUnita.ADULTI.label,
                funzione=A_DISPOSIZIONE,
                funzione_label="A disposizione",
            )
        ]

    righe = []
    for incarico in incarichi:
        if not _passa_filtri_incarico(incarico, filtri):
            continue
        righe.append(
            RigaEsportazione(
                **base,
                gruppo_servizio_codice=incarico.gruppo_servizio_id,
                gruppo_servizio_nome=incarico.gruppo_servizio.nome,
                codice_unita=incarico.codice_unita,
                nome_unita=incarico.nome_unita,
                branca=incarico.branca,
                branca_label=BrancaUnita(incarico.branca).label,
                funzione=incarico.funzione,
                funzione_label=FunzioneIncarico(incarico.funzione).label,
            )
        )
    righe.extend(
        RigaEsportazione(
            **base,
            gruppo_servizio_codice="",
            gruppo_servizio_nome=esterno.dove,
            codice_unita="",
            nome_unita=_UNITA_ESTERNA,
            branca=esterno.branca,
            branca_label=esterno.get_branca_display(),
            funzione=esterno.funzione,
            funzione_label=esterno.get_funzione_display(),
        )
        for esterno in esterni
        if _passa_filtri_esterno(censimento, esterno, filtri)
    )
    return righe


def _passa_filtri_a_disposizione(censimento: CensimentoCapo, filtri: FiltriEsportazione) -> bool:
    if filtri.funzione and A_DISPOSIZIONE not in filtri.funzione:
        return False
    if filtri.unita:
        return False
    if filtri.branca and BrancaUnita.ADULTI not in filtri.branca:
        return False
    if filtri.gruppo and censimento.gruppo_id not in filtri.gruppo:
        return False
    return True


def _passa_filtri_esterno(
    censimento: CensimentoCapo, esterno: IncaricoEsterno, filtri: FiltriEsportazione
) -> bool:
    """Il gruppo di servizio non è della Zona: il filtro guarda il censimento."""
    if filtri.unita:
        return False
    if filtri.funzione and esterno.funzione not in filtri.funzione:
        return False
    if filtri.branca and esterno.branca not in filtri.branca:
        return False
    return not filtri.gruppo or censimento.gruppo_id in filtri.gruppo


def _passa_filtri_incarico(incarico: IncaricoUnita, filtri: FiltriEsportazione) -> bool:
    if filtri.funzione and incarico.funzione not in filtri.funzione:
        return False
    if filtri.unita and incarico.codice_unita not in filtri.unita:
        return False
    if filtri.branca and incarico.branca not in filtri.branca:
        return False
    if filtri.gruppo and incarico.gruppo_servizio_id not in filtri.gruppo:
        return False
    return True


# ── Colonne e raggruppamento ────────────────────────────────────────────────


def etichetta_unita(codice_unita: str, nome_unita: str) -> str:
    """`nome (codice)` quando c'è un nome, altrimenti solo il codice — mai il
    solo codice quando un nome è disponibile (richiesta beta). Senza codice
    (solo i capi "a disposizione", D-31) resta il solo nome convenzionale
    "COMUNITA' CAPI"."""
    if not codice_unita:
        return nome_unita
    return f"{nome_unita} ({codice_unita})" if nome_unita else codice_unita


_ColonnaEsportazione = tuple[str, Callable[[RigaEsportazione], object]]

_COLONNE_MINIMO: list[_ColonnaEsportazione] = [
    ("Codice socio", lambda r: r.codice_socio),
    ("Cognome", lambda r: r.cognome),
    ("Nome", lambda r: r.nome),
    ("Gruppo censimento", lambda r: r.gruppo_censimento_nome),
    ("Gruppo servizio", lambda r: r.gruppo_servizio_nome),
    ("Unità", lambda r: etichetta_unita(r.codice_unita, r.nome_unita)),
    ("Branca", lambda r: r.branca_label),
    ("Funzione", lambda r: r.funzione_label),
    ("Livello Fo.Ca.", lambda r: r.livello_foca if r.livello_foca is not None else ""),
    (
        "Censimento",
        lambda r: "In attesa di ricerca soci" if r.censimento_provvisorio else "Confermato",
    ),
]

_COLONNE_ESTESE_AGGIUNTIVE: list[_ColonnaEsportazione] = [
    ("Sesso", lambda r: r.sesso),
    ("Data di nascita", lambda r: r.data_nascita.isoformat() if r.data_nascita else ""),
    ("Comune di nascita", lambda r: r.comune_nascita),
    ("Codice fiscale", lambda r: r.codice_fiscale),
    ("Nazionalità", lambda r: r.nazionalita),
    ("Indirizzo", lambda r: r.indirizzo),
    ("Civico", lambda r: r.civico),
    ("Comune di residenza", lambda r: r.comune_residenza),
    ("Provincia di residenza", lambda r: r.provincia_residenza),
    ("CAP", lambda r: r.cap),
    ("Email", lambda r: r.email),
    ("Cellulare", lambda r: r.cellulare),
    ("Professione", lambda r: r.professione),
]


def colonne_per_profilo(profilo: str) -> list[_ColonnaEsportazione]:
    if profilo == ProfiloColonneEsportazione.ESTESO:
        return _COLONNE_MINIMO + _COLONNE_ESTESE_AGGIUNTIVE
    return list(_COLONNE_MINIMO)


def _chiave_raggruppamento(riga: RigaEsportazione, raggruppamento: str) -> str:
    if raggruppamento == RaggruppamentoEsportazione.PER_UNITA:
        return etichetta_unita(riga.codice_unita, riga.nome_unita) or "A disposizione"
    if raggruppamento == RaggruppamentoEsportazione.PER_BRANCA:
        return riga.branca_label
    if raggruppamento == RaggruppamentoEsportazione.PER_FUNZIONE:
        return riga.funzione_label
    if raggruppamento == RaggruppamentoEsportazione.PER_LIVELLO_FOCA:
        return str(riga.livello_foca) if riga.livello_foca is not None else "Non indicato"
    return ""


def ordina_per_raggruppamento(
    righe: list[RigaEsportazione], raggruppamento: str
) -> list[RigaEsportazione]:
    """Per il CSV, che non ha fogli: il raggruppamento diventa ordinamento
    sulla colonna già presente fra quelle del profilo (D-23)."""
    if raggruppamento == RaggruppamentoEsportazione.NESSUNO:
        return righe
    return sorted(righe, key=lambda r: _chiave_raggruppamento(r, raggruppamento))


_COLONNE_INCARICO = ("Gruppo servizio", "Unità", "Branca", "Funzione")


def _descrizione_incarico(riga: RigaEsportazione) -> str:
    if riga.funzione == A_DISPOSIZIONE:
        return riga.funzione_label
    unita = etichetta_unita(riga.codice_unita, riga.nome_unita)
    testo = " — ".join(p for p in (riga.funzione_label, unita, riga.branca_label) if p)
    if riga.gruppo_servizio_codice != riga.gruppo_censimento_codice:
        testo += f" — in servizio in {riga.gruppo_servizio_nome}"
    return testo


def tabella_per_capo(
    righe: list[RigaEsportazione], filtri: FiltriEsportazione
) -> tuple[list[str], list[list[list[object]]]]:
    """Per la pagina: una riga per capo, con gli incarichi insieme in una sola
    colonna. Con un raggruppamento, una riga per capo in ogni raggruppamento.
    Ogni cella è un elenco di valori. I file restano una riga per incarico, per
    poterli filtrare e ordinare."""
    colonne = colonne_per_profilo(filtri.profilo_colonne)
    per_capo: dict[tuple[str, str], list[RigaEsportazione]] = {}
    for riga in ordina_per_raggruppamento(righe, filtri.raggruppamento):
        chiave = (_chiave_raggruppamento(riga, filtri.raggruppamento), riga.codice_socio)
        per_capo.setdefault(chiave, []).append(riga)

    prima = next(i for i, (nome, _) in enumerate(colonne) if nome in _COLONNE_INCARICO)
    fisse = [c for c in colonne if c[0] not in _COLONNE_INCARICO]
    intestazioni = [nome for nome, _ in fisse]
    intestazioni.insert(prima, "Incarichi")
    tabella = []
    for gruppo in per_capo.values():
        celle: list[list[object]] = [[valore(gruppo[0])] for _, valore in fisse]
        celle.insert(prima, [_descrizione_incarico(r) for r in gruppo])
        tabella.append(celle)
    return intestazioni, tabella


def raggruppa_righe(
    righe: list[RigaEsportazione], raggruppamento: str
) -> dict[str, list[RigaEsportazione]]:
    """Per l'xlsx: un foglio per valore del raggruppamento (D-23)."""
    if raggruppamento == RaggruppamentoEsportazione.NESSUNO:
        return {"Capi": righe}
    gruppi: dict[str, list[RigaEsportazione]] = {}
    for riga in righe:
        chiave = _chiave_raggruppamento(riga, raggruppamento)
        gruppi.setdefault(chiave, []).append(riga)
    return dict(sorted(gruppi.items())) or {"Capi": []}
