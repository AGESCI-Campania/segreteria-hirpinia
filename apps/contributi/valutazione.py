"""Valutazione delle partecipazioni (D-11, D-12, §7 passo 3): le tipologie
non ad approvazione automatica sono valutate dal Comitato di Zona, con
facoltà di richiedere documentazione. Il gruppo che ha inserito la
partecipazione non può mai valutarla (CG escluso, conflitto di interesse) —
decisione confermata con l'utente in fase di pianificazione di M5."""

from __future__ import annotations

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone
from django_fsm import can_proceed

from apps.accounts.models import Ruolo, Utente
from apps.accounts.permessi import gruppi_visibili, ruoli_effettivi
from apps.core.invio_email import verifica_template
from apps.core.models import CodiceTemplateEmail

from .avvisi_email import avvisa_documenti_richiesti, avvisa_respinta
from .campagne import blocca_campagna
from .inserimento import verifica_gestione_partecipazioni
from .models import AllegatoPartecipazione, Partecipazione, StatoCampagna, StatoPartecipazione

RUOLI_VALUTAZIONE_PARTECIPAZIONI = frozenset(
    {Ruolo.Tipo.ADMIN, Ruolo.Tipo.SEGRETERIA, Ruolo.Tipo.RDZ, Ruolo.Tipo.MCZ}
)


def _verifica_ruolo_valutazione(utente: Utente) -> None:
    ruoli = ruoli_effettivi(utente)
    if not any(r.tipo in RUOLI_VALUTAZIONE_PARTECIPAZIONI for r in ruoli):
        raise PermissionDenied(
            f"{utente}: la valutazione delle partecipazioni è riservata a "
            "Segreteria, amministratori, Responsabili di Zona e Comitato, "
            "mai al gruppo che le ha inserite."
        )


def puo_valutare_partecipazioni(utente: Utente) -> bool:
    """Versione non-raising di `_verifica_ruolo_valutazione`, per decidere
    in UI se mostrare Approva/Respingi/Richiedi documenti: l'unico punto di
    verità per l'autorizzazione resta la funzione raising, invocata dai
    servizi target ad ogni richiesta."""
    ruoli = ruoli_effettivi(utente)
    return any(r.tipo in RUOLI_VALUTAZIONE_PARTECIPAZIONI for r in ruoli)


_GIA_FATTO = {
    StatoPartecipazione.APPROVATA: "Questa partecipazione è già stata approvata.",
    StatoPartecipazione.RESPINTA: "Questa partecipazione è già stata respinta.",
    StatoPartecipazione.DOCUMENTI_RICHIESTI: (
        "Per questa partecipazione i documenti sono già stati richiesti."
    ),
}


def _blocca_in_valutazione(partecipazione: Partecipazione) -> Partecipazione:
    """La partecipazione riletta e bloccata, con la sua campagna (sempre prima la
    campagna, come in `campagne.py`): due richieste insieme non fanno due volte
    la stessa cosa e la campagna non si chiude a metà di una valutazione."""
    campagna = blocca_campagna(partecipazione.campagna)
    if campagna.stato != StatoCampagna.IN_VALUTAZIONE:
        raise ValidationError(
            "La campagna non è in valutazione: nessuna valutazione è possibile ora."
        )
    return Partecipazione.objects.select_for_update().get(pk=partecipazione.pk)


def _verifica_transizione(partecipazione: Partecipazione, transizione) -> None:
    if not can_proceed(transizione):
        raise ValidationError(_GIA_FATTO[StatoPartecipazione(partecipazione.stato)])


@transaction.atomic
def approva_partecipazione(*, utente: Utente, partecipazione: Partecipazione) -> Partecipazione:
    _verifica_ruolo_valutazione(utente)
    partecipazione = _blocca_in_valutazione(partecipazione)
    _verifica_transizione(partecipazione, partecipazione.approva)
    partecipazione.approva()
    partecipazione.valutata_da = utente
    partecipazione.data_valutazione = timezone.now()
    partecipazione.full_clean(exclude=["stato"])
    partecipazione.save()
    return partecipazione


@transaction.atomic
def respingi_partecipazione(
    *, utente: Utente, partecipazione: Partecipazione, motivazione: str
) -> Partecipazione:
    _verifica_ruolo_valutazione(utente)
    partecipazione = _blocca_in_valutazione(partecipazione)
    if partecipazione.stato == StatoPartecipazione.APPROVATA:
        raise ValidationError(
            "Una partecipazione già approvata non può essere respinta dalla valutazione "
            "ordinaria (solo la disattivazione del gruppo può farlo)."
        )
    if not motivazione.strip():
        raise ValidationError("Un respingimento senza causale non è possibile, in nessun percorso.")
    _verifica_transizione(partecipazione, partecipazione.respingi)
    # Senza la causale nell'email il gruppo non saprebbe il perché.
    verifica_template(
        CodiceTemplateEmail.CONTRIBUTO_RESPINTA, cosa="Non si può respingere la partecipazione"
    )
    partecipazione.respingi()
    partecipazione.motivazione_respingimento = motivazione
    partecipazione.valutata_da = utente
    partecipazione.data_valutazione = timezone.now()
    partecipazione.full_clean(exclude=["stato"])
    partecipazione.save()
    avvisa_respinta(partecipazione)
    return partecipazione


@transaction.atomic
def richiedi_documenti(
    *, utente: Utente, partecipazione: Partecipazione, motivo: str
) -> Partecipazione:
    """Non tocca `valutata_da`/`data_valutazione`: quei campi tracciano l'esito
    finale (approvazione/respingimento), non la richiesta intermedia. `motivo`
    (quali documenti servono) si salva e arriva al gruppo per email."""
    _verifica_ruolo_valutazione(utente)
    partecipazione = _blocca_in_valutazione(partecipazione)
    _verifica_transizione(partecipazione, partecipazione.richiedi_documenti)
    if not motivo.strip():
        raise ValidationError("Indica quali documenti servono.")
    verifica_template(
        CodiceTemplateEmail.CONTRIBUTO_DOCUMENTI, cosa="Non si possono richiedere i documenti"
    )
    partecipazione.richiedi_documenti()
    partecipazione.motivo_documenti = motivo.strip()
    partecipazione.full_clean(exclude=["stato"])
    partecipazione.save()
    avvisa_documenti_richiesti(partecipazione, motivo)
    return partecipazione


@transaction.atomic
def carica_allegato(
    *, utente: Utente, partecipazione: Partecipazione, file, tipo: str = ""
) -> AllegatoPartecipazione:
    """Caricamento a cura del gruppo (o dello staff Zona) in risposta a una
    richiesta di documentazione (D-11): non obbligatorio nel flusso ordinario,
    esiste solo per il ramo DOCUMENTI_RICHIESTI. Non fa avanzare lo stato: la
    valutazione successiva resta un'azione separata del Comitato."""
    verifica_gestione_partecipazioni(utente)
    visibili = {g.codice for g in gruppi_visibili(utente, partecipazione.campagna.anno)}
    if partecipazione.gruppo_id not in visibili:
        raise PermissionDenied(f"{partecipazione.gruppo.nome} non è nel perimetro di {utente}.")
    partecipazione = Partecipazione.objects.select_for_update().get(pk=partecipazione.pk)
    if partecipazione.stato != StatoPartecipazione.DOCUMENTI_RICHIESTI:
        raise ValidationError("Nessun documento richiesto per questa partecipazione al momento.")
    allegato = AllegatoPartecipazione(
        partecipazione=partecipazione, file=file, tipo=tipo, caricato_da=utente
    )
    allegato.full_clean()
    allegato.save()
    return allegato
