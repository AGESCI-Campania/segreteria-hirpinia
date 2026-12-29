from __future__ import annotations

import datetime

from django import forms
from django.utils import timezone

from apps.anagrafica.foca import BREVETTO
from apps.anagrafica.models import Capo
from apps.organizzazione.models import Gruppo, anno_scout_corrente

from .models import (
    CAMPI_BLOCCATI_FISSI,
    PROMEMORIA_GIORNI,
    AreaIncarico,
    IncaricoZona,
    TipoAppuntamento,
)
from .verbali import ContenutoPunto

# Aree in cui l'invito al Comitato Allargato lo sceglie chi crea l'incarico: per
# le altre lo decide `organigramma.salva_incarico()`.
AREE_CON_INVITO_A_SCELTA = (AreaIncarico.DELEGHE, AreaIncarico.SUPPORTO)


class IncaricoZonaForm(forms.ModelForm):
    invitato_allargato = forms.TypedChoiceField(
        label="Invitato al Comitato di Zona Allargato",
        choices=[("", "Scegli…"), ("True", "Sì, senza diritto di voto"), ("False", "No")],
        coerce=lambda valore: valore == "True",
        empty_value=None,
        required=False,
        help_text="Da scegliere per Deleghe e Supporto tecnico. Gli incaricati di Branche e "
        "Settori sono sempre invitati, chi è in Comitato ne fa già parte.",
    )

    class Meta:
        model = IncaricoZona
        fields = [
            "nome",
            "area",
            "livello_foca_minimo",
            "diarchia",
            "piu_persone",
            "ruolo_tipo",
            "ruolo_branca",
            "ruolo_settore",
            "pattuglia",
            "nome_pattuglia",
            "partecipa_comitato",
            "invitato_allargato",
            "partecipa_consiglio",
            "delega_tematica",
            "gestisce_foca",
            "gruppi_tutoraggio",
            "ordine",
        ]
        widgets = {"gruppi_tutoraggio": forms.SelectMultiple(attrs={"size": 6})}
        help_texts = {
            "ordine": "Posizione nella sua area: prima i numeri più bassi.",
            "gruppi_tutoraggio": "Per sceglierne più di uno tieni premuto Ctrl (Cmd su Mac).",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["gruppi_tutoraggio"].queryset = Gruppo.objects.filter(is_comitato_zona=False)
        if self.instance.fisso:
            for nome in (*CAMPI_BLOCCATI_FISSI, "invitato_allargato", "gestisce_foca"):
                del self.fields[nome]
            return
        if self.instance.area != AreaIncarico.COMITATO:
            area = self.fields["area"]
            area.choices = [c for c in area.choices if c[0] != AreaIncarico.COMITATO]
        # Nel Comitato lo imposta il service layer: può mancare o essere diverso.
        self.fields["livello_foca_minimo"].required = False

    def clean(self):
        dati = super().clean()
        if "livello_foca_minimo" in self.fields and dati.get("livello_foca_minimo") is None:
            dati["livello_foca_minimo"] = IncaricoZona._meta.get_field(
                "livello_foca_minimo"
            ).get_default()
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


class ComponenteForm(forms.Form):
    codice_socio = forms.CharField(
        widget=forms.HiddenInput, error_messages={"required": "Scegli una persona dall'elenco."}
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
    data_inizio = forms.DateField(
        label="Dal", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
    )
    data_fine = forms.DateField(
        label="Al", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
    )
    motivo = forms.CharField(label="Motivo", max_length=300, required=False)


class CessaForm(forms.Form):
    ultimo_giorno = forms.DateField(
        required=False, error_messages={"invalid": "L'ultimo giorno non è una data valida."}
    )


def righe(testo: str) -> list[str]:
    """Un elemento per riga, senza numerazione né righe vuote."""
    pulite = (riga.strip().lstrip("-•").strip() for riga in testo.splitlines())
    return [r for r in pulite if r]


def _data(**kwargs) -> forms.DateField:
    return forms.DateField(
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"), **kwargs
    )


def _ora(**kwargs) -> forms.TimeField:
    return forms.TimeField(widget=forms.TimeInput(attrs={"type": "time"}, format="%H:%M"), **kwargs)


def _istante(giorno: datetime.date, ora: datetime.time) -> datetime.datetime:
    return timezone.make_aware(datetime.datetime.combine(giorno, ora))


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
        label="Link per partecipare online", required=False, assume_scheme="https"
    )
    punti_predefiniti = forms.MultipleChoiceField(
        label="Punti previsti dallo Statuto",
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )
    ordine_del_giorno = forms.CharField(
        label="Ordine del giorno",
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

    def clean(self):
        dati = super().clean()
        if dati.get("ora_inizio") and dati.get("ora_inizio") == dati.get("ora_fine"):
            self.add_error("ora_fine", "La fine deve venire dopo l'inizio.")
        dati["punti"] = [
            *dati.get("punti_predefiniti", []),
            *righe(dati.get("ordine_del_giorno", "")),
        ]
        if not dati["punti"]:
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
    descrizione = forms.CharField(widget=forms.Textarea(attrs={"rows": 4}), required=False)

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
