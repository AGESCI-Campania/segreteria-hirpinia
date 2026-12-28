"""Ciò che si riunisce (pattuglie, Consiglio, Comitato e Comitato Allargato) e chi ne fa
parte (D-72). «Organo» è un nome interno al codice. Si scrivono solo da
`composizione.py`."""

from __future__ import annotations

import datetime

from django.db import models
from django.db.models import F, Q

from apps.anagrafica.models import BrancaUnita


class TipoOrgano(models.TextChoices):
    BRANCA = "BRANCA", "Pattuglia di branca"
    INCARICO = "INCARICO", "Pattuglia di incarico"
    CONSIGLIO = "CONSIGLIO", "Consiglio di Zona"
    COMITATO = "COMITATO", "Comitato di Zona"
    ALLARGATO = "ALLARGATO", "Comitato di Zona Allargato"


# Uno solo per tipo, con convocazione e punti predefiniti dell'ordine del giorno.
ISTITUZIONALI = (TipoOrgano.CONSIGLIO, TipoOrgano.COMITATO, TipoOrgano.ALLARGATO)
# Riunioni e verbali li vede solo chi ne fa parte o gestisce tutto: mai i
# capigruppo, mai il calendario Google.
RISERVATI = (TipoOrgano.COMITATO, TipoOrgano.ALLARGATO)


class Organo(models.Model):
    """Permanente, senza anno: la composizione ha le date, quindi a inizio anno
    non serve nessun passaggio."""

    tipo = models.CharField(max_length=10, choices=TipoOrgano.choices)
    nome = models.CharField(max_length=120)
    branca = models.CharField(
        max_length=15,
        choices=[(b, b.label) for b in (BrancaUnita.LC, BrancaUnita.EG, BrancaUnita.RS)],
        blank=True,
    )
    attivo = models.BooleanField(default=True)

    class Meta:
        verbose_name = "Pattuglia o Consiglio"
        verbose_name_plural = "Pattuglie e Consiglio"
        constraints = [
            models.UniqueConstraint(fields=["tipo", "nome"], name="uniq_organo_tipo_nome"),
            models.UniqueConstraint(
                fields=["branca"], condition=~Q(branca=""), name="uniq_organo_branca"
            ),
            models.UniqueConstraint(
                fields=["tipo"],
                condition=Q(tipo__in=["CONSIGLIO", "COMITATO", "ALLARGATO"]),
                name="uniq_organo_consiglio_comitato",
            ),
        ]
        ordering = ["tipo", "pk"]

    def __str__(self) -> str:
        return self.nome

    @property
    def e_pattuglia(self) -> bool:
        return self.tipo in (TipoOrgano.BRANCA, TipoOrgano.INCARICO)

    @property
    def e_comitato(self) -> bool:
        """Comitato o Comitato Allargato: stesse regole e stessi documenti."""
        return self.tipo in RISERVATI

    @property
    def automatico(self) -> bool:
        """La composizione si ricava: i componenti non si scelgono a mano."""
        return self.tipo != TipoOrgano.INCARICO


class OrigineComponente(models.TextChoices):
    AUTORIZZAZIONE = "AUTORIZZAZIONE", "Autorizzazione"
    SPOSTAMENTO = "SPOSTAMENTO", "Spostamento manuale"
    MANUALE = "MANUALE", "Scelto da Segreteria o RdZ"


class Qualifica(models.TextChoices):
    CAPOGRUPPO = "CAPOGRUPPO", "Capogruppo"
    AE_GRUPPO = "AE_GRUPPO", "Assistente ecclesiastico di gruppo"


class PeriodoQuerySet(models.QuerySet):
    def alla(self, giorno: datetime.date):
        """`al` è il primo giorno in cui la riga non vale più."""
        return self.filter(dal__lte=giorno).filter(Q(al__isnull=True) | Q(al__gt=giorno))


class ComponenteOrgano(models.Model):
    """Storico della composizione, una riga per motivo: chi serve in due gruppi
    ne ha due. Gli incaricati non stanno qui: la loro presenza viene dalle
    nomine, che hanno già le date (`composizione.componenti_al()`)."""

    organo = models.ForeignKey(Organo, on_delete=models.PROTECT, related_name="righe")
    capo = models.ForeignKey(
        "anagrafica.Capo", on_delete=models.PROTECT, related_name="righe_organi"
    )
    dal = models.DateField()
    al = models.DateField(null=True, blank=True, help_text="Primo giorno in cui non vale più.")
    origine = models.CharField(max_length=15, choices=OrigineComponente.choices)
    gruppo_servizio = models.ForeignKey(
        "organizzazione.Gruppo",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
    )
    qualifica = models.CharField(max_length=10, choices=Qualifica.choices, blank=True)

    objects = PeriodoQuerySet.as_manager()

    class Meta:
        verbose_name = "Componente"
        verbose_name_plural = "Componenti"
        constraints = [
            models.UniqueConstraint(
                fields=["organo", "capo", "origine", "gruppo_servizio", "qualifica"],
                condition=Q(al__isnull=True),
                nulls_distinct=False,
                name="uniq_componente_organo_aperto",
            ),
            models.CheckConstraint(
                condition=Q(al__isnull=True) | Q(al__gte=F("dal")),
                name="componente_organo_al_dopo_dal",
            ),
        ]
        ordering = ["organo", "capo", "dal"]

    def __str__(self) -> str:
        return f"{self.capo} — {self.organo}"


class VersoSpostamento(models.TextChoices):
    ENTRA = "ENTRA", "Entra in pattuglia"
    ESCE = "ESCE", "Esce dalla pattuglia"


class SpostamentoManuale(models.Model):
    """Ponte di inizio anno per una pattuglia di branca: vale finché il gruppo
    non importa la nuova autorizzazione (come D-32)."""

    organo = models.ForeignKey(Organo, on_delete=models.PROTECT, related_name="spostamenti")
    capo = models.ForeignKey(
        "anagrafica.Capo", on_delete=models.PROTECT, related_name="spostamenti_pattuglia"
    )
    gruppo_servizio = models.ForeignKey(
        "organizzazione.Gruppo", on_delete=models.PROTECT, related_name="+"
    )
    anno_scout = models.IntegerField()
    verso = models.CharField(max_length=5, choices=VersoSpostamento.choices)
    registrato_da = models.ForeignKey(
        "accounts.Utente", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    registrato_il = models.DateTimeField(auto_now_add=True)
    sostituito_il = models.DateTimeField(
        null=True, blank=True, help_text="Import dell'autorizzazione, o annullamento."
    )

    class Meta:
        verbose_name = "Spostamento manuale"
        verbose_name_plural = "Spostamenti manuali"
        constraints = [
            models.UniqueConstraint(
                fields=["organo", "capo", "gruppo_servizio"],
                condition=Q(sostituito_il__isnull=True),
                name="uniq_spostamento_manuale_aperto",
            )
        ]
        ordering = ["-registrato_il"]

    def __str__(self) -> str:
        return f"{self.capo}: {self.get_verso_display()} ({self.organo})"


class SegretarioOrgano(models.Model):
    organo = models.ForeignKey(Organo, on_delete=models.PROTECT, related_name="segretari")
    capo = models.ForeignKey(
        "anagrafica.Capo", on_delete=models.PROTECT, related_name="segreterie_organi"
    )
    nominato_da = models.ForeignKey(
        "accounts.Utente", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    dal = models.DateField()
    al = models.DateField(null=True, blank=True, help_text="Primo giorno in cui non vale più.")

    objects = PeriodoQuerySet.as_manager()

    class Meta:
        verbose_name = "Segretario"
        verbose_name_plural = "Segretari"
        constraints = [
            models.UniqueConstraint(
                fields=["organo", "capo"],
                condition=Q(al__isnull=True),
                name="uniq_segretario_organo_aperto",
            )
        ]
        ordering = ["organo", "capo"]

    def __str__(self) -> str:
        return f"{self.capo} — {self.organo}"
