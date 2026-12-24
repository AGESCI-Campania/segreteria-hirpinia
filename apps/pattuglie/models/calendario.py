from __future__ import annotations

from django.db import models


class TokenCalendario(models.Model):
    """Link personale al calendario iCal. Il token si mostra una volta sola: qui
    resta solo l'hash. Al massimo uno valido per utente."""

    utente = models.ForeignKey(
        "accounts.Utente", on_delete=models.CASCADE, related_name="token_calendario"
    )
    token_hash = models.CharField(max_length=64, unique=True)
    creato_il = models.DateTimeField(auto_now_add=True)
    revocato_il = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Link al calendario"
        verbose_name_plural = "Link al calendario"
        constraints = [
            models.UniqueConstraint(
                fields=["utente"],
                condition=models.Q(revocato_il__isnull=True),
                name="token_calendario_uno_valido",
            )
        ]

    def __str__(self) -> str:
        return f"Link al calendario di {self.utente}"
