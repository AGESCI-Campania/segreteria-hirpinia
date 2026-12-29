from django import forms
from django.db.models import Case, When

from apps.core.validatori import ANNO_MASSIMO, ANNO_MINIMO
from apps.core.widgets import DataInput

from .models import Campagna, TipologiaCampo


class CampagnaForm(forms.ModelForm):
    """La scrittura non passa da `form.save()`: la view estrae
    `cleaned_data` e chiama `apps.contributi.campagne.apri_campagna()`, unico
    punto autorizzato a creare una Campagna."""

    anno = forms.IntegerField(min_value=ANNO_MINIMO, max_value=ANNO_MASSIMO)
    budget = forms.DecimalField(max_digits=10, decimal_places=2, min_value=0)
    tetto_per_partecipazione = forms.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=0,
        initial=Campagna._meta.get_field("tetto_per_partecipazione").default,
    )

    class Meta:
        model = Campagna
        fields = [
            "anno",
            "budget",
            "tetto_per_partecipazione",
            "data_inizio_inserimento",
            "data_fine_inserimento",
        ]
        widgets = {
            "data_inizio_inserimento": DataInput(),
            "data_fine_inserimento": DataInput(),
        }


class ModificaCampagnaForm(CampagnaForm):
    """Gli stessi campi della creazione; la regola è in `campagne.modifica_campagna()`,
    qui si blocca solo il campo che rifiuterebbe comunque."""

    def __init__(self, *args, anno_modificabile: bool, **kwargs):
        super().__init__(*args, **kwargs)
        if not anno_modificabile:
            self.fields["anno"].disabled = True
            self.fields["anno"].help_text = (
                "Ci sono già partecipazioni: l'anno non si può più cambiare."
            )


class PartecipazioneManualeForm(forms.Form):
    codice_socio = forms.CharField(max_length=20, widget=forms.HiddenInput)
    tipologia = forms.ModelChoiceField(
        # "Altro" sempre in fondo alla tendina (M18 #2): l'ordinamento per
        # codice del modello lo piazzerebbe prima di CCG.
        queryset=TipologiaCampo.objects.filter(attiva=True).order_by(
            Case(When(codice="ALTRO", then=1), default=0), "codice"
        )
    )
    descrizione_altro = forms.CharField(
        label='Specificare "Altro"',
        max_length=200,
        required=False,
        help_text='Obbligatorio solo se la tipologia scelta è "Altro".',
    )
    data_inizio = forms.DateField(widget=DataInput())
    data_fine = forms.DateField(widget=DataInput())
    luogo = forms.CharField(max_length=200, required=False)
    quota_versata = forms.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=0,
        help_text=(
            "Precompilata dalla quota di default della tipologia, quando esiste; "
            "resta modificabile."
        ),
    )
    note = forms.CharField(widget=forms.Textarea, required=False, max_length=1000)


class ImportazionePartecipazioniForm(forms.Form):
    file = forms.FileField(
        label="File xlsx o CSV delle partecipazioni",
        widget=forms.ClearableFileInput(attrs={"accept": ".xlsx,.csv"}),
    )

    def clean_file(self):
        file = self.cleaned_data["file"]
        if not file.name.lower().endswith((".xlsx", ".csv")):
            raise forms.ValidationError("Estensione non ammessa: carica un file .xlsx o .csv.")
        return file


class RespingiPartecipazioneForm(forms.Form):
    motivazione = forms.CharField(label="Causale", widget=forms.Textarea, max_length=1000)


class RichiediDocumentiForm(forms.Form):
    motivo = forms.CharField(
        label="Quali documenti servono, e perché",
        widget=forms.Textarea(attrs={"rows": 4}),
        max_length=1000,
    )


class AllegatoPartecipazioneForm(forms.Form):
    file = forms.FileField(label="Documento")
    tipo = forms.CharField(label="Tipo", max_length=100, required=False)


class BonificiGeneraForm(forms.Form):
    FORMATO_CHOICES = [("csv", "CSV"), ("xlsx", "XLSX")]

    causale = forms.CharField(label="Causale", max_length=200)
    formato = forms.ChoiceField(label="Formato", choices=FORMATO_CHOICES, initial="csv")


class LiquidaCampagnaForm(forms.Form):
    data_liquidazione = forms.DateField(label="Data del bonifico", widget=DataInput())
    riferimento_bonifico = forms.CharField(label="Riferimento", max_length=100)
