"""Unica fonte di verità sui permessi (CLAUDE.md): nessuna view deve interrogare
direttamente `Ruolo`/`Delega`, né derivare il perimetro operativo da
`Utente.gruppo`, che identifica solo l'account funzionale (D-28/D-33)."""

import copy
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from django.db.models import Q, QuerySet
from django.utils import timezone

from apps.organizzazione.models import Gruppo

from .models import Delega, Ruolo, Utente

# Ruoli il cui perimetro è l'intera Zona (tutti i gruppi attivi), per contrasto
# con CG il cui perimetro è il solo gruppo assegnato al ruolo.
RUOLI_PERIMETRO_ZONA = frozenset(
    {
        Ruolo.Tipo.ADMIN,
        Ruolo.Tipo.SEGRETERIA,
        Ruolo.Tipo.RDZ,
        Ruolo.Tipo.AEZ,
        Ruolo.Tipo.MCZ,
        Ruolo.Tipo.CGZ,
        Ruolo.Tipo.IABZ,
        Ruolo.Tipo.ISZ,
    }
)


@dataclass(frozen=True)
class RuoloEffettivo:
    tipo: str
    gruppo: Gruppo | None
    branca: str
    settore: str
    is_delega: bool
    ruolo: Ruolo

    @property
    def chiave(self) -> str:
        """Identifica il ruolo come scelta di «Cambia ruolo» (D-73): due `Ruolo`
        uguali per tipo, perimetro e provenienza sono la stessa scelta. Il
        settore, testo libero, sta in fondo per non creare ambiguità."""
        provenienza = "delega" if self.is_delega else "diretto"
        gruppo = self.ruolo.gruppo_id or ""
        return ":".join((self.tipo, provenienza, gruppo, self.branca, self.settore))

    @property
    def segue_rdz(self) -> bool:
        """Il CG di E9001 che nasce dall'RdZ diretto (D-35)."""
        return (
            self.tipo == Ruolo.Tipo.CG
            and not self.is_delega
            and self.ruolo.origine == Ruolo.Origine.DERIVATO
            and self.gruppo is not None
            and self.gruppo.is_comitato_zona
        )


def ha_rdz_diretto(ruoli: Iterable[RuoloEffettivo]) -> bool:
    return any(r.tipo == Ruolo.Tipo.RDZ and not r.is_delega for r in ruoli)


def _non_scaduto(campo_data_fine: str, alla_data: date):
    return Q(**{f"{campo_data_fine}__isnull": True}) | Q(**{f"{campo_data_fine}__gte": alla_data})


def _in_vigore(ruolo: str, alla_data: date) -> Q:
    """Ruolo già iniziato e non scaduto: una nomina preparata in anticipo (D-72)
    crea un ruolo con `data_inizio` futura, che fino ad allora non conta.
    `ruolo` è il prefisso della relazione, vuoto su `Ruolo` stesso."""
    return Q(**{f"{ruolo}data_inizio__lte": alla_data}) & _non_scaduto(
        f"{ruolo}data_fine", alla_data
    )


def tutti_i_ruoli(utente: Utente, *, alla_data: date | None = None) -> list[RuoloEffettivo]:
    """Tutto ciò che l'utente possiede, qualunque ruolo stia usando: serve solo a
    ciò che non dipende dal ruolo in uso (D-73: secondo fattore, scelta del ruolo,
    deleghe da concedere). Per un permesso si usa `ruoli_effettivi()`.

    Unione dei ruoli diretti attivi, già iniziati e non scaduti e dei ruoli detenuti tramite
    delega attiva e non scaduta (D-04, D-28). La condizione sul ruolo di origine
    della delega realizza la revoca a cascata "lazy": se quel ruolo scade per
    data, la delega derivata smette di contare da sola, senza bisogno di
    scrivere Delega.attiva=False (la scrittura esplicita resta comunque
    necessaria per la revoca anticipata, vedi apps/accounts/deleghe.py)."""
    alla_data = alla_data or timezone.localdate()

    diretti = (
        Ruolo.objects.filter(utente=utente, attivo=True)
        .filter(_in_vigore("", alla_data))
        .select_related("gruppo")
    )
    effettivi = [RuoloEffettivo(r.tipo, r.gruppo, r.branca, r.settore, False, r) for r in diretti]

    deleghe = (
        Delega.objects.filter(delegato=utente, attiva=True, data_fine__gte=alla_data)
        .select_related("ruolo", "ruolo__gruppo")
        .filter(ruolo__attivo=True)
        .filter(_in_vigore("ruolo__", alla_data))
    )
    effettivi += [
        RuoloEffettivo(d.ruolo.tipo, d.ruolo.gruppo, d.ruolo.branca, d.ruolo.settore, True, d.ruolo)
        for d in deleghe
    ]
    return effettivi


def solo_in_uso(utente: Utente, ruoli: list[RuoloEffettivo]) -> list[RuoloEffettivo]:
    """Di `ruoli`, quelli del ruolo in uso (D-73). Se nel frattempo è stato
    revocato non resta nulla: mai la somma degli altri."""
    if utente.ruolo_in_uso is None:
        return ruoli
    in_uso = [r for r in ruoli if r.chiave == utente.ruolo_in_uso]
    if ha_rdz_diretto(in_uso):
        in_uso += [r for r in ruoli if r.segue_rdz]
    return in_uso


def ruoli_effettivi(utente: Utente, *, alla_data: date | None = None) -> list[RuoloEffettivo]:
    """I ruoli con cui l'utente sta operando: base di ogni permesso. Nelle pagine
    è solo il ruolo in uso (D-73), indicato da `RuoloInUsoMiddleware` sull'oggetto
    utente; senza (comandi, thread, link iCal) sono tutti. Sempre letti dal
    database: un ruolo revocato durante la richiesta smette subito di valere."""
    return solo_in_uso(utente, tutti_i_ruoli(utente, alla_data=alla_data))


def con_ruolo_in_uso(utente: Utente, chiave: str | None) -> Utente:
    """Copia di `utente` che opera con un altro ruolo, o con tutti se `None`:
    serve solo a chiedersi «con quel ruolo potrebbe?» senza riscrivere la regola.
    Non usarla per compiere un'azione."""
    copia = copy.copy(utente)
    copia.ruolo_in_uso = chiave
    return copia


def _opera_da_admin_diretto(utente: Utente) -> bool:
    return any(r.tipo == Ruolo.Tipo.ADMIN and not r.is_delega for r in ruoli_effettivi(utente))


def vale_da_superutente(utente: Utente) -> bool:
    """Unico punto per la scorciatoia `is_superuser` (D-73): vale se non c'è un
    ruolo in uso o se è ADMIN diretto, non mentre si opera, per esempio, da
    capogruppo. Non riguarda Django admin, che dipende da `is_staff`."""
    if not utente.is_superuser:
        return False
    return utente.ruolo_in_uso is None or _opera_da_admin_diretto(utente)


def tipi_ruolo_effettivi(utente: Utente) -> set[str]:
    """Tipi dei ruoli effettivi (diretti e da delega) di `utente`; un
    superuser vale come ADMIN anche senza `Ruolo` registrato. Unico punto per
    i controlli "ha uno di questi ruoli" dei moduli (Nota Spese, Assemblee)."""
    if vale_da_superutente(utente):
        return {Ruolo.Tipo.ADMIN}
    return {r.tipo for r in ruoli_effettivi(utente)}


def gruppi_visibili(utente: Utente, anno: int) -> QuerySet[Gruppo]:
    """Perimetro operativo dell'utente per `anno` (D-28): mai derivato da
    Utente.gruppo. Con un ruolo di perimetro Zona in uso, tutti i gruppi attivi
    per quell'anno; con un CG (diretto o per delega) il suo gruppo. Senza un ruolo
    in uso (D-73) vale l'unione."""
    ruoli = ruoli_effettivi(utente, alla_data=timezone.localdate())

    if any(r.tipo in RUOLI_PERIMETRO_ZONA for r in ruoli):
        return Gruppo.objects.attivi(anno)

    codici_cg = {r.gruppo.codice for r in ruoli if r.tipo == Ruolo.Tipo.CG and r.gruppo}
    return Gruppo.objects.attivi(anno).filter(codice__in=codici_cg)


def ha_perimetro_zona(utente: Utente) -> bool:
    """Vero se con il ruolo in uso vede tutti i gruppi."""
    return any(r.tipo in RUOLI_PERIMETRO_ZONA for r in ruoli_effettivi(utente))


def _e_admin_diretto(utente: Utente) -> bool:
    """ADMIN diretto (o superuser), mai per delega, e in uso (D-73) — condizione
    comune a `puo_impersonare()` e `puo_impersonare_qualcuno()` (D-27)."""
    return vale_da_superutente(utente) or _opera_da_admin_diretto(utente)


def puo_impersonare(*, hijacker: Utente, hijacked: Utente) -> bool:
    """Callback per HIJACK_PERMISSION_CHECK (D-27): solo chi opera da
    ADMIN, mai per delega: `_e_admin_diretto()` scarta i ruoli delegati."""
    if not hijacked or hijacker.pk == hijacked.pk:
        return False
    return _e_admin_diretto(hijacker)


def puo_impersonare_qualcuno(utente: Utente) -> bool:
    """Vero se l'utente potrebbe impersonarne almeno un altro (D-27): usato per
    decidere se mostrare la voce nel menu. L'autorizzazione sul singolo
    bersaglio resta `puo_impersonare()`, invocata da HIJACK_PERMISSION_CHECK
    ad ogni richiesta di hijack — questa funzione non la sostituisce."""
    return _e_admin_diretto(utente)


def utenti_con_ruoli(tipi, *, alla_data: date | None = None) -> QuerySet[Utente]:
    """Direzione inversa di `ruoli_effettivi()` (D-28): dato un insieme di
    tipi di ruolo, tutti gli utenti che li detengono in modo effettivo —
    diretto o per delega, entrambi attivi e non scaduti, stessa logica di
    `ruoli_effettivi()` applicata alla relazione inversa invece che iterando
    utente per utente. Usata da `apps/note_spese/report_gestori.py` (D-64)
    per i destinatari selezionati per categoria di ruolo."""
    alla_data = alla_data or timezone.localdate()
    diretti = Q(ruoli__tipo__in=tipi, ruoli__attivo=True) & _in_vigore("ruoli__", alla_data)
    per_delega = (
        Q(
            deleghe_ricevute__ruolo__tipo__in=tipi,
            deleghe_ricevute__attiva=True,
            deleghe_ricevute__data_fine__gte=alla_data,
            deleghe_ricevute__ruolo__attivo=True,
        )
    ) & _in_vigore("deleghe_ricevute__ruolo__", alla_data)
    return Utente.objects.filter(diretti | per_delega).distinct()
