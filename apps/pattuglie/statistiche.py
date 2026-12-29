"""Statistiche di presenza (D-72). Una percentuale è sempre il totale delle
presenze diviso il totale delle convocazioni, mai la media delle percentuali: chi
è stato convocato una volta sola non pesa quanto chi lo è stato dieci volte.

Contano solo le riunioni svolte, con la regola degli IABZ (`presenze.effettive`).
Gli eventi non hanno presenze."""

from __future__ import annotations

import datetime
import io
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import Decimal

from django.core.exceptions import PermissionDenied
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.formats import date_format

from apps.accounts.models import Utente
from apps.anagrafica.models import Capo
from apps.core.excel import testo_innocuo
from apps.core.pdf import contesto_carta_intestata
from apps.organizzazione.models import Gruppo, anno_scout_corrente

from . import composizione
from .models import ISTITUZIONALI, Appuntamento, Organo, Presenza, StatoAppuntamento, TipoOrgano
from .permessi import (
    capo_collegato,
    gruppi_da_capogruppo,
    organi_di_un_altro_ruolo,
    puo_gestire,
    vede_tutta_la_zona,
)
from .presenze import Effettiva, capigruppo, effettive
from .riunioni import dell_anno


@dataclass
class Conteggio:
    presenti: int = 0
    convocati: int = 0

    def aggiungi(self, presente: bool) -> None:
        self.convocati += 1
        self.presenti += presente

    @property
    def percentuale(self) -> Decimal | None:
        if not self.convocati:
            return None
        return Decimal(self.presenti * 100) / Decimal(self.convocati)


@dataclass
class RigaCapo:
    capo: Capo
    perche: str
    celle: list[Conteggio]
    totale: Conteggio


@dataclass
class Colonna:
    """Una pattuglia: i capi del quadro e, per confronto, tutta la Zona."""

    organo: Organo
    propri: Conteggio = field(default_factory=Conteggio)
    zona: Conteggio = field(default_factory=Conteggio)
    riunioni: int = 0


@dataclass
class Mese:
    primo: datetime.date
    propri: Conteggio = field(default_factory=Conteggio)
    zona: Conteggio = field(default_factory=Conteggio)

    @property
    def etichetta(self) -> str:
        return date_format(self.primo, "M").lower()


@dataclass
class Istituzionale:
    """Consiglio, Comitato o Allargato: presenze contate, non in percentuale."""

    organo: Organo
    riunioni: int
    righe: list[tuple[Capo, Conteggio]]


@dataclass
class Quadro:
    titolo: str
    anno: int
    colonne: list[Colonna]
    righe: list[RigaCapo]
    mesi: list[Mese]
    riunioni: list[tuple[Appuntamento, Conteggio]]
    totale: Conteggio
    totale_zona: Conteggio
    # Falso quando i «propri» capi sono già tutta la Zona.
    confronto: bool
    gruppi: list[tuple[Gruppo, Conteggio]] = field(default_factory=list)
    istituzionali: list[Istituzionale] = field(default_factory=list)
    in_pattuglia: int | None = None
    quanti_capi: int | None = None

    @property
    def etichetta_anno(self) -> str:
        return f"{self.anno - 1}/{self.anno}"


def _presenze(anno: int, organi: Iterable[Organo]) -> list[Effettiva]:
    riunioni = dell_anno(
        Appuntamento.objects.filter(organo__in=organi, stato=StatoAppuntamento.SVOLTA), anno
    )
    return effettive(
        Presenza.objects.filter(appuntamento__in=riunioni)
        .select_related("appuntamento__organo", "capo")
        .order_by("appuntamento__inizio", "capo__cognome", "capo__nome")
    )


def _mesi(anno: int, dati: list[Effettiva], propri: set[str] | None) -> list[Mese]:
    """Da ottobre al mese dell'ultima riunione."""
    if not dati:
        return []
    ultimo = max(e.presenza.appuntamento.giorno for e in dati)
    mesi: dict[tuple[int, int], Mese] = {}
    for numero in range(12):
        primo = datetime.date(anno - 1 if numero < 3 else anno, (numero + 9) % 12 + 1, 1)
        if primo <= ultimo:
            mesi[primo.year, primo.month] = Mese(primo)
    for e in dati:
        giorno = e.presenza.appuntamento.giorno
        mese = mesi[giorno.year, giorno.month]
        mese.zona.aggiungi(e.presente)
        if propri is None or e.presenza.capo_id in propri:
            mese.propri.aggiungi(e.presente)
    return list(mesi.values())


def _quadro(
    titolo: str,
    anno: int,
    organi: list[Organo],
    propri: dict[str, set[str]] | None,
    *,
    sempre: Iterable[Capo] = (),
) -> Quadro:
    """`propri`: i capi del quadro e perché; None per tutti. `sempre`: capi da
    mostrare anche se non ancora convocati."""
    dati = _presenze(anno, organi)
    colonne = {o.pk: Colonna(o) for o in organi}
    celle: dict[str, dict[int, Conteggio]] = defaultdict(lambda: defaultdict(Conteggio))
    capi = {c.pk: c for c in sempre}
    per_riunione: dict[int, tuple[Appuntamento, Conteggio]] = {}
    riunioni: dict[int, set[int]] = defaultdict(set)
    totale, zona = Conteggio(), Conteggio()
    for e in dati:
        p, a = e.presenza, e.presenza.appuntamento
        colonna = colonne[a.organo_id]
        riunioni[a.organo_id].add(a.pk)
        zona.aggiungi(e.presente)
        colonna.zona.aggiungi(e.presente)
        if propri is not None and p.capo_id not in propri:
            continue
        capi[p.capo_id] = p.capo
        totale.aggiungi(e.presente)
        colonna.propri.aggiungi(e.presente)
        celle[p.capo_id][a.organo_id].aggiungi(e.presente)
        per_riunione.setdefault(a.pk, (a, Conteggio()))[1].aggiungi(e.presente)
    righe = []
    for capo in sorted(capi.values(), key=lambda c: (c.cognome.lower(), c.nome.lower())):
        conteggi = [celle[capo.pk][o.pk] for o in organi]
        righe.append(
            RigaCapo(
                capo,
                " e ".join(sorted(propri.get(capo.pk, ()))) if propri is not None else "",
                conteggi,
                Conteggio(sum(c.presenti for c in conteggi), sum(c.convocati for c in conteggi)),
            )
        )
    for pk, colonna in colonne.items():
        colonna.riunioni = len(riunioni[pk])
    return Quadro(
        titolo=titolo,
        anno=anno,
        colonne=list(colonne.values()),
        righe=righe,
        mesi=_mesi(anno, dati, None if propri is None else set(propri)),
        riunioni=list(per_riunione.values()),
        totale=totale,
        totale_zona=zona,
        confronto=propri is not None,
    )


def _pattuglie() -> list[Organo]:
    return list(Organo.objects.filter(tipo__in=[TipoOrgano.BRANCA, TipoOrgano.INCARICO]))


def _istituzionale(organo: Organo, anno: int, solo: set[str] | None = None) -> Istituzionale:
    dati = _presenze(anno, [organo])
    per_capo: dict[str, tuple[Capo, Conteggio]] = {}
    if solo:
        # Anche chi non è stato ancora convocato.
        per_capo = {
            c.pk: (c, Conteggio())
            for c in Capo.objects.filter(pk__in=solo).order_by("cognome", "nome")
        }
    for e in dati:
        if solo is None or e.presenza.capo_id in solo:
            capo = e.presenza.capo
            per_capo.setdefault(capo.pk, (capo, Conteggio()))[1].aggiungi(e.presente)
    righe = sorted(per_capo.values(), key=lambda r: (r[0].cognome.lower(), r[0].nome.lower()))
    return Istituzionale(organo, len({e.presenza.appuntamento_id for e in dati}), righe)


# --- I quadri, ciascuno con il suo controllo di accesso --------------------


def cruscotto_gruppo(utente: Utente, gruppo: Gruppo, anno: int) -> Quadro:
    """Per il capogruppo: i propri capi (censiti o in servizio) e la Zona."""
    if not (vede_tutta_la_zona(utente) or gruppo.codice in gruppi_da_capogruppo(utente)):
        raise PermissionDenied
    propri = composizione.capi_dei_gruppi([gruppo.codice])
    pattuglie = _pattuglie()
    in_pattuglia: dict[str, Capo] = {}
    for organo in pattuglie:
        for c in composizione.componenti_al(organo, timezone.localdate()):
            if c.capo.pk in propri:
                in_pattuglia[c.capo.pk] = c.capo
    quadro = _quadro(
        f"Gruppo {gruppo.nome}",
        anno,
        pattuglie,
        propri,
        sempre=in_pattuglia.values() if anno == anno_scout_corrente() else (),
    )
    quadro.in_pattuglia, quadro.quanti_capi = len(in_pattuglia), len(propri)
    consiglio = Organo.objects.get(tipo=TipoOrgano.CONSIGLIO)
    quadro.istituzionali = [_istituzionale(consiglio, anno, capigruppo([gruppo.codice]))]
    return quadro


def quadro_zona(utente: Utente, anno: int) -> Quadro:
    if not vede_tutta_la_zona(utente):
        raise PermissionDenied
    pattuglie = _pattuglie()
    quadro = _quadro("Tutta la Zona", anno, pattuglie, None)
    per_capo = {r.capo.pk: r.totale for r in quadro.righe}
    for gruppo in Gruppo.objects.attivi(anno).order_by("nome"):
        if gruppo.is_comitato_zona:
            continue
        conteggi = [
            per_capo[capo]
            for capo in composizione.capi_dei_gruppi([gruppo.codice])
            if capo in per_capo
        ]
        quadro.gruppi.append(
            (
                gruppo,
                Conteggio(sum(c.presenti for c in conteggi), sum(c.convocati for c in conteggi)),
            )
        )
    quadro.istituzionali = [
        _istituzionale(o, anno)
        for o in Organo.objects.filter(tipo__in=ISTITUZIONALI).order_by("-tipo")
    ]
    return quadro


def statistiche_organo(utente: Utente, organo: Organo, anno: int) -> Quadro:
    """Per chi gestisce la pattuglia: i suoi componenti."""
    if not (vede_tutta_la_zona(utente) or puo_gestire(utente, organo)):
        raise PermissionDenied
    return _quadro(organo.nome, anno, [organo], None)


@dataclass
class MiePresenze:
    organo: Organo
    conteggio: Conteggio
    riunioni: list[Effettiva]


def mie_presenze(utente: Utente, anno: int) -> list[MiePresenze]:
    capo = capo_collegato(utente)
    if capo is None:
        return []
    per_organo: dict[int, MiePresenze] = {}
    riunioni = dell_anno(Appuntamento.objects.filter(stato=StatoAppuntamento.SVOLTA), anno)
    for e in effettive(
        Presenza.objects.filter(capo=capo, appuntamento__in=riunioni)
        .exclude(appuntamento__organo__in=organi_di_un_altro_ruolo(utente))
        .select_related("appuntamento__organo", "capo")
        .order_by("-appuntamento__inizio")
    ):
        organo = e.presenza.appuntamento.organo
        mie = per_organo.setdefault(organo.pk, MiePresenze(organo, Conteggio(), []))
        mie.conteggio.aggiungi(e.presente)
        mie.riunioni.append(e)
    return sorted(per_organo.values(), key=lambda m: m.organo.nome)


# --- Grafici SVG -----------------------------------------------------------

LARGHEZZA, ALTEZZA = 640, 220
# Il disegno per il telefono: largo quanto lo schermo, così le scritte non si rimpiccioliscono.
LARGHEZZA_STRETTA = 340
SINISTRA, DESTRA, ALTO, BASSO = 44, 60, 16, 28


@dataclass(frozen=True)
class Punto:
    x: float
    y: float
    descrizione: str


@dataclass(frozen=True)
class Linea:
    nome: str
    punti: list[Punto]
    tratteggiata: bool
    y_nome: float

    @property
    def polilinea(self) -> str:
        return " ".join(f"{p.x},{p.y}" for p in self.punti)

    @property
    def x_nome(self) -> float:
        return self.punti[-1].x + 8


@dataclass(frozen=True)
class GraficoMesi:
    linee: list[Linea]
    griglia: list[tuple[int, float, float]]
    mesi: list[tuple[float, str]]
    larghezza: int = LARGHEZZA
    altezza: int = ALTEZZA
    x_inizio: int = SINISTRA
    x_fine: int = LARGHEZZA - DESTRA
    x_valori: int = SINISTRA - 6
    y_mesi: int = ALTEZZA - 10


def _y(percentuale: Decimal | int) -> float:
    return round(ALTO + (ALTEZZA - ALTO - BASSO) * (1 - float(percentuale) / 100), 1)


def _numero(percentuale: Decimal) -> str:
    return f"{percentuale:.0f}%"


def grafico_mesi(quadro: Quadro, *, stretto: bool = False) -> GraficoMesi | None:
    """Una linea per i capi del quadro e una tratteggiata per la Zona. I mesi
    senza riunioni non hanno un punto."""
    if sum(m.zona.convocati > 0 for m in quadro.mesi) < 2:
        return None
    larghezza = LARGHEZZA_STRETTA if stretto else LARGHEZZA
    passo = (larghezza - SINISTRA - DESTRA) / (len(quadro.mesi) - 1)
    ascisse = [round(SINISTRA + i * passo, 1) for i in range(len(quadro.mesi))]
    serie = [("Gruppo" if quadro.confronto else "Presenze", "propri", False)]
    if quadro.confronto:
        serie.append(("Zona", "zona", True))
    linee: list[Linea] = []
    for nome, campo, tratteggiata in serie:
        punti = []
        for x, mese in zip(ascisse, quadro.mesi, strict=True):
            conteggio: Conteggio = getattr(mese, campo)
            if conteggio.percentuale is not None:
                punti.append(
                    Punto(
                        x,
                        _y(conteggio.percentuale),
                        f"{nome}, {date_format(mese.primo, 'F Y').lower()}: "
                        f"{_numero(conteggio.percentuale)} "
                        f"({conteggio.presenti} su {conteggio.convocati})",
                    )
                )
        if not punti:
            continue
        y_nome = punti[-1].y + 3
        if linee and abs(linee[0].y_nome - y_nome) < 12:
            # I due nomi a fine linea non si devono coprire.
            y_nome = linee[0].y_nome + (12 if y_nome >= linee[0].y_nome else -12)
        linee.append(Linea(nome, punti, tratteggiata, round(y_nome, 1)))
    return GraficoMesi(
        linee=linee,
        griglia=[(v, _y(v), _y(v) + 3) for v in range(0, 101, 25)],
        mesi=[(x, m.etichetta) for x, m in zip(ascisse, quadro.mesi, strict=True)],
        larghezza=larghezza,
        x_fine=larghezza - DESTRA,
    )


@dataclass(frozen=True)
class BarraPattuglia:
    nome: str
    y: float
    larghezza: float
    x_zona: float | None
    valore: str
    descrizione: str
    sopra: bool

    @property
    def y_testo(self) -> float:
        return self.y + 11

    @property
    def y_tacca(self) -> float:
        return self.y - 3

    @property
    def y_nome(self) -> float:
        """Sul telefono il nome sta sopra la barra."""
        return self.y - 6


@dataclass(frozen=True)
class GraficoPattuglie:
    barre: list[BarraPattuglia]
    altezza: int
    larghezza: int = LARGHEZZA
    x_inizio: int = 190
    utile: int = 360
    x_nomi: int = 182
    x_valori: int = 558
    stretto: bool = False


def grafico_pattuglie(quadro: Quadro, *, stretto: bool = False) -> GraficoPattuglie | None:
    """Per ogni pattuglia la barra è il quadro, la tacca la media di Zona. La
    versione stretta, per il telefono, ha il nome sopra la barra."""
    x_inizio, utile = (0, 290) if stretto else (190, 360)
    primo, riga = (22, 40) if stretto else (8, 26)
    barre: list[BarraPattuglia] = []
    for c in quadro.colonne:
        propria, zona = c.propri.percentuale, c.zona.percentuale
        if propria is None:
            continue
        descrizione = f"{c.organo.nome}: {_numero(propria)}"
        if quadro.confronto and zona is not None:
            descrizione += f", media di Zona {_numero(zona)}"
        barre.append(
            BarraPattuglia(
                nome=c.organo.nome.removeprefix("Pattuglia "),
                y=primo + len(barre) * riga,
                larghezza=round(utile / 100 * float(propria), 1),
                x_zona=(
                    round(x_inizio + utile / 100 * float(zona), 1)
                    if quadro.confronto and zona is not None
                    else None
                ),
                valore=_numero(propria),
                descrizione=descrizione,
                sopra=not quadro.confronto or zona is None or propria >= zona,
            )
        )
    if not barre:
        return None
    altezza = primo + len(barre) * riga
    if not stretto:
        return GraficoPattuglie(barre, altezza)
    return GraficoPattuglie(
        barre,
        altezza,
        larghezza=LARGHEZZA_STRETTA,
        x_inizio=x_inizio,
        utile=utile,
        x_nomi=0,
        x_valori=utile + 8,
        stretto=True,
    )


# --- PDF ed Excel ----------------------------------------------------------


def contesto(quadro: Quadro, colore: str) -> dict:
    confronta = len(quadro.colonne) > 1
    return {
        "q": quadro,
        "grafico_mesi": grafico_mesi(quadro),
        "grafico_pattuglie": grafico_pattuglie(quadro) if confronta else None,
        "grafico_mesi_stretto": grafico_mesi(quadro, stretto=True),
        "grafico_pattuglie_stretto": (
            grafico_pattuglie(quadro, stretto=True) if confronta else None
        ),
        "colore": colore,
    }


def genera_pdf(quadro: Quadro) -> bytes:
    from weasyprint import HTML

    html = render_to_string(
        "pattuglie/statistiche_pdf.html",
        {
            **contesto(quadro, "#5C5291"),
            "generato_il": timezone.localtime(),
            **contesto_carta_intestata(),
        },
    )
    return HTML(string=html).write_pdf()


def genera_excel(quadro: Quadro) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    cartella = Workbook()

    def foglio(titolo: str, intestazione: list[str], righe: Iterable[list]) -> None:
        f = cartella.create_sheet(titolo)
        f.append(intestazione)
        for cella in f[1]:
            cella.font = Font(bold=True)
        for riga in righe:
            f.append([testo_innocuo(v) if isinstance(v, str) else v for v in riga])
            for cella in f[f.max_row]:
                if isinstance(cella.value, Decimal):
                    cella.number_format = "0%"
        f.freeze_panes = "A2"
        for colonna in f.columns:
            lettera = colonna[0].column_letter
            massimo = max(len(str(c.value or "")) for c in colonna)
            f.column_dimensions[lettera].width = min(massimo + 2, 45)

    def quota(c: Conteggio) -> Decimal | None:
        return None if c.percentuale is None else c.percentuale / 100

    def dati(c: Conteggio) -> list:
        return [c.presenti, c.convocati, quota(c)]

    assert cartella.active is not None
    cartella.remove(cartella.active)
    tre = ["Presenze", "Convocazioni", "Percentuale"]
    nomi = [c.organo.nome for c in quadro.colonne]
    perche = ["Contato perché"] if quadro.confronto else []
    righe = [
        [r.capo.cognome, r.capo.nome]
        + ([r.perche] if quadro.confronto else [])
        + [quota(c) for c in r.celle]
        + dati(r.totale)
        for r in quadro.righe
    ]
    foglio("Capi", ["Cognome", "Nome", *perche, *nomi, *tre], righe)
    confronto = ["Presenze Zona", "Convocazioni Zona", "Percentuale Zona"]
    in_piu = confronto if quadro.confronto else []
    foglio(
        "Pattuglie",
        ["Pattuglia", "Riunioni svolte", *tre, *in_piu],
        [
            [c.organo.nome, c.riunioni, *dati(c.propri), *(dati(c.zona) if in_piu else [])]
            for c in quadro.colonne
        ],
    )
    foglio(
        "Mesi",
        ["Mese", *tre, *in_piu],
        [
            [
                date_format(m.primo, "F Y"),
                *dati(m.propri),
                *(dati(m.zona) if in_piu else []),
            ]
            for m in quadro.mesi
        ],
    )
    foglio(
        "Riunioni",
        ["Giorno", "Pattuglia", "Riunione", *tre],
        [[f"{a.giorno:%d/%m/%Y}", a.organo.nome, a.titolo, *dati(c)] for a, c in quadro.riunioni],
    )
    if quadro.gruppi:
        foglio("Gruppi", ["Gruppo", *tre], [[g.nome, *dati(c)] for g, c in quadro.gruppi])
    for i in quadro.istituzionali:
        foglio(
            i.organo.nome,
            ["Cognome", "Nome", *tre],
            [[capo.cognome, capo.nome, *dati(c)] for capo, c in i.righe],
        )
    uscita = io.BytesIO()
    cartella.save(uscita)
    return uscita.getvalue()
