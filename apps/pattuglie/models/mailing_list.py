"""Mailing list su Google Workspace (D-74). Si scrivono solo da `mailing_list.py`."""

from __future__ import annotations

from django.db import models
from django.db.models import Q
from django.utils import timezone


class TipoLista(models.TextChoices):
    ORGANO = "ORGANO", "Pattuglia, Consiglio o Comitato"
    CAPIGRUPPO = "CAPIGRUPPO", "Capigruppo"


class RuoloLista(models.TextChoices):
    """Gli stessi valori di Google."""

    OWNER = "OWNER", "Proprietario"
    MANAGER = "MANAGER", "Approva i messaggi"
    MEMBER = "MEMBER", "Iscritto"


class MailingList(models.Model):
    """Una lista e il suo gruppo Google. Spenta, il gruppo resta su Google."""

    tipo = models.CharField(max_length=10, choices=TipoLista.choices)
    organo = models.OneToOneField(
        "pattuglie.Organo",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="mailing_list",
    )
    indirizzo = models.EmailField(
        blank=True, help_text="Vuoto finché non lo si conferma: vale quello proposto."
    )
    accesa = models.BooleanField(default=False)
    accesa_da = models.ForeignKey(
        "accounts.Utente", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    accesa_il = models.DateTimeField(null=True, blank=True)

    # Il gruppo su Google. `segno` si salva prima di crearlo e finisce nella sua
    # descrizione: se la risposta di Google si perde, riconosce il gruppo come proprio.
    gruppo_id = models.CharField(max_length=100, blank=True)
    segno = models.CharField(max_length=32, blank=True)
    impostazioni_applicate_il = models.DateTimeField(null=True, blank=True)

    # Aggiornamenti
    in_attesa_dal = models.DateTimeField(
        null=True, blank=True, help_text="Lavoro da fare: si svuota quando riesce."
    )
    aggiornata_il = models.DateTimeField(null=True, blank=True)
    controllata_il = models.DateField(
        null=True, blank=True, help_text="Ultimo controllo completo con Google."
    )
    problema = models.CharField(max_length=300, blank=True)
    da_riconfermare = models.BooleanField(default=False)
    conferma = models.JSONField(
        null=True,
        blank=True,
        help_text="Id di Google di chi si è visto uscire o rientrare confermando.",
    )
    avvisata_il = models.DateTimeField(
        null=True, blank=True, help_text="Email alla Segreteria: una sola per ogni blocco."
    )

    class Meta:
        verbose_name = "Mailing list"
        verbose_name_plural = "Mailing list"
        constraints = [
            models.UniqueConstraint(
                fields=["tipo"], condition=Q(tipo="CAPIGRUPPO"), name="uniq_lista_capigruppo"
            ),
            models.UniqueConstraint(
                fields=["indirizzo"], condition=~Q(indirizzo=""), name="uniq_lista_indirizzo"
            ),
            models.CheckConstraint(
                condition=Q(tipo="ORGANO", organo__isnull=False)
                | Q(tipo="CAPIGRUPPO", organo__isnull=True),
                name="lista_organo_o_capigruppo",
            ),
        ]
        ordering = ["pk"]

    def __str__(self) -> str:
        return self.nome

    @property
    def nome(self) -> str:
        return self.organo.nome if self.organo is not None else "Capigruppo"

    @property
    def e_pattuglia(self) -> bool:
        return self.organo is not None and self.organo.e_pattuglia

    @property
    def pattuglia_ferma(self) -> bool:
        """La pattuglia non è più in attività: la lista resta com'è."""
        return self.organo is not None and not self.organo.attivo


class IscrittoLista(models.Model):
    """Ciò che la piattaforma ha messo su Google. I membri attesi si ricalcolano
    sempre: non si leggono da qui. Fuori da auditlog: contiene indirizzi."""

    lista = models.ForeignKey(MailingList, on_delete=models.CASCADE, related_name="iscritti")
    indirizzo = models.EmailField()
    capo = models.ForeignKey(
        "anagrafica.Capo", on_delete=models.CASCADE, null=True, blank=True, related_name="+"
    )
    ruolo = models.CharField(max_length=7, choices=RuoloLista.choices)
    google_id = models.CharField(max_length=100, blank=True)
    rifiutato = models.BooleanField(default=False)
    solo_invio = models.BooleanField(default=False)

    class Meta:
        verbose_name = "Iscritto"
        verbose_name_plural = "Iscritti"
        constraints = [
            models.UniqueConstraint(fields=["lista", "indirizzo"], name="uniq_iscritto_lista")
        ]
        ordering = ["pk"]

    def __str__(self) -> str:
        # Mai l'indirizzo: questo testo può finire in un log.
        return f"Iscritto {self.pk} — {self.lista}"


class AssistenteInLista(models.Model):
    """Un Assistente Ecclesiastico di gruppo aggiunto alla lista del Consiglio, da
    cui gli Assistenti sono esclusi. Si toglie, non si cancella."""

    capo = models.ForeignKey("anagrafica.Capo", on_delete=models.PROTECT, related_name="+")
    aggiunto_da = models.ForeignKey(
        "accounts.Utente", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    aggiunto_il = models.DateTimeField(auto_now_add=True)
    tolto_da = models.ForeignKey(
        "accounts.Utente", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    tolto_il = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Assistente nella lista del Consiglio"
        verbose_name_plural = "Assistenti nella lista del Consiglio"
        constraints = [
            models.UniqueConstraint(
                fields=["capo"],
                condition=Q(tolto_il__isnull=True),
                name="uniq_assistente_in_lista_aperto",
            )
        ]
        ordering = ["-aggiunto_il"]

    def __str__(self) -> str:
        return f"{self.capo} — lista del Consiglio"


class EsclusoDaLista(models.Model):
    """Chi ha chiesto di uscire da una lista, pur facendone parte per il suo
    servizio. Riammesso, la riga resta."""

    lista = models.ForeignKey(MailingList, on_delete=models.CASCADE, related_name="esclusi")
    capo = models.ForeignKey("anagrafica.Capo", on_delete=models.PROTECT, related_name="+")
    escluso_da = models.ForeignKey(
        "accounts.Utente", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    escluso_il = models.DateTimeField(auto_now_add=True)
    riammesso_da = models.ForeignKey(
        "accounts.Utente", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    riammesso_il = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Escluso da una lista"
        verbose_name_plural = "Esclusi dalle liste"
        constraints = [
            models.UniqueConstraint(
                fields=["lista", "capo"],
                condition=Q(riammesso_il__isnull=True),
                name="uniq_escluso_da_lista_aperto",
            )
        ]
        ordering = ["capo__cognome", "capo__nome"]

    def __str__(self) -> str:
        return f"{self.capo} — {self.lista}"


class EsitoLista(models.Model):
    """Com'è andato un aggiornamento: solo numeri, mai indirizzi."""

    lista = models.ForeignKey(MailingList, on_delete=models.CASCADE, related_name="esiti")
    quando = models.DateTimeField(default=timezone.now)
    entrati = models.PositiveIntegerField(default=0)
    usciti = models.PositiveIntegerField(default=0)
    rifiutati = models.PositiveIntegerField(default=0)
    riuscito = models.BooleanField(default=True)
    messaggio = models.CharField(max_length=300, blank=True)

    class Meta:
        verbose_name = "Esito di un aggiornamento"
        verbose_name_plural = "Esiti degli aggiornamenti"
        ordering = ["-quando", "-pk"]

    def __str__(self) -> str:
        return f"{self.lista}: {self.quando:%d/%m/%Y %H:%M}"


class TurnoAggiornamento(models.Model):
    """Riga unica: un solo aggiornamento alla volta fra processi e container.
    Scaduta la prenotazione, un altro può prendere il posto."""

    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    preso_da = models.CharField(max_length=32, blank=True)
    fino_al = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Turno degli aggiornamenti"
        verbose_name_plural = "Turno degli aggiornamenti"

    def __str__(self) -> str:
        return "Turno degli aggiornamenti"
