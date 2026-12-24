"""Riunioni, eventi e presenze (D-72). Si scrivono solo da `riunioni.py`,
`presenze.py` e `verbali.py`."""

from __future__ import annotations

import datetime

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from .organi import TipoOrgano

PROMEMORIA_GIORNI = 3


class TipoAppuntamento(models.TextChoices):
    RIUNIONE = "RIUNIONE", "Riunione"
    EVENTO = "EVENTO", "Evento"


class StatoAppuntamento(models.TextChoices):
    CONVOCATA = "CONVOCATA", "Convocata"
    SVOLTA = "SVOLTA", "Svolta"
    ANNULLATA = "ANNULLATA", "Annullata"


class Appuntamento(models.Model):
    """Riunioni ed eventi insieme: calendario, sovrapposizioni, iCal e Google
    leggono una tabella sola. Un evento non ha ordine del giorno né presenze."""

    organo = models.ForeignKey(
        "pattuglie.Organo", on_delete=models.PROTECT, related_name="appuntamenti"
    )
    tipo = models.CharField(max_length=10, choices=TipoAppuntamento.choices)
    titolo = models.CharField(max_length=150)
    inizio = models.DateTimeField()
    # Obbligatoria: senza, non si saprebbe se due riunioni sono contemporanee.
    fine = models.DateTimeField()
    giornata_intera = models.BooleanField(default=False)
    luogo = models.CharField(max_length=200, blank=True)
    link = models.URLField("Link per partecipare online", blank=True)
    descrizione = models.TextField(blank=True)
    stato = models.CharField(
        max_length=10, choices=StatoAppuntamento.choices, default=StatoAppuntamento.CONVOCATA
    )
    promemoria_giorni = models.PositiveSmallIntegerField(
        "Promemoria: giorni prima",
        null=True,
        blank=True,
        validators=[MaxValueValidator(30)],
        help_text="Vuoto: nessun promemoria.",
    )
    promemoria_inviato_il = models.DateTimeField(null=True, blank=True)
    creato_da = models.ForeignKey(
        "accounts.Utente", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    # Vero finché Google Calendar non riflette l'ultima modifica.
    google_da_sincronizzare = models.BooleanField(default=True, editable=False)

    class Meta:
        verbose_name = "Appuntamento"
        verbose_name_plural = "Appuntamenti"
        constraints = [
            models.CheckConstraint(
                condition=Q(fine__gt=F("inizio")),
                name="appuntamento_fine_dopo_inizio",
                violation_error_message="La fine deve venire dopo l'inizio.",
            )
        ]
        indexes = [models.Index(fields=["inizio"])]
        ordering = ["inizio"]

    def __str__(self) -> str:
        return f"{self.titolo} — {self.organo} ({self.giorno:%d/%m/%Y})"

    @property
    def giorno(self) -> datetime.date:
        return timezone.localtime(self.inizio).date()

    @property
    def ultimo_giorno(self) -> datetime.date:
        return timezone.localtime(self.fine).date()

    @property
    def e_riunione(self) -> bool:
        return self.tipo == TipoAppuntamento.RIUNIONE

    @property
    def svolta(self) -> bool:
        return self.stato == StatoAppuntamento.SVOLTA

    @property
    def annullata(self) -> bool:
        return self.stato == StatoAppuntamento.ANNULLATA

    @property
    def quando(self) -> str:
        """Es. «martedì 12 gennaio 2027, 21:00-23:00»."""
        from django.utils.formats import date_format

        inizio, fine = timezone.localtime(self.inizio), timezone.localtime(self.fine)
        giorno = date_format(inizio, "l j F Y").lower()
        if self.giornata_intera:
            if inizio.date() == fine.date():
                return giorno
            return f"dal {giorno} al {date_format(fine, 'l j F Y').lower()}"
        if (fine - inizio).days or (fine.date() != inizio.date() and fine.hour >= 6):
            return f"dal {giorno}, {inizio:%H:%M} al {date_format(fine, 'l j F Y').lower()}, {fine:%H:%M}"
        return f"{giorno}, {inizio:%H:%M}-{fine:%H:%M}"

    @property
    def dove(self) -> str:
        return self.luogo or ("online" if self.link else "")

    def clean(self):
        super().clean()
        if self.e_riunione and not (self.luogo or self.link):
            raise ValidationError({"luogo": "Indica il luogo o il link per partecipare."})


class PuntoOdG(models.Model):
    """Un punto dell'ordine del giorno, con la sua parte di verbale."""

    appuntamento = models.ForeignKey(Appuntamento, on_delete=models.CASCADE, related_name="punti")
    ordine = models.PositiveSmallIntegerField()
    titolo = models.CharField(max_length=500)
    testo = models.TextField(blank=True)
    decisioni = models.TextField(blank=True)
    compiti = models.TextField(blank=True)

    class Meta:
        verbose_name = "Punto all'ordine del giorno"
        verbose_name_plural = "Punti all'ordine del giorno"
        ordering = ["appuntamento", "ordine", "pk"]

    def __str__(self) -> str:
        return f"{self.ordine}. {self.titolo}"

    @property
    def verbalizzato(self) -> bool:
        return bool(self.testo or self.decisioni or self.compiti)


class PuntoPredefinito(models.Model):
    """Punti fra cui scegliere convocando Consiglio e Comitato. Si copiano nella
    riunione: cambiare l'elenco non tocca le riunioni già convocate."""

    tipo_organo = models.CharField(max_length=10, choices=TipoOrgano.choices)
    ordine = models.PositiveSmallIntegerField()
    titolo = models.CharField(max_length=500)

    class Meta:
        verbose_name = "Punto predefinito"
        verbose_name_plural = "Punti predefiniti"
        ordering = ["tipo_organo", "ordine", "pk"]

    def __str__(self) -> str:
        return self.titolo


class EsitoPresenza(models.TextChoices):
    PRESENTE = "P", "Presente"
    ASSENTE = "A", "Assente"


class Presenza(models.Model):
    """Le righe nascono quando la riunione diventa «svolta» e sono anche l'elenco
    dei convocati: un import successivo non lo cambia più."""

    appuntamento = models.ForeignKey(
        Appuntamento, on_delete=models.PROTECT, related_name="presenze"
    )
    capo = models.ForeignKey(
        "anagrafica.Capo", on_delete=models.PROTECT, related_name="presenze_riunioni"
    )
    esito = models.CharField(max_length=1, choices=EsitoPresenza.choices)

    class Meta:
        verbose_name = "Presenza"
        verbose_name_plural = "Presenze"
        constraints = [
            models.UniqueConstraint(
                fields=["appuntamento", "capo"], name="uniq_presenza_appuntamento_capo"
            )
        ]
        ordering = ["appuntamento", "capo__cognome", "capo__nome"]

    def __str__(self) -> str:
        return f"{self.capo}: {self.get_esito_display()}"
