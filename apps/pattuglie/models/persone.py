"""Ciò che nell'organigramma riguarda la persona e non l'incarico: i gruppi di cui
è tutor e i mandati di prima della piattaforma. Si scrivono solo da `persone.py`."""

from __future__ import annotations

import datetime

from django.db import models


class TutoraggioQuerySet(models.QuerySet["Tutoraggio"]):
    def alla(self, giorno: datetime.date) -> TutoraggioQuerySet:
        return self.filter(dal__lte=giorno, al__gte=giorno)


class Tutoraggio(models.Model):
    """Un membro del Comitato che segue un gruppo. Non si cancella: chiuderlo
    anticipa `al`, che in un tutoraggio mai iniziato viene prima di `dal`."""

    capo = models.ForeignKey("anagrafica.Capo", on_delete=models.PROTECT, related_name="tutoraggi")
    gruppo = models.ForeignKey(
        "organizzazione.Gruppo", on_delete=models.PROTECT, related_name="tutoraggi"
    )
    dal = models.DateField()
    al = models.DateField(help_text="Ultimo giorno compreso.")
    assegnato_da = models.ForeignKey(
        "accounts.Utente", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    creato_il = models.DateTimeField(auto_now_add=True)

    objects = TutoraggioQuerySet.as_manager()

    class Meta:
        verbose_name = "Tutoraggio di un gruppo"
        verbose_name_plural = "Tutoraggi dei gruppi"
        ordering = ["gruppo__nome", "dal"]

    def __str__(self) -> str:
        return f"{self.capo} — {self.gruppo.nome}"


class TipoMandato(models.TextChoices):
    RDZ = "RDZ", "Responsabile di Zona"
    MCZ = "MCZ", "Membro eletto del Comitato"


class MandatoPassato(models.Model):
    """Un mandato finito prima che la Zona usasse la piattaforma: serve solo a
    contare gli anni, non dà ruoli né accessi. Inserito a mano, si può togliere:
    resta nel registro delle modifiche."""

    capo = models.ForeignKey(
        "anagrafica.Capo", on_delete=models.PROTECT, related_name="mandati_passati"
    )
    tipo = models.CharField(max_length=3, choices=TipoMandato.choices)
    dal = models.DateField()
    al = models.DateField()
    inserito_da = models.ForeignKey(
        "accounts.Utente", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    inserito_il = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Mandato passato"
        verbose_name_plural = "Mandati passati"
        ordering = ["-dal"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(al__gte=models.F("dal")), name="mandato_passato_date"
            )
        ]

    def __str__(self) -> str:
        return f"{self.capo} — {self.get_tipo_display()}"
