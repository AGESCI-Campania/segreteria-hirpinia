from __future__ import annotations

from django.db import models


class TipoCalendario(models.TextChoices):
    """L'etichetta è anche il nome che il calendario prende sul telefono."""

    ZONA = "ZONA", "Zona Hirpinia"
    COMITATO = "COMITATO", "Comitato di Zona"
    ALLARGATO = "ALLARGATO", "Comitato di Zona Allargato"


class TokenCalendario(models.Model):
    """Link personale a uno dei calendari iCal. Il token si mostra una volta sola: qui
    resta solo l'hash. Al massimo uno valido per utente e calendario."""

    utente = models.ForeignKey(
        "accounts.Utente", on_delete=models.CASCADE, related_name="token_calendario"
    )
    calendario = models.CharField(max_length=10, choices=TipoCalendario.choices)
    token_hash = models.CharField(max_length=64, unique=True)
    creato_il = models.DateTimeField(auto_now_add=True)
    revocato_il = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Link al calendario"
        verbose_name_plural = "Link al calendario"
        constraints = [
            models.UniqueConstraint(
                fields=["utente", "calendario"],
                condition=models.Q(revocato_il__isnull=True),
                name="token_calendario_uno_valido",
            )
        ]

    def __str__(self) -> str:
        return f"Link al calendario «{self.get_calendario_display()}» di {self.utente}"
