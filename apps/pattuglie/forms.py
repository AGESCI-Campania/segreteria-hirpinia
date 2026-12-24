from __future__ import annotations

from django import forms

from apps.anagrafica.foca import BREVETTO
from apps.anagrafica.models import Capo
from apps.organizzazione.models import Gruppo, anno_scout_corrente

from .models import AreaIncarico, IncaricoZona


class IncaricoZonaForm(forms.ModelForm):
    class Meta:
        model = IncaricoZona
        fields = [
            "nome",
            "area",
            "livello_foca_minimo",
            "diarchia",
            "ruolo_tipo",
            "ruolo_branca",
            "ruolo_settore",
            "pattuglia",
            "nome_pattuglia",
            "partecipa_comitato",
            "partecipa_consiglio",
            "delega_tematica",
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
        # Nel Comitato lo imposta il service layer: può mancare o essere diverso.
        self.fields["livello_foca_minimo"].required = False

    def clean(self):
        dati = super().clean()
        if dati.get("livello_foca_minimo") is None:
            dati["livello_foca_minimo"] = IncaricoZona._meta.get_field(
                "livello_foca_minimo"
            ).get_default()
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
