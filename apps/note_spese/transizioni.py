"""Transizioni della macchina a stati (D-37/D-38/D-39/D-40). Permessi ed
effetti collaterali vivono qui, mai nei metodi `@transition` del modello
(D-69, service layer condiviso — pattern già in uso in
`apps/contributi/campagne.py` per `Campagna`).

Le notifiche puntuali (D-62, F7) seguono lo stesso pattern già in uso in
`apps/anagrafica/incarichi.py::_notifica_incarico`: chiamata sincrona dentro
la stessa `@transaction.atomic` della transizione, `fail_silently=True` di
`invia_email_template()` (default) a proteggere la transizione da un SMTP
irraggiungibile."""

from __future__ import annotations

import logging
from datetime import date
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.urls import reverse
from django.utils import timezone
from django_fsm import can_proceed

from apps.accounts.models import Utente
from apps.accounts.permessi import vale_da_superutente
from apps.core.invio_email import invia_email_template, verifica_template
from apps.core.models import CodiceTemplateEmail

from .allegati import valida_allegati_obbligatori
from .anno_associativo import calcola_anno_spesa
from .budget import capienza_centro_costo
from .drive_replica import enqueue_copie_drive
from .models import (
    AutorizzazioneRdz,
    AutorizzazioneRdzConfig,
    CentroCosto,
    GenereRdz,
    ImpostazioniNoteSpese,
    NotaSpese,
    RigaSpesa,
    StatoNota,
)
from .permessi import (
    e_beneficiario_della_nota,
    e_compilatore_della_nota,
    genere_rdz,
    puo_autorizzare_rdz,
    puo_gestire_note,
)

logger = logging.getLogger(__name__)


def _richiedi_permesso_capo(utente: Utente, nota: NotaSpese) -> None:
    """D-36: oltre al beneficiario, autorizzato anche il compilatore per
    conto terzi (segreteria/RdZ/admin che ha compilato la nota per un altro
    capo) — sta al posto del beneficiario per l'intero ciclo di vita lato
    capo (invio, conferme, annullamento), non solo per la creazione."""
    if not (e_beneficiario_della_nota(utente, nota) or e_compilatore_della_nota(utente, nota)):
        # Codice di decisione in coda al messaggio (non a metà frase): è
        # l'unica posizione da cui `messaggi.py::messaggio_utente()` lo
        # ripulisce prima che il testo arrivi a schermo.
        raise PermissionDenied(
            "Solo il beneficiario o chi ha compilato la nota per suo conto può "
            "compiere questa azione (D-36)."
        )


def _richiedi_permesso_gestione(utente: Utente) -> None:
    if not puo_gestire_note(utente):
        raise PermissionDenied("Serve un ruolo di segreteria, RdZ o admin per questa azione.")


_GIA_FATTO = {
    StatoNota.BOZZA: "Questa nota è ancora in bozza.",
    StatoNota.INVIATA: "Questa nota è già stata inviata.",
    StatoNota.IN_VERIFICA: "Questa nota è già in verifica.",
    StatoNota.DA_INTEGRARE: "Per questa nota è già stata chiesta un'integrazione.",
    StatoNota.DA_CONFERMARE: "Per questa nota è già stata chiesta una conferma.",
    StatoNota.APPROVATA: "Questa nota è già stata approvata.",
    StatoNota.AUTORIZZATA_RDZ: "Questa nota è già stata autorizzata.",
    StatoNota.LIQUIDATA: "Questa nota è già stata liquidata.",
    StatoNota.RESPINTA: "Questa nota è già stata respinta.",
    StatoNota.ANNULLATA: "Questa nota è già stata annullata.",
    StatoNota.DECADUTA: "Questa nota è decaduta.",
}


def _blocca(nota: NotaSpese) -> NotaSpese:
    """La nota riletta e bloccata fino alla fine della transazione: due richieste
    insieme si mettono in fila e la seconda vede lo stato nuovo, senza rifare
    numero, email o copie. Una copia nuova, non `refresh_from_db()`: con
    django-fsm quella sblocca per un momento il campo `stato` di tutti i thread."""
    return NotaSpese.objects.select_for_update().get(pk=nota.pk)


def _verifica_transizione(nota: NotaSpese, transizione) -> None:
    """Un messaggio, non un errore, per chi ripete un'operazione già fatta."""
    if not can_proceed(transizione):
        raise ValidationError(_GIA_FATTO[StatoNota(nota.stato)])


def _genera_numero(anno_spesa: int) -> str:
    # Due note diverse inviate insieme prenderebbero lo stesso numero: si passa uno
    # alla volta, bloccando la riga unica delle impostazioni.
    ImpostazioniNoteSpese.corrente()
    ImpostazioniNoteSpese.objects.select_for_update().get(pk=1)
    prefisso = f"{anno_spesa}/"
    ultima = NotaSpese.objects.filter(numero__startswith=prefisso).order_by("-numero").first()
    progressivo = int(ultima.numero.split("/")[1]) + 1 if ultima and ultima.numero else 1
    return f"{prefisso}{progressivo:04d}"


def _notifica_capo(
    nota: NotaSpese, *, codice_template: str, extra_contesto: dict[str, str] | None = None
) -> None:
    """D-62: email immediata al **beneficiario**, mai al compilatore per
    conto terzi (D-36) — è una comunicazione personale sull'esito della
    propria nota, non un'azione di servizio. Usa `Capo.email` (anagrafica),
    non l'account `Utente` di servizio, che potrebbe essere condiviso.
    Nessun destinatario se l'email non è censita: non blocca la transizione
    (`invia_email_template` con `destinatari=[]` è già un no-op)."""
    email = nota.beneficiario.email
    contesto = {
        "numero": nota.numero or f"#{nota.pk}",
        "evento": str(nota.evento),
        "link": f"{settings.SITE_URL}{reverse('note_spese:nota_dettaglio', args=[nota.pk])}",
    }
    if extra_contesto:
        contesto.update(extra_contesto)
    invia_email_template(
        codice_template=codice_template,
        destinatari=[email] if email else [],
        contesto=contesto,
    )


@transaction.atomic
def invia_nota(nota: NotaSpese, utente: Utente) -> NotaSpese:
    """BOZZA -> INVIATA. Assegna `numero`/`anno_spesa`/`inviata_il` qui, non
    alla creazione (vedi trappola documentata su `NotaSpese`, dedotta perché
    `anno_spesa` non è derivabile da una nota ancora senza righe).
    `inviata_il` è la "data di presentazione" richiesta in stampa dal PDF
    della nota (D-67, F8)."""
    _richiedi_permesso_capo(utente, nota)
    nota = _blocca(nota)
    _verifica_transizione(nota, nota.invia)
    date_righe = list(nota.righe.values_list("data", flat=True))
    if not date_righe:
        raise ValidationError("Una nota senza righe di spesa non può essere inviata.")
    valida_allegati_obbligatori(nota)
    anno_spesa = calcola_anno_spesa(date_righe)
    assert anno_spesa is not None  # date_righe non è vuoto, verificato sopra
    nota.anno_spesa = anno_spesa
    nota.numero = _genera_numero(anno_spesa)
    nota.inviata_il = timezone.now()
    nota.invia()
    nota.save()
    return nota


@transaction.atomic
def prendi_in_carico(nota: NotaSpese, utente: Utente) -> NotaSpese:
    _richiedi_permesso_gestione(utente)
    nota = _blocca(nota)
    _verifica_transizione(nota, nota.prendi_in_carico)
    nota.prendi_in_carico()
    nota.save()
    return nota


@transaction.atomic
def richiedi_integrazione(
    nota: NotaSpese, utente: Utente, riga: RigaSpesa, testo: str
) -> NotaSpese:
    """D-38: si sblocca **solo** con un nuovo allegato sulla riga."""
    _richiedi_permesso_gestione(utente)
    nota = _blocca(nota)
    _verifica_transizione(nota, nota.richiedi_integrazione)
    if riga.nota_id != nota.pk:
        raise ValidationError("La riga indicata non appartiene a questa nota.")
    # Senza motivo e link il capo non saprebbe cosa correggere né dove.
    verifica_template(CodiceTemplateEmail.NOTA_SPESE_RILIEVO, cosa="Non si può inviare il rilievo")
    nota.rilievo_riga = riga
    nota.rilievo_nota = testo
    nota.rilievo_il = timezone.now()
    nota.richiedi_integrazione()
    nota.save()
    _notifica_capo(
        nota,
        codice_template=CodiceTemplateEmail.NOTA_SPESE_RILIEVO,
        extra_contesto={"motivo": testo},
    )
    return nota


@transaction.atomic
def richiedi_conferma(nota: NotaSpese, utente: Utente, riga: RigaSpesa, testo: str) -> NotaSpese:
    """D-38: si sblocca con un semplice assenso del capo, nessun allegato."""
    _richiedi_permesso_gestione(utente)
    nota = _blocca(nota)
    _verifica_transizione(nota, nota.richiedi_conferma)
    if riga.nota_id != nota.pk:
        raise ValidationError("La riga indicata non appartiene a questa nota.")
    # Senza motivo e link il capo non saprebbe cosa correggere né dove.
    verifica_template(CodiceTemplateEmail.NOTA_SPESE_RILIEVO, cosa="Non si può inviare il rilievo")
    nota.rilievo_riga = riga
    nota.rilievo_nota = testo
    nota.rilievo_il = timezone.now()
    nota.richiedi_conferma()
    nota.save()
    _notifica_capo(
        nota,
        codice_template=CodiceTemplateEmail.NOTA_SPESE_RILIEVO,
        extra_contesto={"motivo": testo},
    )
    return nota


def integrazione_pronta(nota: NotaSpese) -> bool:
    """D-38: sulla riga del rilievo c'è un allegato caricato dopo il rilievo."""
    if nota.rilievo_riga is None or nota.rilievo_il is None:
        return False
    return nota.rilievo_riga.allegati.filter(caricato_il__gt=nota.rilievo_il).exists()


@transaction.atomic
def conferma_integrazione(nota: NotaSpese, utente: Utente) -> NotaSpese:
    """D-38: la condizione di sblocco si verifica qui, non lasciata
    all'interfaccia — un nuovo allegato caricato dopo il rilievo, sulla
    riga oggetto del rilievo."""
    _richiedi_permesso_capo(utente, nota)
    nota = _blocca(nota)
    _verifica_transizione(nota, nota.conferma_integrazione)
    if nota.rilievo_riga is None or nota.rilievo_il is None:
        raise ValidationError("Nessun rilievo da sbloccare su questa nota.")
    if not integrazione_pronta(nota):
        raise ValidationError(
            "Serve un nuovo allegato sulla riga segnalata prima di poter proseguire (D-38)."
        )
    nota.conferma_integrazione()
    nota.save()
    return nota


@transaction.atomic
def conferma_correzione(nota: NotaSpese, utente: Utente) -> NotaSpese:
    """D-38: si sblocca con un semplice assenso, nessun controllo su allegati."""
    _richiedi_permesso_capo(utente, nota)
    nota = _blocca(nota)
    _verifica_transizione(nota, nota.conferma_correzione)
    nota.conferma_correzione()
    nota.save()
    return nota


@transaction.atomic
def correggi_importo_riga(riga: RigaSpesa, nuovo_importo: Decimal, utente: Utente) -> RigaSpesa:
    """D-39: congela `importo_originale` alla **prima** correzione dopo
    l'invio, mai più sovrascritto (decisione presa con Andrea: solo il
    campo importo, non un meccanismo generico)."""
    _richiedi_permesso_gestione(utente)
    if riga.importo_originale is None and riga.importo is not None:
        riga.importo_originale = riga.importo
    riga.importo = nuovo_importo
    riga.save()
    return riga


@transaction.atomic
def imputa_centro_costo(nota: NotaSpese, utente: Utente, centro_costo: CentroCosto) -> NotaSpese:
    """D-44: l'imputazione è riservata a segreteria/RdZ/admin, mai al
    beneficiario o al compilatore. Non è una transizione FSM (nessun campo
    di stato coinvolto). **Inferenza dichiarata**: i requisiti non
    specificano un vincolo di stato esplicito; blocco solo dopo `LIQUIDATA`
    perché a quel punto il consumo del budget (D-47/D-48) è già calcolato
    sul nodo precedente e cambiarlo lo renderebbe incoerente col passato."""
    _richiedi_permesso_gestione(utente)
    nota = _blocca(nota)
    if nota.stato == StatoNota.LIQUIDATA:
        raise ValidationError("Non si può cambiare il centro di costo di una nota già liquidata.")
    nota.centro_costo = centro_costo
    nota.save()
    return nota


@transaction.atomic
def approva(nota: NotaSpese, utente: Utente) -> NotaSpese:
    _richiedi_permesso_gestione(utente)
    nota = _blocca(nota)
    _verifica_transizione(nota, nota.approva)
    nota.approva()
    nota.save()
    _notifica_capo(nota, codice_template=CodiceTemplateEmail.NOTA_SPESE_APPROVATA)
    return nota


@transaction.atomic
def autorizza_rdz(nota: NotaSpese, utente: Utente) -> NotaSpese:
    """D-35: SINGOLA basta una firma di un RdZ qualsiasi; DOPPIA richiede una
    firma maschile e una femminile (vincolo di genere, non di conteggio).

    **Inferenza dichiarata**: Admin bypassa il quorum (nessuna riga
    `AutorizzazioneRdz` creata), dedotto da "Admin: nessun vincolo" in §2
    — non testato esplicitamente contro D-35, che parla solo di RdZ."""
    if not puo_autorizzare_rdz(utente):
        raise PermissionDenied("Serve un ruolo di RdZ o admin per autorizzare.")
    config = ImpostazioniNoteSpese.corrente().autorizzazione_rdz
    if config == AutorizzazioneRdzConfig.NESSUNA:
        raise ValidationError("L'autorizzazione RdZ non è attiva per questa configurazione.")
    nota = _blocca(nota)
    _verifica_transizione(nota, nota.autorizza_rdz)

    if vale_da_superutente(utente):
        nota.autorizza_rdz()
        nota.save()
        return nota

    genere = genere_rdz(utente)
    if genere is None:
        raise ValidationError(
            "L'account non corrisponde a nessuna delle caselle di funzione RdZ configurate."
        )
    _, nuova = AutorizzazioneRdz.objects.get_or_create(
        nota=nota, genere=genere, defaults={"utente": utente}
    )

    firme = set(nota.autorizzazioni_rdz.values_list("genere", flat=True))
    if config == AutorizzazioneRdzConfig.SINGOLA:
        pronta = bool(firme)
    else:  # DOPPIA
        pronta = {GenereRdz.MASCHILE, GenereRdz.FEMMINILE}.issubset(firme)

    if not pronta and not nuova:
        raise ValidationError(
            "La tua autorizzazione è già registrata: manca quella dell'altro Responsabile di Zona."
        )
    if not pronta:
        return nota  # Firma registrata, ma la transizione scatta solo a quorum raggiunto.

    nota.autorizza_rdz()
    nota.save()
    return nota


@transaction.atomic
def liquida(
    nota: NotaSpese,
    utente: Utente,
    *,
    anno_liquidazione: int,
    modalita_pagamento: str,
    data_pagamento: date,
    riferimento_tracciabilita: str = "",
) -> NotaSpese:
    """D-40: transizione terminale. D-41: unico punto che valorizza
    `anno_contabilizzazione` — mai altrove. D-47/D-48: qui si consuma il
    budget del centro di costo imputato (mai un errore bloccante se
    sforato, solo un log — deciso con Andrea, 2026-09-16). D-59: mette in
    coda la replica su Drive (`enqueue_copie_drive()`, F9) — solo scrittura
    su database, nessuna chiamata di rete qui: un Drive lento o
    irraggiungibile non deve mai bloccare questa transizione. Unico punto
    che valorizza modalità/data/riferimento di pagamento (§ riquadro
    liquidazione del PDF, D-67): chi liquida li fornisce qui, nessun altro
    percorso li scrive."""
    _richiedi_permesso_gestione(utente)
    nota = _blocca(nota)
    _verifica_transizione(nota, nota.liquida)
    config = ImpostazioniNoteSpese.corrente().autorizzazione_rdz
    if config != AutorizzazioneRdzConfig.NESSUNA and nota.stato != StatoNota.AUTORIZZATA_RDZ:
        raise ValidationError(
            "La nota deve prima ricevere l'autorizzazione RdZ configurata (D-35)."
        )
    nota.anno_contabilizzazione = anno_liquidazione
    nota.modalita_pagamento = modalita_pagamento
    nota.data_pagamento = data_pagamento
    nota.riferimento_tracciabilita = riferimento_tracciabilita
    nota.liquida()
    nota.save()

    centro_costo = nota.centro_costo
    if centro_costo is not None:
        capienza = capienza_centro_costo(centro_costo, anno_liquidazione)
        if capienza.residuo < 0:
            logger.warning(
                "Nota %s liquidata sfora il budget del centro di costo %s per l'anno "
                "%s: residuo %s (D-47, non bloccante).",
                nota.numero,
                nota.centro_costo_id,
                anno_liquidazione,
                capienza.residuo,
            )

    enqueue_copie_drive(nota)
    _notifica_capo(nota, codice_template=CodiceTemplateEmail.NOTA_SPESE_LIQUIDATA)
    return nota


@transaction.atomic
def respingi(nota: NotaSpese, utente: Utente, causale: str) -> NotaSpese:
    _richiedi_permesso_gestione(utente)
    nota = _blocca(nota)
    _verifica_transizione(nota, nota.respingi)
    if not causale.strip():
        raise ValidationError("Un respingimento richiede sempre una causale.")
    # La causale deve arrivare anche al capo (D-24), non solo restare sulla nota.
    verifica_template(CodiceTemplateEmail.NOTA_SPESE_RESPINTA, cosa="Non si può respingere la nota")
    nota.causale_respinta = causale
    nota.respingi()
    nota.save()
    _notifica_capo(
        nota,
        codice_template=CodiceTemplateEmail.NOTA_SPESE_RESPINTA,
        extra_contesto={"causale": causale},
    )
    return nota


@transaction.atomic
def annulla(nota: NotaSpese, utente: Utente) -> NotaSpese:
    _richiedi_permesso_capo(utente, nota)
    nota = _blocca(nota)
    _verifica_transizione(nota, nota.annulla)
    nota.annulla()
    nota.save()
    return nota
