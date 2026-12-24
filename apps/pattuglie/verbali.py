"""Ciclo del verbale (D-72): bozza, vista solo da chi gestisce, poi pubblicato.
Per correggere un verbale pubblicato lo si riporta in bozza."""

from __future__ import annotations

from dataclasses import dataclass

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import UploadedFile
from django.db import transaction
from django.utils import timezone

from apps.accounts.audit import vieta_in_impersonificazione
from apps.accounts.models import Utente

from .models import AllegatoVerbale, Appuntamento, StatoVerbale, Verbale
from .permessi import organi_visibili, puo_gestire
from .riunioni import verifica_gestore

ESTENSIONI_ALLEGATI = frozenset(
    "pdf doc docx odt xls xlsx ods ppt pptx odp jpg jpeg png txt csv".split()
)
DIMENSIONE_MASSIMA_ALLEGATO = 10 * 1024 * 1024
NUMERO_MASSIMO_ALLEGATI = 20


@dataclass
class ContenutoPunto:
    testo: str
    decisioni: str
    compiti: str


def puo_vedere_verbale(utente: Utente, verbale: Verbale) -> bool:
    """La bozza solo chi gestisce, nemmeno il Comitato; pubblicato, chiunque veda
    la pattuglia, nomi di presenti e assenti compresi."""
    organo = verbale.appuntamento.organo
    if puo_gestire(utente, organo):
        return True
    return verbale.pubblicato and organi_visibili(utente).filter(pk=organo.pk).exists()


def verbale_della(riunione: Appuntamento) -> Verbale | None:
    return Verbale.objects.filter(appuntamento=riunione).first()


def _in_bozza(utente: Utente, verbale: Verbale) -> Verbale:
    verifica_gestore(utente, verbale.appuntamento.organo)
    verbale = Verbale.objects.select_for_update().get(pk=verbale.pk)
    if verbale.pubblicato:
        raise ValidationError("Il verbale è pubblicato: riportalo in bozza per modificarlo.")
    return verbale


@transaction.atomic
def salva_bozza(
    utente: Utente, riunione: Appuntamento, punti: dict[int, ContenutoPunto], **campi
) -> Verbale:
    """`campi`: ora di apertura e di chiusura, premessa, varie ed eventuali."""
    verifica_gestore(utente, riunione.organo)
    if not riunione.svolta:
        raise ValidationError("Prima segna le presenze: il verbale riporta chi c'era.")
    verbale, _ = Verbale.objects.get_or_create(
        appuntamento=riunione,
        defaults={k: campi[k] for k in ("ora_apertura", "ora_chiusura")},
    )
    verbale = _in_bozza(utente, verbale)
    for campo, valore in campi.items():
        setattr(verbale, campo, valore)
    verbale.full_clean()
    verbale.save()
    for punto in riunione.punti.all():
        nuovo = punti.get(punto.pk)
        if nuovo is None or (punto.testo, punto.decisioni, punto.compiti) == (
            nuovo.testo,
            nuovo.decisioni,
            nuovo.compiti,
        ):
            continue
        punto.testo, punto.decisioni, punto.compiti = nuovo.testo, nuovo.decisioni, nuovo.compiti
        punto.save(update_fields=["testo", "decisioni", "compiti"])
    return verbale


@vieta_in_impersonificazione("pubblicazione_verbale")
@transaction.atomic
def pubblica(request, verbale: Verbale) -> None:
    verbale = _in_bozza(request.user, verbale)
    if not verbale.appuntamento.svolta:
        raise ValidationError("La riunione non risulta svolta.")
    if not any(p.verbalizzato for p in verbale.appuntamento.punti.all()):
        raise ValidationError("Il verbale è vuoto: scrivi almeno un punto.")
    verbale.stato = StatoVerbale.PUBBLICATO
    verbale.pubblicato_da = request.user
    verbale.pubblicato_il = timezone.now()
    verbale.save(update_fields=["stato", "pubblicato_da", "pubblicato_il"])


@vieta_in_impersonificazione("pubblicazione_verbale")
@transaction.atomic
def riporta_in_bozza(request, verbale: Verbale) -> None:
    verifica_gestore(request.user, verbale.appuntamento.organo)
    if not verbale.pubblicato:
        raise ValidationError("Il verbale è già in bozza.")
    verbale.stato = StatoVerbale.BOZZA
    verbale.save(update_fields=["stato"])


@transaction.atomic
def allega(utente: Utente, verbale: Verbale, file: UploadedFile) -> AllegatoVerbale:
    verbale = _in_bozza(utente, verbale)
    nome = file.name or ""
    if nome.rpartition(".")[2].lower() not in ESTENSIONI_ALLEGATI:
        raise ValidationError(
            "Formato non ammesso: usa PDF, immagini JPG o PNG, documenti, fogli o presentazioni."
        )
    if (file.size or 0) > DIMENSIONE_MASSIMA_ALLEGATO:
        raise ValidationError("Il file supera i 10 MB.")
    if verbale.allegati.count() >= NUMERO_MASSIMO_ALLEGATI:
        raise ValidationError(f"Un verbale ha al massimo {NUMERO_MASSIMO_ALLEGATI} allegati.")
    return AllegatoVerbale.objects.create(
        verbale=verbale, file=file, nome=nome[-200:], caricato_da=utente
    )


@transaction.atomic
def togli_allegato(utente: Utente, allegato: AllegatoVerbale) -> None:
    _in_bozza(utente, allegato.verbale)
    file = allegato.file
    allegato.delete()
    transaction.on_commit(lambda: file.delete(save=False))


def verifica_modificabile(riunione: Appuntamento) -> None:
    """Data, ordine del giorno e presenze non cambiano sotto un verbale pubblicato."""
    if Verbale.objects.filter(appuntamento=riunione, stato=StatoVerbale.PUBBLICATO).exists():
        raise ValidationError("Il verbale è pubblicato: riportalo in bozza per modificarla.")
