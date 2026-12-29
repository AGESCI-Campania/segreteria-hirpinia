"""Organigramma di Zona (D-72): gli incarichi di un anno associativo e chi li
ricopre. Si scrivono solo da `organigramma.py` e `nomine.py`."""

from __future__ import annotations

import datetime
from dataclasses import dataclass

from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from apps.accounts.models import Ruolo
from apps.accounts.ruoli_derivati import ChiaveRuolo
from apps.anagrafica.foca import BREVETTO, SCELTE_LIVELLO_FOCA


class AreaIncarico(models.TextChoices):
    COMITATO = "COMITATO", "Comitato di Zona"
    DELEGHE = "DELEGHE", "Deleghe"
    BRANCHE = "BRANCHE", "Branche"
    SETTORI = "SETTORI", "Settori"
    SUPPORTO = "SUPPORTO", "Supporto tecnico"


class Partecipazione(models.TextChoices):
    NO = "NO", "Non partecipa"
    CON_VOTO = "CON_VOTO", "Con diritto di voto"
    SENZA_VOTO = "SENZA_VOTO", "Senza diritto di voto"


class PattugliaIncarico(models.TextChoices):
    NESSUNA = "NESSUNA", "Nessuna pattuglia"
    AUTORIZZAZIONI = "AUTORIZZAZIONI", "Componenti dalle autorizzazioni (branca)"
    MANUALE = "MANUALE", "Componenti scelti da Segreteria e RdZ"


class Posto(models.TextChoices):
    MASCHILE = "M", "Posto maschile"
    FEMMINILE = "F", "Posto femminile"
    UNICO = "UNICO", "Posto unico"
    VARI = "VARI", "Più persone"


class RuoloInZona(models.TextChoices):
    """Sottoinsieme di `Ruolo.Tipo` assegnabile da una nomina: mai ADMIN,
    SEGRETERIA o CG (`ruoli_derivati.TIPI_RUOLO_DA_NOMINA`)."""

    RDZ = Ruolo.Tipo.RDZ.value, "Responsabile di Zona"
    AEZ = Ruolo.Tipo.AEZ.value, "Assistente Ecclesiastico di Zona"
    MCZ = Ruolo.Tipo.MCZ.value, "Membro Comitato di Zona"
    CGZ = Ruolo.Tipo.CGZ.value, "Consigliere Generale di Zona"
    IABZ = Ruolo.Tipo.IABZ.value, "Incaricato alla Branca di Zona"
    ISZ = Ruolo.Tipo.ISZ.value, "Incaricato ai Settori di Zona"


# Un ruolo di Comitato fuori dall'area Comitato aggirerebbe il livello 5.
RUOLI_PER_AREA: dict[str, frozenset[str]] = {
    AreaIncarico.COMITATO: frozenset(
        {RuoloInZona.RDZ, RuoloInZona.AEZ, RuoloInZona.MCZ, RuoloInZona.CGZ}
    ),
    AreaIncarico.DELEGHE: frozenset(),
    AreaIncarico.BRANCHE: frozenset({RuoloInZona.IABZ}),
    AreaIncarico.SETTORI: frozenset({RuoloInZona.ISZ}),
    AreaIncarico.SUPPORTO: frozenset(),
}


class IncaricoFisso(models.TextChoices):
    """Incarichi che ci sono ogni anno, anche vacanti. L'etichetta è il nome con
    cui nascono, poi modificabile."""

    RDZ = "RDZ", "Responsabili di Zona"
    AEZ = "AEZ", "Assistente Ecclesiastico di Zona"
    MEMBRI = "MEMBRI", "Membri eletti del Comitato"
    CONSIGLIERE = "CONSIGLIERE", "Consigliere Generale"
    IABZ_LC = "IABZ_LC", "Incaricati L/C"
    IABZ_EG = "IABZ_EG", "Incaricati E/G"
    IABZ_RS = "IABZ_RS", "Incaricati R/S"


@dataclass(frozen=True)
class DefinizioneFisso:
    """Valori iniziali di un incarico fisso, con i nomi dei campi del modello."""

    area: AreaIncarico
    ruolo_tipo: RuoloInZona
    partecipa_comitato: Partecipazione
    partecipa_consiglio: Partecipazione
    diarchia: bool = False
    piu_persone: bool = False
    ruolo_branca: str = ""
    pattuglia: PattugliaIncarico = PattugliaIncarico.NESSUNA


def _fisso_di_branca(branca: str) -> DefinizioneFisso:
    return DefinizioneFisso(
        AreaIncarico.BRANCHE,
        RuoloInZona.IABZ,
        Partecipazione.NO,
        Partecipazione.SENZA_VOTO,
        diarchia=True,
        ruolo_branca=branca,
        pattuglia=PattugliaIncarico.AUTORIZZAZIONI,
    )


# Unica definizione degli incarichi fissi, nell'ordine in cui si leggono.
INCARICHI_FISSI: dict[IncaricoFisso, DefinizioneFisso] = {
    IncaricoFisso.RDZ: DefinizioneFisso(
        AreaIncarico.COMITATO,
        RuoloInZona.RDZ,
        Partecipazione.CON_VOTO,
        Partecipazione.CON_VOTO,
        diarchia=True,
    ),
    IncaricoFisso.AEZ: DefinizioneFisso(
        AreaIncarico.COMITATO, RuoloInZona.AEZ, Partecipazione.CON_VOTO, Partecipazione.CON_VOTO
    ),
    IncaricoFisso.MEMBRI: DefinizioneFisso(
        AreaIncarico.COMITATO,
        RuoloInZona.MCZ,
        Partecipazione.CON_VOTO,
        Partecipazione.CON_VOTO,
        piu_persone=True,
    ),
    IncaricoFisso.CONSIGLIERE: DefinizioneFisso(
        AreaIncarico.COMITATO,
        RuoloInZona.CGZ,
        Partecipazione.SENZA_VOTO,
        Partecipazione.CON_VOTO,
        piu_persone=True,
    ),
    IncaricoFisso.IABZ_LC: _fisso_di_branca(Ruolo.Branca.LC),
    IncaricoFisso.IABZ_EG: _fisso_di_branca(Ruolo.Branca.EG),
    IncaricoFisso.IABZ_RS: _fisso_di_branca(Ruolo.Branca.RS),
}

# Aree in cui un incarico può gestire la Formazione Capi (D-76).
AREE_FOCA = frozenset({AreaIncarico.DELEGHE, AreaIncarico.SETTORI, AreaIncarico.SUPPORTO})

# Ciò che di un incarico fisso non si cambia: `organigramma.salva_incarico()`.
CAMPI_BLOCCATI_FISSI = (
    "area",
    "diarchia",
    "piu_persone",
    "ruolo_tipo",
    "ruolo_branca",
    "ruolo_settore",
    "partecipa_comitato",
    "livello_foca_minimo",
)


class IncaricoZona(models.Model):
    """Una casella dell'organigramma, per un anno associativo."""

    anno_scout = models.IntegerField("Anno associativo")
    nome = models.CharField("Nome dell'incarico", max_length=120)
    area = models.CharField(max_length=10, choices=AreaIncarico.choices)
    livello_foca_minimo = models.PositiveSmallIntegerField(
        "Livello Fo.Ca. minimo",
        choices=SCELTE_LIVELLO_FOCA,
        default=3,
        help_text="Nell'area Comitato vale sempre 5 - Brevetto Nomina a Capo.",
    )
    diarchia = models.BooleanField(
        "Diarchia: un uomo e una donna",
        default=True,
        help_text="Senza diarchia e senza «più persone» l'incarico ha una sola persona.",
    )
    piu_persone = models.BooleanField(
        "Più persone, senza un numero fisso",
        default=False,
        help_text="In alternativa alla diarchia.",
    )
    pattuglia = models.CharField(
        max_length=15, choices=PattugliaIncarico.choices, default=PattugliaIncarico.NESSUNA
    )
    nome_pattuglia = models.CharField(
        "Nome della pattuglia",
        max_length=120,
        blank=True,
        help_text="Solo con i componenti scelti a mano. Se vuoto: «Pattuglia» e il nome "
        "dell'incarico.",
    )
    organo = models.ForeignKey(
        "pattuglie.Organo",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        editable=False,
        related_name="incarichi",
        help_text="La pattuglia dell'incarico: la imposta `organigramma.salva_incarico()`.",
    )
    partecipa_comitato = models.CharField(
        "Comitato di Zona",
        max_length=10,
        choices=Partecipazione.choices,
        default=Partecipazione.NO,
    )
    partecipa_consiglio = models.CharField(
        "Consiglio di Zona",
        max_length=10,
        choices=Partecipazione.choices,
        default=Partecipazione.NO,
    )
    invitato_allargato = models.BooleanField(
        "Invitato al Comitato di Zona Allargato",
        default=False,
        help_text="Senza diritto di voto. Lo normalizza `organigramma.salva_incarico()`.",
    )
    delega_tematica = models.CharField("Delega tematica", max_length=200, blank=True)
    gestisce_foca = models.BooleanField(
        "Gestisce la Formazione Capi",
        default=False,
        db_default=False,
        help_text="Solo per Deleghe, Settori e Supporto tecnico. Chi ha l'incarico vede l'elenco "
        "dei tirocinanti di tutta la Zona e decide chi è in tirocinio e chi lo ha completato.",
    )
    preferenza_comitato = models.BooleanField(
        "Scelta preferenziale nel Comitato",
        default=False,
        db_default=False,
        help_text="Solo per le deleghe. Chi nomina vede prima i membri del Comitato, ma può "
        "scegliere chiunque.",
    )
    ruolo_tipo = models.CharField(
        "Ruolo in Zona",
        max_length=10,
        choices=RuoloInZona.choices,
        blank=True,
        help_text="Si assegna da solo a chi viene nominato e scade con l'incarico.",
    )
    ruolo_branca = models.CharField(
        "Branca", max_length=5, choices=Ruolo.Branca.choices, blank=True
    )
    ruolo_settore = models.CharField("Settore", max_length=100, blank=True)
    ordine = models.PositiveSmallIntegerField(default=0)
    fisso = models.CharField(
        max_length=15,
        choices=IncaricoFisso.choices,
        blank=True,
        default="",
        editable=False,
        help_text="Vuoto per gli incarichi ordinari.",
    )

    class Meta:
        verbose_name = "Incarico di Zona"
        verbose_name_plural = "Incarichi di Zona"
        constraints = [
            models.UniqueConstraint(
                fields=["anno_scout", "nome"],
                name="uniq_incarico_zona_anno_nome",
                violation_error_message="In questo anno c'è già un incarico con questo nome.",
            ),
            models.UniqueConstraint(
                fields=["anno_scout", "fisso"],
                condition=~models.Q(fisso=""),
                name="uniq_incarico_zona_anno_fisso",
            ),
        ]
        ordering = ["anno_scout", "area", "ordine", "nome"]

    def __str__(self) -> str:
        return f"{self.nome} ({self.anno_scout - 1}/{self.anno_scout})"

    def in_ogni_anno(self) -> models.QuerySet[IncaricoZona]:
        """Lo stesso incarico negli organigrammi di tutti gli anni, questo compreso."""
        if self.fisso:
            return IncaricoZona.objects.filter(fisso=self.fisso)
        return IncaricoZona.objects.filter(
            models.Q(fisso="", area=self.area, nome__iexact=self.nome) | models.Q(pk=self.pk)
        )

    @property
    def posti(self) -> list[Posto]:
        if self.piu_persone:
            return [Posto.VARI]
        return [Posto.MASCHILE, Posto.FEMMINILE] if self.diarchia else [Posto.UNICO]

    @property
    def controlla_foca(self) -> bool:
        """L'Assistente Ecclesiastico è l'unica eccezione (decisione di Andrea
        del 24/12/2026)."""
        return self.ruolo_tipo != RuoloInZona.AEZ

    @property
    def partecipazione_allargato(self) -> str:
        if self.partecipa_comitato != Partecipazione.NO:
            return "Ne fa parte come nel Comitato di Zona"
        return "Invitato, senza diritto di voto" if self.invitato_allargato else "Non partecipa"

    @property
    def chiave_ruolo(self) -> ChiaveRuolo | None:
        if not self.ruolo_tipo:
            return None
        return ChiaveRuolo(self.ruolo_tipo, self.ruolo_branca, self.ruolo_settore)

    def clean(self):
        super().clean()
        errori = {}
        if self.diarchia and self.piu_persone:
            errori["piu_persone"] = "Scegli la diarchia o più persone, non entrambe."
        if self.ruolo_tipo and self.ruolo_tipo not in RUOLI_PER_AREA.get(self.area, frozenset()):
            errori["ruolo_tipo"] = "Questo ruolo non è previsto per l'area scelta."
        if self.ruolo_tipo == RuoloInZona.IABZ and not self.ruolo_branca:
            errori["ruolo_branca"] = "Obbligatoria per un incaricato alla branca."
        if self.ruolo_tipo != RuoloInZona.IABZ and self.ruolo_branca:
            errori["ruolo_branca"] = "Si indica solo per un incaricato alla branca."
        if self.ruolo_tipo == RuoloInZona.ISZ and not self.ruolo_settore:
            errori["ruolo_settore"] = "Obbligatorio per un incaricato ai settori."
        if self.ruolo_tipo != RuoloInZona.ISZ and self.ruolo_settore:
            errori["ruolo_settore"] = "Si indica solo per un incaricato ai settori."
        if (
            self.pattuglia == PattugliaIncarico.AUTORIZZAZIONI
            and self.ruolo_tipo != RuoloInZona.IABZ
        ):
            errori["pattuglia"] = (
                "I componenti dalle autorizzazioni valgono solo per un incaricato alla branca."
            )
        if self.area == AreaIncarico.DELEGHE and self.partecipa_comitato != Partecipazione.NO:
            errori["partecipa_comitato"] = (
                "Una delega non fa entrare nel Comitato: ne fanno parte gli eletti."
            )
        if self.gestisce_foca and self.area not in AREE_FOCA:
            errori["gestisce_foca"] = "Si sceglie solo per Deleghe, Settori e Supporto tecnico."
        if self.area == AreaIncarico.COMITATO and self.livello_foca_minimo != BREVETTO:
            errori["livello_foca_minimo"] = "Nell'area Comitato serve 5 - Brevetto Nomina a Capo."
        if errori:
            raise ValidationError(errori)


class NominaQuerySet(models.QuerySet["NominaZona"]):
    def aperte(self) -> NominaQuerySet:
        """In corso o preparate per una data futura."""
        return self.filter(cessata_il__isnull=True, data_fine__gte=timezone.localdate())

    def alla(self, giorno: datetime.date) -> NominaQuerySet:
        """In carica in quel giorno, anche passato. Il giorno della cessazione
        l'incarico è già chiuso, come il suo ruolo; una nomina arrivata alla sua
        fine naturale vale invece fino all'ultimo giorno compreso."""
        return self.filter(data_inizio__lte=giorno, data_fine__gte=giorno).filter(
            models.Q(cessata_il__isnull=True)
            | models.Q(cessata_il__gt=giorno)
            | models.Q(cessata_il__gte=models.F("data_fine"))
        )


class NominaZona(models.Model):
    """Chi ricopre un posto, da quando a quando. Non si cancella: si cessa."""

    incarico = models.ForeignKey(IncaricoZona, on_delete=models.PROTECT, related_name="nomine")
    capo = models.ForeignKey(
        "anagrafica.Capo", on_delete=models.PROTECT, related_name="nomine_zona"
    )
    posto = models.CharField(max_length=5, choices=Posto.choices)
    data_inizio = models.DateField("Dal")
    data_fine = models.DateField("Al", help_text="Fine prevista dell'incarico.")
    cessata_il = models.DateField(null=True, blank=True, help_text="Attiva se vuoto.")
    livello_foca_alla_nomina = models.IntegerField(null=True, blank=True)
    motivo_deroga = models.CharField("Motivo", max_length=300, blank=True)
    nominato_da = models.ForeignKey(
        "accounts.Utente", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    riportata_da = models.OneToOneField(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="riportata_in",
        help_text="Nomina dell'anno prima di cui questa è il seguito.",
    )
    creata_il = models.DateTimeField(auto_now_add=True)

    objects = NominaQuerySet.as_manager()

    class Meta:
        verbose_name = "Nomina di Zona"
        verbose_name_plural = "Nomine di Zona"
        # Che i periodi non si sovrappongano lo garantisce `nomine.nomina()`, con
        # un blocco sull'incarico: qui solo l'ultima difesa.
        constraints = [
            models.UniqueConstraint(
                fields=["incarico", "posto", "data_inizio"],
                condition=models.Q(cessata_il__isnull=True) & ~models.Q(posto=Posto.VARI),
                name="uniq_nomina_zona_posto_attivo",
            ),
            models.UniqueConstraint(
                fields=["incarico", "capo", "data_inizio"],
                condition=models.Q(cessata_il__isnull=True),
                name="uniq_nomina_zona_capo_attivo",
            ),
        ]
        ordering = ["incarico", "posto", "-data_inizio"]

    def __str__(self) -> str:
        return f"{self.capo} — {self.incarico}"

    @property
    def futura(self) -> bool:
        return self.data_inizio > timezone.localdate()

    def in_carica_il(self, giorno: datetime.date) -> bool:
        """Come `NominaQuerySet.alla()`, per una nomina già letta."""
        return self.data_inizio <= giorno <= self.data_fine and (
            self.cessata_il is None or self.cessata_il > giorno or self.cessata_il >= self.data_fine
        )

    @property
    def mai_iniziata(self) -> bool:
        """Annullata prima del giorno in cui doveva partire."""
        return self.cessata_il is not None and self.cessata_il < self.data_inizio
