"""Tirocinanti Fo.Ca. (D-76). Unico punto che dice chi è in tirocinio, registra le
decisioni, corregge il livello di chi la ricerca soci non ha ancora e produce le
righe della pagina e delle esportazioni.

Ogni azione ricontrolla permesso, perimetro e sezione con la riga del capo
bloccata: la pagina da cui arriva può essere vecchia."""

from __future__ import annotations

import datetime
import io
import re
from dataclasses import dataclass, field

from auditlog.models import LogEntry
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import models, transaction
from django.template.loader import render_to_string
from django.utils import timezone

from apps.accounts.models import Ruolo, Utente
from apps.accounts.permessi import gruppi_visibili, ruoli_effettivi, tipi_ruolo_effettivi
from apps.core.excel import testo_innocuo
from apps.core.pdf import contesto_carta_intestata
from apps.organizzazione.models import anno_scout_corrente

from .esportazione import etichetta_unita
from .foca import etichetta_livello, livello_noto
from .models import (
    Capo,
    CensimentoCapo,
    DecisioneTirocinio,
    EsportazioneAnagrafica,
    IncaricoEsterno,
    IncaricoUnita,
    ProfiloColonneEsportazione,
)
from .presenza import incarichi_in_vigore, ultimi_censimenti

RUOLI_GESTIONE_TIROCINIO = frozenset({Ruolo.Tipo.ADMIN, Ruolo.Tipo.SEGRETERIA, Ruolo.Tipo.RDZ})

# Il livello di chi è in tirocinio, secondo la scala del censimento.
LIVELLO_TIROCINANTE = 1

_RE_ANNO = re.compile(r"[0-9]{4}")
_NON_PIU_QUI = "Nel frattempo la situazione di questa persona è cambiata: ricontrolla l'elenco."


class Sezione(models.TextChoices):
    TIROCINANTI = "TIROCINANTI", "Tirocinanti"
    POTENZIALI = "POTENZIALI", "Potenziali tirocinanti"
    DA_VERIFICARE = "DA_VERIFICARE", "Da verificare"
    COMPLETATI = "COMPLETATI", "Completati"


# Nella colonna «Stato», una persona per volta.
STATO: dict[Sezione, str] = {
    Sezione.TIROCINANTI: "Tirocinante",
    Sezione.POTENZIALI: "Potenziale tirocinante",
    Sezione.DA_VERIFICARE: "Da verificare",
    Sezione.COMPLETATI: "Tirocinio completato",
}


class Scelta(models.TextChoices):
    """Che cosa si esporta: i completati mai."""

    CONFERMATI = "confermati", "Solo confermati"
    TUTTI = "tutti", "Tutti"


SEZIONI_ESPORTATE: dict[Scelta, tuple[Sezione, ...]] = {
    Scelta.CONFERMATI: (Sezione.TIROCINANTI,),
    Scelta.TUTTI: (Sezione.TIROCINANTI, Sezione.POTENZIALI, Sezione.DA_VERIFICARE),
}


class Formato(models.TextChoices):
    PDF = "pdf", "PDF"
    EXCEL = "xlsx", "Excel"


# --- Chi può fare che cosa --------------------------------------------------


@dataclass(frozen=True)
class Perimetro:
    # Codici dei gruppi di censimento; None = tutta la Zona.
    gruppi: frozenset[str] | None
    decide: bool

    def comprende(self, censimento: CensimentoCapo) -> bool:
        return self.gruppi is None or censimento.gruppo_id in self.gruppi


def perimetro(utente: Utente) -> Perimetro | None:
    """None se l'utente non può nemmeno vedere l'elenco."""
    # Import locale: `pattuglie` dipende da `anagrafica`, non il contrario.
    from apps.pattuglie.permessi import gestisce_foca

    if tipi_ruolo_effettivi(utente) & RUOLI_GESTIONE_TIROCINIO or gestisce_foca(utente):
        return Perimetro(None, decide=True)
    da_capogruppo = {
        r.gruppo.codice
        for r in ruoli_effettivi(utente)
        if r.tipo == Ruolo.Tipo.CG and r.gruppo is not None
    }
    if not da_capogruppo:
        return None
    # I soli gruppi da capogruppo: un altro ruolo di Zona qui non allarga.
    visibili = gruppi_visibili(utente, anno_scout_corrente()).filter(codice__in=da_capogruppo)
    return Perimetro(frozenset(g.codice for g in visibili), decide=False)


def puo_vedere(utente: Utente) -> bool:
    return perimetro(utente) is not None


def _perimetro_richiesto(utente: Utente) -> Perimetro:
    trovato = perimetro(utente)
    if trovato is None:
        raise PermissionDenied("Non puoi vedere l'elenco dei tirocinanti.")
    return trovato


# --- Chi sta dove -----------------------------------------------------------


@dataclass
class Riga:
    censimento: CensimentoCapo
    # None solo per chi è fuori dalle sezioni ma si può ancora correggere.
    sezione: Sezione | None
    livello: int | None
    ingresso: int | None
    # Solo se vale ancora.
    decisione: DecisioneTirocinio | None
    # In attesa della ricerca soci: livello indicato a mano, o preso
    # dall'autorizzazione per chi è entrato quest'anno.
    correggibile: bool
    incarichi: list[IncaricoUnita] = field(default_factory=list)
    esterni: list[IncaricoEsterno] = field(default_factory=list)

    @property
    def capo(self) -> Capo:
        return self.censimento.capo

    @property
    def stato(self) -> str:
        return STATO[self.sezione] if self.sezione else ""

    @property
    def livello_mancante(self) -> bool:
        """Da verificare: si mostra come 1, dicendo che è una supposizione."""
        return self.sezione == Sezione.DA_VERIFICARE and self.livello is None

    @property
    def livello_esteso(self) -> str:
        if self.livello_mancante:
            testo = etichetta_livello(LIVELLO_TIROCINANTE)
            return f"{testo} (non indicato nell'autorizzazione)"
        return etichetta_livello(self.livello)

    @property
    def ingresso_esteso(self) -> str:
        return str(self.ingresso) if self.ingresso is not None else "Non indicato"

    @property
    def unita(self) -> list[str]:
        """Unità e branca di ogni incarico; il gruppo solo se non è quello di
        censimento (D-34)."""
        voci = []
        for i in self.incarichi:
            voce = f"{etichetta_unita(i.codice_unita, i.nome_unita)}, {i.get_branca_display()}"
            if i.gruppo_servizio_id != self.censimento.gruppo_id:
                voce += f" - {i.gruppo_servizio.nome}"
            voci.append(voce)
        voci += [f"Incarico esterno: {e.descrizione}" for e in self.esterni]
        # Due funzioni nella stessa unità sono una voce sola.
        return list(dict.fromkeys(voci))


def _anno_di_ingresso(censimento: CensimentoCapo, confermato: CensimentoCapo | None) -> int | None:
    """Vale la ricerca soci; se manca, l'autorizzazione. Solo un anno di quattro
    cifre: ogni altro valore vale «non indicato»."""
    for c in (confermato, censimento):
        if c is not None and _RE_ANNO.fullmatch(c.ingresso_coca):
            return int(c.ingresso_coca)
    return None


def _classifica(
    censimento: CensimentoCapo,
    confermato: CensimentoCapo | None,
    decisione: DecisioneTirocinio | None,
    anno: int,
) -> Riga:
    """La tabella di D-76. `confermato` è l'ultimo censimento arrivato dalla
    ricerca soci, `decisione` quella non annullata."""
    if (
        decisione is not None
        and decisione.stato == DecisioneTirocinio.Stato.IN_CORSO
        and decisione.anno_scout != anno
    ):
        decisione = None
    livello = censimento.livello_foca
    if livello is None and confermato is not None:
        livello = confermato.livello_foca
    ingresso = _anno_di_ingresso(censimento, confermato)
    recente = ingresso is not None and ingresso >= anno
    a_mano = censimento.provvisorio and censimento.livello_foca_manuale

    sezione: Sezione | None = None
    if decisione is not None and decisione.stato == DecisioneTirocinio.Stato.COMPLETATO:
        sezione = Sezione.COMPLETATI
    elif confermato is None and not a_mano:
        if livello == LIVELLO_TIROCINANTE and recente:
            sezione = Sezione.TIROCINANTI
        elif livello in (None, LIVELLO_TIROCINANTE):
            sezione = Sezione.DA_VERIFICARE
    elif livello == LIVELLO_TIROCINANTE:
        if confermato is None or decisione is not None or recente:
            sezione = Sezione.TIROCINANTI
        else:
            sezione = Sezione.POTENZIALI
    correggibile = a_mano or (confermato is None and sezione == Sezione.TIROCINANTI)
    return Riga(censimento, sezione, livello, ingresso, decisione, correggibile)


def _righe(censimenti: models.QuerySet[CensimentoCapo], anno: int) -> list[Riga]:
    """Chi sta in una sezione o si può ancora correggere, fra questi ultimi
    censimenti. Tre query, quanti che siano i capi."""
    codici = censimenti.order_by().values("capo_id")
    confermati = {
        c.capo_id: c
        for c in CensimentoCapo.objects.confermati()
        .filter(capo_id__in=codici)
        .order_by("capo_id", "-anno_scout")
        .distinct("capo_id")
    }
    decisioni = {
        d.capo_id: d
        for d in DecisioneTirocinio.objects.filter(capo_id__in=codici, annullata_il__isnull=True)
    }
    righe = [
        _classifica(c, confermati.get(c.capo_id), decisioni.get(c.capo_id), anno)
        for c in censimenti.select_related("capo", "gruppo").order_by(
            "gruppo__nome", "capo__cognome", "capo__nome", "capo_id"
        )
    ]
    return [r for r in righe if r.sezione is not None or r.correggibile]


@dataclass
class Elenco:
    anno: int
    perimetro: Perimetro
    righe: list[Riga]

    @property
    def etichetta_anno(self) -> str:
        return f"{self.anno - 1}/{self.anno}"

    def della_sezione(self, sezione: Sezione) -> list[Riga]:
        return [r for r in self.righe if r.sezione == sezione]

    @property
    def ancora_correggibili(self) -> list[Riga]:
        """Un livello indicato a mano, o preso dall'autorizzazione, può essere
        sbagliato: resta correggibile finché non arriva la ricerca soci, anche per chi è uscito dall'elenco.
        """
        return [r for r in self.righe if r.correggibile]


def elenco(utente: Utente) -> Elenco:
    suo = _perimetro_richiesto(utente)
    anno = anno_scout_corrente()
    censimenti = ultimi_censimenti(anno)
    if suo.gruppi is not None:
        censimenti = censimenti.filter(gruppo_id__in=suo.gruppi)
    righe = _righe(censimenti, anno)
    incarichi = incarichi_in_vigore([r.censimento.capo_id for r in righe], anno)
    esterni: dict[str, list[IncaricoEsterno]] = {}
    for esterno in IncaricoEsterno.objects.in_vigore(anno):
        esterni.setdefault(esterno.capo_id, []).append(esterno)
    for riga in righe:
        riga.incarichi = incarichi.get(riga.censimento.capo_id, [])
        riga.esterni = esterni.get(riga.censimento.capo_id, [])
    return Elenco(anno, suo, righe)


# --- Azioni -----------------------------------------------------------------


def _riga_bloccata(utente: Utente, codice_socio: str, *, per_decidere: bool) -> Riga:
    """Da chiamare in una transazione: serializza le azioni sulla stessa persona."""
    suo = _perimetro_richiesto(utente)
    if per_decidere and not suo.decide:
        raise PermissionDenied("Sul tirocinio decidono Segreteria, RdZ e incaricati Fo.Ca.")
    anno = anno_scout_corrente()
    list(Capo.objects.select_for_update().filter(pk=codice_socio))
    censimenti = ultimi_censimenti(anno).filter(capo_id=codice_socio)
    censimento = censimenti.first()
    if suo.gruppi is not None and (censimento is None or not suo.comprende(censimento)):
        raise PermissionDenied("Questa persona non è censita nel tuo gruppo.")
    righe = _righe(censimenti, anno)
    if not righe:
        raise ValidationError(_NON_PIU_QUI)
    return righe[0]


def _annulla(decisione: DecisioneTirocinio, utente: Utente) -> None:
    decisione.annullata_da = utente
    decisione.annullata_il = timezone.now()
    decisione.save(update_fields=["annullata_da", "annullata_il"])


def _decidi(
    utente: Utente, riga: Riga, stato: str, data_completamento: datetime.date | None = None
) -> DecisioneTirocinio:
    """Una nuova decisione annulla la precedente, anche di un anno passato."""
    for precedente in DecisioneTirocinio.objects.filter(capo=riga.capo, annullata_il__isnull=True):
        _annulla(precedente, utente)
    decisione = DecisioneTirocinio(
        capo=riga.capo,
        stato=stato,
        anno_scout=anno_scout_corrente(),
        data_completamento=data_completamento,
        decisa_da=utente,
    )
    decisione.full_clean()
    decisione.save()
    return decisione


@transaction.atomic
def segna_completato(
    utente: Utente, codice_socio: str, data: datetime.date | None
) -> DecisioneTirocinio:
    """Non cambia il livello Fo.Ca.: quello arriva dalla ricerca soci."""
    riga = _riga_bloccata(utente, codice_socio, per_decidere=True)
    if data is None:
        raise ValidationError("Indica la data in cui il tirocinio è stato completato.")
    if data > timezone.localdate():
        raise ValidationError("La data di completamento non può essere futura.")
    if riga.sezione not in (Sezione.TIROCINANTI, Sezione.POTENZIALI):
        raise ValidationError(_NON_PIU_QUI)
    return _decidi(utente, riga, DecisioneTirocinio.Stato.COMPLETATO, data)


@transaction.atomic
def segna_in_corso(utente: Utente, codice_socio: str) -> DecisioneTirocinio:
    """Vale per l'anno in corso: il prossimo la persona torna fra i potenziali."""
    riga = _riga_bloccata(utente, codice_socio, per_decidere=True)
    if riga.sezione != Sezione.POTENZIALI:
        raise ValidationError(_NON_PIU_QUI)
    return _decidi(utente, riga, DecisioneTirocinio.Stato.IN_CORSO)


@transaction.atomic
def annulla_decisione(utente: Utente, codice_socio: str, decisione_id: int | None) -> None:
    """`decisione_id` è quella che l'utente ha davanti: se intanto ne è stata presa
    un'altra non si annulla quella."""
    riga = _riga_bloccata(utente, codice_socio, per_decidere=True)
    if riga.sezione is None or riga.decisione is None or riga.decisione.pk != decisione_id:
        raise ValidationError(_NON_PIU_QUI)
    _annulla(riga.decisione, utente)


def _imposta_livello(utente: Utente, riga: Riga, livello: int) -> None:
    # Rilegge il censimento: un import può averlo appena confermato.
    censimento = CensimentoCapo.objects.select_for_update().get(pk=riga.censimento.pk)
    if not censimento.provvisorio:
        raise ValidationError(_NON_PIU_QUI)
    prima = censimento.livello_foca, censimento.livello_foca_manuale
    censimento.livello_foca = livello
    censimento.livello_foca_manuale = True
    censimento.save(update_fields=["livello_foca", "livello_foca_manuale"])
    # Voce mirata: registrare tutto `CensimentoCapo` riempirebbe il registro a
    # ogni import.
    LogEntry.objects.log_create(
        censimento,
        action=LogEntry.Action.UPDATE,
        changes={
            "livello_foca": [str(prima[0]), str(livello)],
            "livello_foca_manuale": [str(prima[1]), "True"],
        },
        actor=utente,
        actor_email=utente.email,
    )


@transaction.atomic
def conferma_tirocinante(utente: Utente, codice_socio: str) -> None:
    riga = _riga_bloccata(utente, codice_socio, per_decidere=False)
    if riga.sezione != Sezione.DA_VERIFICARE:
        raise ValidationError(_NON_PIU_QUI)
    _imposta_livello(utente, riga, LIVELLO_TIROCINANTE)


@transaction.atomic
def correggi_livello(utente: Utente, codice_socio: str, livello: int | None) -> None:
    riga = _riga_bloccata(utente, codice_socio, per_decidere=False)
    if livello is None or not livello_noto(livello):
        raise ValidationError("Scegli un livello Fo.Ca. dall'elenco.")
    if riga.sezione != Sezione.DA_VERIFICARE and not riga.correggibile:
        raise ValidationError(_NON_PIU_QUI)
    _imposta_livello(utente, riga, livello)


# --- PDF ed Excel -----------------------------------------------------------

INTESTAZIONI = [
    "Codice socio",
    "Cognome",
    "Nome",
    "Gruppo",
    "Unità e branca",
    "Livello Fo.Ca.",
    "Ingresso in Co.Ca.",
    "Stato",
]


@dataclass(frozen=True)
class FileEsportato:
    nome: str
    tipo: str
    contenuto: bytes


def _celle(riga: Riga) -> list[str]:
    """Mai recapiti."""
    return [
        riga.capo.codice_socio,
        riga.capo.cognome,
        riga.capo.nome,
        riga.censimento.gruppo.nome,
        "; ".join(riga.unita) or "Nessun incarico",
        riga.livello_esteso,
        riga.ingresso_esteso,
        riga.stato,
    ]


def _pdf(dati: Elenco, scelta: Scelta, celle: list[list[str]]) -> bytes:
    from weasyprint import HTML

    contesto = {
        "etichetta_anno": dati.etichetta_anno,
        "solo_confermati": scelta == Scelta.CONFERMATI,
        "intestazioni": INTESTAZIONI,
        "righe": celle,
        "generato_il": timezone.localtime(),
        **contesto_carta_intestata(),
    }
    return HTML(string=render_to_string("anagrafica/tirocinanti_pdf.html", contesto)).write_pdf()


def _excel(celle: list[list[str]]) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    cartella = Workbook()
    foglio = cartella.active
    assert foglio is not None
    foglio.title = "Tirocinanti"
    foglio.append(INTESTAZIONI)
    for cella in foglio[1]:
        cella.font = Font(bold=True)
    for riga in celle:
        foglio.append([testo_innocuo(v) for v in riga])
    foglio.freeze_panes = "A2"
    for colonna in foglio.columns:
        massimo = max(len(str(c.value or "")) for c in colonna)
        foglio.column_dimensions[colonna[0].column_letter].width = min(massimo + 2, 60)
    uscita = io.BytesIO()
    cartella.save(uscita)
    return uscita.getvalue()


def esporta(utente: Utente, formato: Formato, scelta: Scelta = Scelta.CONFERMATI) -> FileEsportato:
    """Stesso perimetro della pagina, una riga per persona. Ogni esportazione
    resta nel registro (D-23)."""
    dati = elenco(utente)
    righe = [r for s in SEZIONI_ESPORTATE[scelta] for r in dati.della_sezione(s)]
    celle = [_celle(r) for r in righe]
    if formato == Formato.PDF:
        tipo, contenuto = "application/pdf", _pdf(dati, scelta, celle)
    else:
        tipo = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        contenuto = _excel(celle)
    gruppi = sorted(dati.perimetro.gruppi or [])
    dove = "tutta la Zona" if dati.perimetro.gruppi is None else f"gruppo {', '.join(gruppi)}"
    EsportazioneAnagrafica.objects.create(
        utente=utente,
        anno_scout=dati.anno,
        filtri={
            "descrizione": f"Tirocinanti, {scelta.label.lower()}, {dove}, {formato.label}",
            "elenco": "tirocinanti",
            "scelta": scelta.value,
            "gruppo": gruppi,
            "formato": formato.value,
        },
        profilo_colonne=ProfiloColonneEsportazione.MINIMO,
        numero_righe=len(righe),
        numero_capi=len(righe),
    )
    nome = f"tirocinanti_{dati.anno}{'_tutti' if scelta == Scelta.TUTTI else ''}.{formato.value}"
    return FileEsportato(nome, tipo, contenuto)
