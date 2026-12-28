"""Verbali, allegati e modelli Word (D-72). Si scrivono solo da `verbali.py` e
`documenti.py`."""

from __future__ import annotations

from django.db import models


class StatoVerbale(models.TextChoices):
    BOZZA = "BOZZA", "Bozza"
    PUBBLICATO = "PUBBLICATO", "Pubblicato"


class Verbale(models.Model):
    """Il testo dei singoli punti sta su `PuntoOdG`."""

    appuntamento = models.OneToOneField(
        "pattuglie.Appuntamento", on_delete=models.PROTECT, related_name="verbale"
    )
    ora_apertura = models.TimeField()
    ora_chiusura = models.TimeField()
    premessa = models.TextField(blank=True)
    varie_ed_eventuali = models.TextField(blank=True)
    stato = models.CharField(
        max_length=10, choices=StatoVerbale.choices, default=StatoVerbale.BOZZA
    )
    pubblicato_da = models.ForeignKey(
        "accounts.Utente", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    pubblicato_il = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Verbale"
        verbose_name_plural = "Verbali"

    def __str__(self) -> str:
        return f"Verbale: {self.appuntamento}"

    @property
    def pubblicato(self) -> bool:
        return self.stato == StatoVerbale.PUBBLICATO


class AllegatoVerbale(models.Model):
    """Servito solo da `views.verbali.AllegatoView`, mai con il suo `.url`."""

    verbale = models.ForeignKey(Verbale, on_delete=models.PROTECT, related_name="allegati")
    file = models.FileField(upload_to="verbali_pattuglie/%Y/")
    nome = models.CharField(max_length=200)
    caricato_da = models.ForeignKey(
        "accounts.Utente", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    caricato_il = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Allegato al verbale"
        verbose_name_plural = "Allegati ai verbali"
        ordering = ["pk"]

    def __str__(self) -> str:
        return self.nome


class TipoDocumento(models.TextChoices):
    VERBALE_PATTUGLIA = "VERBALE_PATTUGLIA", "Verbale di pattuglia"
    VERBALE_CONSIGLIO = "VERBALE_CONSIGLIO", "Verbale del Consiglio di Zona"
    CONVOCAZIONE_CONSIGLIO = "CONVOCAZIONE_CONSIGLIO", "Convocazione del Consiglio di Zona"
    VERBALE_COMITATO = "VERBALE_COMITATO", "Verbale del Comitato di Zona"
    CONVOCAZIONE_COMITATO = "CONVOCAZIONE_COMITATO", "Convocazione del Comitato di Zona"
    VERBALE_ALLARGATO = "VERBALE_ALLARGATO", "Verbale del Comitato di Zona Allargato"
    CONVOCAZIONE_ALLARGATO = (
        "CONVOCAZIONE_ALLARGATO",
        "Convocazione del Comitato di Zona Allargato",
    )


class ModelloDocumento(models.Model):
    """Un modello Word caricato dalla Segreteria. Vale l'ultimo di ogni tipo; le
    versioni precedenti restano. Senza righe vale quello fornito con
    l'applicazione (`modelli_word/`)."""

    tipo = models.CharField(max_length=25, choices=TipoDocumento.choices)
    file = models.FileField(upload_to="modelli_documenti/%Y/")
    caricato_da = models.ForeignKey(
        "accounts.Utente", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    caricato_il = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Modello di documento"
        verbose_name_plural = "Modelli dei documenti"
        ordering = ["tipo", "-caricato_il", "-pk"]

    def __str__(self) -> str:
        return f"{self.get_tipo_display()} ({self.caricato_il:%d/%m/%Y})"
