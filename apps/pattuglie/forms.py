from __future__ import annotations

import datetime
from collections.abc import Iterable
from dataclasses import dataclass

from django import forms
from django.db import models
from django.utils import timezone

from apps.anagrafica.foca import BREVETTO
from apps.anagrafica.models import Capo
from apps.core.richiesta import verifica_testo
from apps.core.validatori import valida_data
from apps.organizzazione.models import Gruppo, anno_scout_corrente

from .models import (
    AREE_FOCA,
    CAMPI_BLOCCATI_FISSI,
    PROMEMORIA_GIORNI,
    RUOLI_PER_AREA,
    AreaIncarico,
    IncaricoZona,
    NominaZona,
    Partecipazione,
    PattugliaIncarico,
    TipoAppuntamento,
    TipoMandato,
)
from .verbali import ContenutoPunto

# Aree in cui l'invito al Comitato Allargato lo sceglie chi crea l'incarico, oltre
# alle deleghe: per le altre lo decide `organigramma.salva_incarico()`.
AREE_CON_INVITO_A_SCELTA = (AreaIncarico.SUPPORTO,)

# I campi che servono solo in alcune aree: gli altri si vedono sempre. La pagina
# nasconde quelli che non c'entrano (static/js/incarico-form.js); le regole restano
# in `IncaricoZona.clean()`.
AREE_DEL_CAMPO: dict[str, Iterable[str]] = {
    "ruolo_tipo": [area for area, ruoli in RUOLI_PER_AREA.items() if ruoli],
    "ruolo_branca": (AreaIncarico.BRANCHE,),
    "ruolo_settore": (AreaIncarico.SETTORI,),
    "gestisce_foca": sorted(AREE_FOCA),
    "partecipa_comitato": [area for area in AreaIncarico if area != AreaIncarico.DELEGHE],
    "invitato_allargato": AREE_CON_INVITO_A_SCELTA,
}

GRUPPI_DI_CAMPI = (
    ("L'incarico", ("area", "nome", "delega_tematica", "quante_persone", "livello_foca_minimo")),
    ("Accessi in piattaforma", ("ruolo_tipo", "ruolo_branca", "ruolo_settore", "gestisce_foca")),
    ("Pattuglia", ("pattuglia", "nome_pattuglia")),
    (
        "Comitato e Consiglio di Zona",
        ("partecipa_comitato", "invitato_allargato", "partecipa_consiglio"),
    ),
    ("Posizione nell'organigramma", ("ordine",)),
)


# Colonna `titolo` di PuntoAppuntamento e PuntoPredefinito.
TITOLO_PUNTO_MASSIMO = 500


class QuantePersone(models.TextChoices):
    UNA = "UNA", "Una sola"
    DIARCHIA = "DIARCHIA", "Un uomo e una donna (diarchia)"
    PIU = "PIU", "Più persone, senza un numero fisso"


@dataclass
class CampoIncarico:
    campo: forms.BoundField
    aree: str


class ConPostiForm(forms.ModelForm):
    """«Quante persone» è una domanda sola per due campi del modello."""

    quante_persone = forms.ChoiceField(
        label="Quante persone",
        choices=QuantePersone.choices,
        help_text="In diarchia un posto può restare vacante. Con qualcuno in carica non si cambia.",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        i = self.instance
        if i.pk is None:
            self.initial["invitato_allargato"] = None  # nessuna risposta già scelta
        self.fields["quante_persone"].initial = (
            QuantePersone.PIU
            if i.piu_persone
            else QuantePersone.DIARCHIA if i.diarchia else QuantePersone.UNA
        )

    def _post_clean(self):
        quante = self.cleaned_data.get("quante_persone")
        if quante:
            self.instance.diarchia = quante == QuantePersone.DIARCHIA
            self.instance.piu_persone = quante == QuantePersone.PIU
        super()._post_clean()  # type: ignore[misc]


class IncaricoZonaForm(ConPostiForm):
    """Tutti gli incarichi tranne le deleghe, che hanno `DelegaForm`."""

    invitato_allargato = forms.TypedChoiceField(
        label="Invitato al Comitato di Zona Allargato",
        choices=[("", "Scegli…"), ("True", "Sì, senza diritto di voto"), ("False", "No")],
        coerce=lambda valore: valore == "True",
        empty_value=None,
        required=False,
        help_text="Chi è in Comitato ne fa già parte: per lui scegli No.",
    )

    class Meta:
        model = IncaricoZona
        fields = [
            "area",
            "nome",
            "delega_tematica",
            "livello_foca_minimo",
            "ruolo_tipo",
            "ruolo_branca",
            "ruolo_settore",
            "gestisce_foca",
            "pattuglia",
            "nome_pattuglia",
            "partecipa_comitato",
            "invitato_allargato",
            "partecipa_consiglio",
            "ordine",
        ]
        labels = {
            "delega_tematica": "Di che cosa si occupa (facoltativo)",
            "partecipa_comitato": "Partecipa al Comitato di Zona",
            "partecipa_consiglio": "Partecipa al Consiglio di Zona",
        }
        help_texts = {
            "delega_tematica": "Si legge sotto il nome nell'organigramma.",
            "livello_foca_minimo": "Si può nominare anche sotto questo livello, scrivendo il "
            "motivo. In Comitato serve sempre 5 - Brevetto Nomina a Capo.",
            "ruolo_tipo": "Gli accessi che la nomina apre. Scadono con l'incarico.",
            "gestisce_foca": "Vede l'elenco dei tirocinanti di tutta la Zona e decide chi è in "
            "tirocinio e chi lo ha completato.",
            "pattuglia": "Chi riceve l'incarico guida la pattuglia e ne fa parte.",
            "nome_pattuglia": "Se vuoto: «Pattuglia» e il nome dell'incarico.",
            "partecipa_consiglio": "Vale per questo incarico: chi partecipa già per un altro "
            "motivo, per esempio come membro eletto, mantiene quel diritto.",
            "ordine": "Posizione nella sua area: prima i numeri più bassi.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        i = self.instance
        if i.fisso:
            for nome in (*CAMPI_BLOCCATI_FISSI, "invitato_allargato", "gestisce_foca"):
                self.fields.pop(nome, None)
            del self.fields["quante_persone"]
            return
        escluse = {AreaIncarico.DELEGHE, AreaIncarico.COMITATO} - {i.area}
        area = self.fields["area"]
        area.choices = [c for c in area.choices if c[0] not in escluse]
        # Nel Comitato lo imposta il service layer: può mancare o essere diverso.
        self.fields["livello_foca_minimo"].required = False
        # La pagina non manda i campi che l'area scelta non prevede.
        self.fields["partecipa_comitato"].required = False

    def gruppi(self) -> list[tuple[str, list[CampoIncarico]]]:
        """I campi per la pagina, con le aree in cui servono (vuoto: sempre)."""
        gruppi = []
        for titolo, nomi in GRUPPI_DI_CAMPI:
            campi = [
                CampoIncarico(self[nome], " ".join(AREE_DEL_CAMPO.get(nome, ())))
                for nome in nomi
                if nome in self.fields
            ]
            if campi:
                gruppi.append((titolo, campi))
        return gruppi

    @property
    def ruoli_per_area(self) -> dict[str, list[str]]:
        return {str(area): sorted(ruoli) for area, ruoli in RUOLI_PER_AREA.items()}

    def clean(self):
        dati = super().clean()
        if "livello_foca_minimo" in self.fields and dati.get("livello_foca_minimo") is None:
            dati["livello_foca_minimo"] = IncaricoZona._meta.get_field(
                "livello_foca_minimo"
            ).get_default()
        if "partecipa_comitato" in self.fields and not dati.get("partecipa_comitato"):
            dati["partecipa_comitato"] = Partecipazione.NO
        if "invitato_allargato" in self.fields and dati.get("invitato_allargato") is None:
            if dati.get("area") in AREE_CON_INVITO_A_SCELTA:
                self.add_error("invitato_allargato", "Scegli se invitare chi avrà l'incarico.")
            dati["invitato_allargato"] = False
        return dati

    def _post_clean(self):
        # Il Comitato vuole sempre il livello 5: si allinea prima dei controlli
        # del modello, così chi crea l'incarico non deve ricordarselo.
        if self.cleaned_data.get("area") == AreaIncarico.COMITATO:
            self.cleaned_data["livello_foca_minimo"] = BREVETTO
        super()._post_clean()


def _si_no(label: str, help_text: str = "", *, da_scegliere: bool = False):
    scelte = [("False", "No"), ("True", "Sì")]
    return forms.TypedChoiceField(
        label=label,
        choices=[("", "Scegli…"), *scelte] if da_scegliere else scelte,
        coerce=lambda valore: valore == "True",
        help_text=help_text,
    )


class DelegaForm(ConPostiForm):
    """Creazione e modifica di una delega: solo ciò che per una delega ha senso.
    Non dà mai un posto in Comitato né un ruolo (`IncaricoZona.clean()`)."""

    ALTRE_OPZIONI = ("livello_foca_minimo", "ordine")

    preferenza_comitato = _si_no(
        "Scelta preferenziale nel Comitato",
        "Quando scegli a chi affidarla vedi prima i membri del Comitato di Zona. Puoi sempre "
        "scegliere un altro capo.",
    )
    invitato_allargato = _si_no(
        "Invitato al Comitato di Zona Allargato",
        "Senza diritto di voto. Chi è in Comitato ne fa già parte.",
        da_scegliere=True,
    )
    pattuglia = forms.ChoiceField(
        label="Ha una pattuglia",
        choices=[(PattugliaIncarico.NESSUNA, "No"), (PattugliaIncarico.MANUALE, "Sì")],
        help_text="I componenti li scelgono Segreteria e RdZ. Chi riceve la delega la guida.",
    )
    gestisce_foca = _si_no(
        "Gestisce la Formazione Capi",
        "Di norma no. Con Sì vede l'elenco dei tirocinanti di tutta la Zona e decide chi è in "
        "tirocinio e chi lo ha completato.",
    )

    class Meta:
        model = IncaricoZona
        fields = [
            "nome",
            "delega_tematica",
            "preferenza_comitato",
            "invitato_allargato",
            "partecipa_consiglio",
            "pattuglia",
            "nome_pattuglia",
            "gestisce_foca",
            "livello_foca_minimo",
            "ordine",
        ]
        labels = {
            "nome": "Nome della delega",
            "delega_tematica": "Di che cosa si occupa (facoltativo)",
            "partecipa_consiglio": "Partecipa al Consiglio di Zona",
        }
        help_texts = {
            "delega_tematica": "Si legge sotto il nome nell'organigramma.",
            "partecipa_consiglio": "Vale per la delega: chi partecipa già per un altro motivo, "
            "per esempio come membro eletto, mantiene quel diritto.",
            "nome_pattuglia": "Se vuoto: «Pattuglia» e il nome della delega.",
            "livello_foca_minimo": "Si può nominare anche sotto questo livello, scrivendo il "
            "motivo.",
            "ordine": "Posizione fra le deleghe nell'organigramma: prima i numeri più bassi.",
        }

    field_order = ["nome", "delega_tematica", "quante_persone"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["partecipa_consiglio"].choices = [
            (Partecipazione.NO, "No"),
            (Partecipazione.SENZA_VOTO, "Sì, senza diritto di voto"),
            (Partecipazione.CON_VOTO, "Sì, con diritto di voto"),
        ]

    def principali(self) -> list[forms.BoundField]:
        return [campo for campo in self if campo.name not in self.ALTRE_OPZIONI]

    def altre(self) -> list[forms.BoundField]:
        return [self[nome] for nome in self.ALTRE_OPZIONI]

    @property
    def altre_aperte(self) -> bool:
        return any(nome in self.errors for nome in self.ALTRE_OPZIONI)


def _data(**kwargs) -> forms.DateField:
    return forms.DateField(
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        validators=[valida_data],
        **kwargs,
    )


class ComponenteForm(forms.Form):
    codice_socio = forms.CharField(
        max_length=20,
        widget=forms.HiddenInput,
        error_messages={"required": "Scegli una persona dall'elenco."},
    )

    def clean_codice_socio(self) -> Capo:
        capo = Capo.objects.filter(pk=self.cleaned_data["codice_socio"]).first()
        if capo is None:
            raise forms.ValidationError("Scegli una persona dall'elenco.")
        return capo


class SpostamentoForm(ComponenteForm):
    gruppo_servizio = forms.ModelChoiceField(
        label="Gruppo in cui farà servizio", queryset=Gruppo.objects.none()
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["gruppo_servizio"].queryset = Gruppo.objects.attivi(  # type: ignore[attr-defined]
            anno_scout_corrente()
        ).filter(
            is_comitato_zona=False
        )


class NominaForm(ComponenteForm):
    data_inizio = _data(label="Dal")
    data_fine = _data(label="Al")
    motivo = forms.CharField(label="Motivo", max_length=300, required=False)


class CessaForm(forms.Form):
    """`deleghe` sono quelle mostrate nella pagina, `chiudi_deleghe` quelle rimaste
    con la spunta. Una delega non mostrata si chiude con il mandato."""

    ultimo_giorno = forms.DateField(
        required=False,
        validators=[valida_data],
        error_messages={"invalid": "L'ultimo giorno non è una data valida."},
    )
    deleghe = forms.ModelMultipleChoiceField(NominaZona.objects.all(), required=False)
    chiudi_deleghe = forms.ModelMultipleChoiceField(NominaZona.objects.all(), required=False)

    def deleghe_da_tenere(self) -> list[NominaZona]:
        chiuse = set(self.cleaned_data["chiudi_deleghe"])
        return [n for n in self.cleaned_data["deleghe"] if n not in chiuse]


def righe(testo: str) -> list[str]:
    """Un elemento per riga, senza numerazione né righe vuote. Sono titoli di
    punti all'ordine del giorno: ognuno ha il limite della colonna."""
    pulite = (riga.strip().lstrip("-•").strip() for riga in testo.splitlines())
    elenco = [r for r in pulite if r]
    for numero, titolo in enumerate(elenco, start=1):
        verifica_testo(titolo, TITOLO_PUNTO_MASSIMO, campo=f"Punto {numero}")
    return elenco


def _ora(**kwargs) -> forms.TimeField:
    return forms.TimeField(widget=forms.TimeInput(attrs={"type": "time"}, format="%H:%M"), **kwargs)


def _istante(giorno: datetime.date, ora: datetime.time) -> datetime.datetime:
    return timezone.make_aware(datetime.datetime.combine(giorno, ora))


class ScadenzaForm(forms.Form):
    nuova_fine = _data(label="Nuovo ultimo giorno")


class DelegaPersonaForm(forms.Form):
    """Dalla scheda della persona: la verifica e la conferma sono quelle di ogni
    nomina."""

    delega = forms.ChoiceField(label="Delega")

    def __init__(self, *args, libere=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["delega"].choices = [("", "Scegli…")] + [
            (
                f"{i.pk}:{posto}",
                f"{i.nome} ({posto.label.lower()})" if posto in ("M", "F") else i.nome,
            )
            for i, posto in libere
        ]


class TutorForm(forms.Form):
    """Più gruppi a una persona, dalla sua scheda."""

    gruppi = forms.ModelMultipleChoiceField(
        label="Gruppi", queryset=Gruppo.objects.none(), widget=forms.CheckboxSelectMultiple
    )
    dal = _data(
        label="Dal",
        help_text="Fino alla fine dell'anno associativo, o del mandato in Comitato se finisce "
        "prima.",
    )

    def __init__(self, *args, gruppi=(), tutor=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["gruppi"].queryset = Gruppo.objects.filter(
            pk__in=[g.pk for g in gruppi]
        ).order_by("nome")
        attuali = tutor or {}

        def etichetta(gruppo):
            if (capo := attuali.get(gruppo.pk)) is None:
                return gruppo.nome
            return f"{gruppo.nome} (ora {capo.nome} {capo.cognome}, che verrebbe sostituito)"

        self.fields["gruppi"].label_from_instance = etichetta


class RigaTutorForm(forms.Form):
    """Una riga della tabella dei tutor: il prefisso è il codice del gruppo."""

    tutor = forms.ChoiceField(label="Tutor", required=False)
    dal = _data(label="Dal", required=False)
    visto = forms.CharField(required=False, max_length=100, widget=forms.HiddenInput)

    def __init__(self, *args, candidati=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["tutor"].choices = [("", "Nessun tutor")] + [
            (c.pk, f"{c.nome} {c.cognome}") for c in candidati
        ]


class MandatoPassatoForm(forms.Form):
    tipo = forms.ChoiceField(label="Mandato", choices=TipoMandato.choices)
    dal = _data(label="Dal")
    al = _data(label="Al")


class PassaggioForm(forms.Form):
    """A chi passa una delega, e da quando."""

    persona = forms.ChoiceField(label="A chi")
    dal = _data(label="Dal")

    def __init__(self, *args, membri=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["persona"].choices = [
            (m.capo.pk, f"{m.capo.nome} {m.capo.cognome}") for m in membri
        ]


class AppuntamentoForm(forms.Form):
    """Campi comuni a riunioni ed eventi. `valori()` dà quelli del modello."""

    tipo: str

    titolo = forms.CharField(max_length=150)
    giorno = _data(label="Giorno")

    def valori(self) -> dict:
        raise NotImplementedError


class RiunioneForm(AppuntamentoForm):
    tipo = TipoAppuntamento.RIUNIONE

    ora_inizio = _ora(label="Dalle")
    ora_fine = _ora(label="Alle", help_text="Se finisce dopo mezzanotte va bene lo stesso.")
    luogo = forms.CharField(
        max_length=200, required=False, help_text="Vuoto se la riunione è solo online."
    )
    link = forms.URLField(
        label="Link per partecipare online",
        max_length=200,
        required=False,
        assume_scheme="https",
    )
    punti_predefiniti = forms.MultipleChoiceField(
        label="Punti previsti dallo Statuto",
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )
    ordine_del_giorno = forms.CharField(
        label="Ordine del giorno",
        max_length=10_000,
        widget=forms.Textarea(attrs={"rows": 6}),
        required=False,
        help_text="Un punto per riga.",
    )
    promemoria_giorni = forms.IntegerField(
        label="Promemoria per email: giorni prima",
        required=False,
        min_value=1,
        max_value=30,
        initial=PROMEMORIA_GIORNI,
        help_text="Vuoto: nessun promemoria.",
    )

    def __init__(self, *args, predefiniti: list[str] | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["titolo"].initial = "Riunione"
        if predefiniti:
            campo = self.fields["punti_predefiniti"]
            campo.choices = [(p, p) for p in predefiniti]  # type: ignore[attr-defined]
            self.fields["ordine_del_giorno"].label = "Altri punti"
        else:
            del self.fields["punti_predefiniti"]

    def clean_ordine_del_giorno(self) -> str:
        testo = self.cleaned_data["ordine_del_giorno"]
        righe(testo)
        return testo

    def clean(self):
        dati = super().clean()
        if dati.get("ora_inizio") and dati.get("ora_inizio") == dati.get("ora_fine"):
            self.add_error("ora_fine", "La fine deve venire dopo l'inizio.")
        dati["punti"] = [
            *dati.get("punti_predefiniti", []),
            *righe(dati.get("ordine_del_giorno", "")),
        ]
        if not dati["punti"] and "ordine_del_giorno" not in self.errors:
            self.add_error("ordine_del_giorno", "Serve almeno un punto all'ordine del giorno.")
        return dati

    def valori(self) -> dict:
        d = self.cleaned_data
        giorno_fine = d["giorno"]
        if d["ora_fine"] < d["ora_inizio"]:
            giorno_fine += datetime.timedelta(days=1)
        return {
            "titolo": d["titolo"],
            "inizio": _istante(d["giorno"], d["ora_inizio"]),
            "fine": _istante(giorno_fine, d["ora_fine"]),
            "luogo": d["luogo"],
            "link": d["link"],
            "promemoria_giorni": d["promemoria_giorni"],
        }

    @staticmethod
    def iniziali(appuntamento, predefiniti: list[str]) -> dict:
        titoli = [p.titolo for p in appuntamento.punti.all()]
        return {
            "titolo": appuntamento.titolo,
            "giorno": appuntamento.giorno,
            "ora_inizio": timezone.localtime(appuntamento.inizio).time(),
            "ora_fine": timezone.localtime(appuntamento.fine).time(),
            "luogo": appuntamento.luogo,
            "link": appuntamento.link,
            "punti_predefiniti": [t for t in titoli if t in predefiniti],
            "ordine_del_giorno": "\n".join(t for t in titoli if t not in predefiniti),
            "promemoria_giorni": appuntamento.promemoria_giorni,
        }


class EventoForm(AppuntamentoForm):
    tipo = TipoAppuntamento.EVENTO

    data_fine = _data(label="Fino al", required=False, help_text="Vuoto se dura un giorno.")
    ora_inizio = _ora(label="Dalle", required=False, help_text="Vuoto: tutto il giorno.")
    ora_fine = _ora(label="Alle", required=False)
    luogo = forms.CharField(max_length=200, required=False)
    descrizione = forms.CharField(
        max_length=5000, widget=forms.Textarea(attrs={"rows": 4}), required=False
    )

    def clean(self):
        dati = super().clean()
        if bool(dati.get("ora_inizio")) != bool(dati.get("ora_fine")):
            self.add_error("ora_fine", "Indica sia l'inizio sia la fine, o nessuno dei due.")
        elif not self.errors:
            valori = self.valori()
            if valori["fine"] <= valori["inizio"]:
                self.add_error("data_fine", "La fine deve venire dopo l'inizio.")
        return dati

    def valori(self) -> dict:
        d = self.cleaned_data
        intera = d["ora_inizio"] is None
        return {
            "titolo": d["titolo"],
            "inizio": _istante(d["giorno"], d["ora_inizio"] or datetime.time.min),
            "fine": _istante(d["data_fine"] or d["giorno"], d["ora_fine"] or datetime.time(23, 59)),
            "giornata_intera": intera,
            "luogo": d["luogo"],
            "descrizione": d["descrizione"],
        }

    @staticmethod
    def iniziali(appuntamento, predefiniti: list[str]) -> dict:
        intera = appuntamento.giornata_intera
        return {
            "titolo": appuntamento.titolo,
            "giorno": appuntamento.giorno,
            "data_fine": appuntamento.ultimo_giorno,
            "ora_inizio": None if intera else timezone.localtime(appuntamento.inizio).time(),
            "ora_fine": None if intera else timezone.localtime(appuntamento.fine).time(),
            "luogo": appuntamento.luogo,
            "descrizione": appuntamento.descrizione,
        }


def _testo(rows: int = 3, **kwargs) -> forms.CharField:
    return forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": rows}), **kwargs)


class VerbaleForm(forms.Form):
    """Il verbale, con testo, decisioni e compiti di ogni punto."""

    ora_apertura = _ora(label="Ora di apertura")
    ora_chiusura = _ora(label="Ora di chiusura")
    premessa = _testo(label="Premessa")
    varie_ed_eventuali = _testo(label="Varie ed eventuali")

    def __init__(self, *args, punti, **kwargs):
        super().__init__(*args, **kwargs)
        self.punti = list(punti)
        for punto in self.punti:
            for nome, etichetta, righe_campo in (
                ("testo", "Discussione", 4),
                ("decisioni", "Decisioni", 2),
                ("compiti", "Compiti: chi fa che cosa", 2),
            ):
                self.fields[f"{nome}_{punto.pk}"] = _testo(
                    righe_campo, label=etichetta, initial=getattr(punto, nome)
                )

    def campi_dei_punti(self):
        return [
            (p, [self[f"{nome}_{p.pk}"] for nome in ("testo", "decisioni", "compiti")])
            for p in self.punti
        ]

    def testi(self) -> dict[int, ContenutoPunto]:
        return {
            p.pk: ContenutoPunto(
                *(self.cleaned_data[f"{nome}_{p.pk}"] for nome in ("testo", "decisioni", "compiti"))
            )
            for p in self.punti
        }

    def valori(self) -> dict:
        campi = ("ora_apertura", "ora_chiusura", "premessa", "varie_ed_eventuali")
        return {campo: self.cleaned_data[campo] for campo in campi}
