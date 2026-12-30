"""Ciclo di riunioni ed eventi (D-72): convocata → svolta, oppure annullata.
Diventa «svolta» solo da `presenze.segna()`, con tutti i presenti e assenti."""

from __future__ import annotations

import datetime

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import QuerySet

from apps.accounts.models import Utente
from apps.organizzazione.models import AnnoAssociativo

from .models import (
    ISTITUZIONALI,
    Appuntamento,
    Organo,
    PuntoOdG,
    PuntoPredefinito,
    StatoAppuntamento,
)
from .permessi import organi_visibili, puo_gestire


def verifica_gestore(utente: Utente, organo: Organo) -> None:
    if not puo_gestire(utente, organo):
        raise PermissionDenied("Solo chi gestisce la pattuglia può farlo.")


def appuntamenti_visibili(utente: Utente) -> QuerySet[Appuntamento]:
    return Appuntamento.objects.filter(organo__in=organi_visibili(utente)).select_related("organo")


def dell_anno(appuntamenti: QuerySet[Appuntamento], anno: int) -> QuerySet[Appuntamento]:
    periodo = AnnoAssociativo(anno=anno)
    return appuntamenti.filter(
        inizio__date__gte=periodo.data_inizio, inizio__date__lte=periodo.data_fine
    )


def punti_predefiniti(organo: Organo) -> list[str]:
    return list(
        PuntoPredefinito.objects.filter(tipo_organo=organo.tipo).values_list("titolo", flat=True)
    )


@transaction.atomic
def salva_punti_predefiniti(utente: Utente, tipo_organo: str, titoli: list[str]) -> None:
    from .permessi import puo_gestire_organigramma

    if not puo_gestire_organigramma(utente):
        raise PermissionDenied("Solo Segreteria e RdZ cambiano i punti predefiniti.")
    if tipo_organo not in ISTITUZIONALI:
        raise ValidationError("I punti predefiniti non valgono per le pattuglie.")
    PuntoPredefinito.objects.filter(tipo_organo=tipo_organo).delete()
    for ordine, titolo in enumerate(titoli, start=1):
        PuntoPredefinito.objects.create(tipo_organo=tipo_organo, ordine=ordine, titolo=titolo)


def sovrapposizioni(
    inizio: datetime.datetime, fine: datetime.datetime, *, escluso: int | None = None
) -> QuerySet[Appuntamento]:
    """Appuntamenti di tutta la Zona negli stessi orari. È solo un avviso."""
    altri = Appuntamento.objects.filter(inizio__lt=fine, fine__gt=inizio).exclude(
        stato=StatoAppuntamento.ANNULLATA
    )
    if escluso is not None:
        altri = altri.exclude(pk=escluso)
    return altri.select_related("organo")


def _aggiorna_google(appuntamento: Appuntamento) -> None:
    # Import locale: `calendario`, da cui dipende, legge questo modulo.
    from .google_calendar import segna_da_sincronizzare

    segna_da_sincronizzare(appuntamento)


def _senza_verbale_pubblicato(appuntamento: Appuntamento) -> None:
    # Import locale: `verbali` dipende da questo modulo.
    from .verbali import verifica_modificabile

    verifica_modificabile(appuntamento)


def _scrivi_punti(appuntamento: Appuntamento, titoli: list[str]) -> None:
    """Un punto già presente resta lo stesso, con quanto già verbalizzato."""
    esistenti: dict[str, list[PuntoOdG]] = {}
    for punto in appuntamento.punti.all():
        esistenti.setdefault(punto.titolo, []).append(punto)
    for ordine, titolo in enumerate(titoli, start=1):
        disponibili = esistenti.get(titolo)
        punto = (
            disponibili.pop(0)
            if disponibili
            else PuntoOdG(appuntamento=appuntamento, titolo=titolo)
        )
        punto.ordine = ordine
        punto.full_clean()
        punto.save()
    for punti in esistenti.values():
        for punto in punti:
            if punto.verbalizzato:
                raise ValidationError(
                    f"Il punto «{punto.titolo}» ha già un verbale: non si può togliere né "
                    "riscrivere."
                )
            punto.delete()


@transaction.atomic
def salva(utente: Utente, appuntamento: Appuntamento, punti: list[str]) -> Appuntamento:
    """Crea o modifica una riunione, con il suo ordine del giorno, o un evento."""
    verifica_gestore(utente, appuntamento.organo)
    if appuntamento.pk:
        precedente = Appuntamento.objects.select_for_update().get(pk=appuntamento.pk)
        if precedente.annullata:
            raise ValidationError("È annullato: ripristinalo prima di modificarlo.")
        _senza_verbale_pubblicato(precedente)
        if precedente.svolta and precedente.giorno != appuntamento.giorno:
            raise ValidationError(
                "La riunione si è già svolta: il giorno non si cambia, perché da quello "
                "dipende l'elenco dei convocati."
            )
        if precedente.inizio != appuntamento.inizio:
            # Nuova data, nuovo promemoria.
            appuntamento.promemoria_inviato_il = None
    else:
        appuntamento.creato_da = utente
    appuntamento.full_clean()
    if appuntamento.e_riunione and not punti:
        raise ValidationError("Una riunione ha almeno un punto all'ordine del giorno.")
    appuntamento.save()
    if appuntamento.e_riunione:
        _scrivi_punti(appuntamento, punti)
    _aggiorna_google(appuntamento)
    return appuntamento


@transaction.atomic
def annulla(utente: Utente, appuntamento: Appuntamento) -> None:
    """Resta in calendario come annullato e non conta nelle statistiche."""
    verifica_gestore(utente, appuntamento.organo)
    if appuntamento.annullata:
        raise ValidationError("È già annullato.")
    _senza_verbale_pubblicato(appuntamento)
    appuntamento.stato = StatoAppuntamento.ANNULLATA
    appuntamento.save(update_fields=["stato"])
    _aggiorna_google(appuntamento)


@transaction.atomic
def ripristina(utente: Utente, appuntamento: Appuntamento) -> None:
    verifica_gestore(utente, appuntamento.organo)
    if not appuntamento.annullata:
        raise ValidationError("Non è annullato.")
    appuntamento.stato = (
        StatoAppuntamento.SVOLTA if appuntamento.presenze.exists() else StatoAppuntamento.CONVOCATA
    )
    appuntamento.save(update_fields=["stato"])
    _aggiorna_google(appuntamento)
