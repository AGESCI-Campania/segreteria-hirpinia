"""Coda delle email del modulo (D-72). Si scrive solo da `avvisi_email.py`."""

from __future__ import annotations

from django.db import models


class TipoAvviso(models.TextChoices):
    CONVOCAZIONE = "CONVOCAZIONE", "Convocazione"
    PROMEMORIA = "PROMEMORIA", "Promemoria"
    VERBALE = "VERBALE", "Verbale"


class StatoAvviso(models.TextChoices):
    DA_INVIARE = "DA_INVIARE", "Da inviare"
    INVIATO = "INVIATO", "Inviato"
    SENZA_EMAIL = "SENZA_EMAIL", "Senza indirizzo email"
    NON_INVIATO = "NON_INVIATO", "Non inviato"


class AvvisoEmail(models.Model):
    """Un'email a una persona. L'indirizzo si prende al momento dell'invio."""

    tipo = models.CharField(max_length=12, choices=TipoAvviso.choices)
    appuntamento = models.ForeignKey(
        "pattuglie.Appuntamento", on_delete=models.PROTECT, related_name="avvisi"
    )
    capo = models.ForeignKey("anagrafica.Capo", on_delete=models.PROTECT, related_name="+")
    stato = models.CharField(
        max_length=11, choices=StatoAvviso.choices, default=StatoAvviso.DA_INVIARE
    )
    tentativi = models.PositiveSmallIntegerField(default=0)
    creato_il = models.DateTimeField(auto_now_add=True)
    inviato_il = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Email del modulo"
        verbose_name_plural = "Email del modulo"
        ordering = ["pk"]
        indexes = [models.Index(fields=["stato"], name="avviso_email_stato")]

    def __str__(self) -> str:
        return f"{self.get_tipo_display()}: {self.appuntamento}"
