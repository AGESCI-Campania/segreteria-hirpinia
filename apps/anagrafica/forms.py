from agesci_theme.forms import SelectMultiploADiscesa
from django import forms

from apps.core.validatori import ANNO_MASSIMO, ANNO_MINIMO

from .foca import LIVELLI_FOCA, SCELTE_LIVELLO_FOCA
from .models import (
    A_DISPOSIZIONE,
    BrancaUnita,
    FunzioneIncarico,
    ProfiloColonneEsportazione,
    RaggruppamentoEsportazione,
)
from .tirocinio import Formato, Scelta


class ImportazioneCSVForm(forms.Form):
    # `accept` aiuta solo a scegliere: il controllo è alla lettura del file.
    file = forms.FileField(
        label='CSV "Ricerca Soci" di BuonaStrada',
        widget=forms.ClearableFileInput(attrs={"accept": ".csv"}),
    )


class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleFileField(forms.FileField):
    """Nessun campo nativo Django per l'upload multiplo (verificato: Django
    6.1 non lo offre): pattern documentato ufficialmente su
    `ClearableFileInput.allow_multiple_selected`."""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("widget", MultipleFileInput())
        super().__init__(*args, **kwargs)

    def clean(self, data, initial=None):
        singolo = super().clean
        data = data if isinstance(data, (list, tuple)) else [data]
        return [singolo(d, initial) for d in data]


class ImportazioneAutorizzazioniForm(forms.Form):
    file = MultipleFileField(
        label="PDF di autorizzazione (uno o più) oppure un file ZIP",
        widget=MultipleFileInput(attrs={"accept": ".pdf,.zip"}),
    )

    def clean_file(self):
        file_list = self.cleaned_data["file"]
        for f in file_list:
            if not f.name.lower().endswith((".pdf", ".zip")):
                raise forms.ValidationError(f"Estensione non ammessa: {f.name}")
        return file_list


class RicercaCapoForm(forms.Form):
    codice_socio = forms.CharField(label="Codice socio", max_length=20)


class IncaricoManualeForm(forms.Form):
    codice_socio = forms.CharField(max_length=20, widget=forms.HiddenInput)
    anno_scout = forms.IntegerField(
        min_value=ANNO_MINIMO, max_value=ANNO_MASSIMO, widget=forms.HiddenInput
    )
    gruppo_servizio = forms.CharField(max_length=8)
    codice_unita = forms.CharField(max_length=10)
    nome_unita = forms.CharField(max_length=100, required=False)
    branca = forms.ChoiceField(
        choices=BrancaUnita.choices,
        required=False,
        help_text="Obbligatoria per Capo unità/Aiuto capo unità (validato anche "
        "server-side in assegna_incarico_manuale, mai solo lato client).",
    )
    genere_unita = forms.CharField(max_length=10, required=False)
    funzione = forms.ChoiceField(choices=FunzioneIncarico.choices)
    livello_foca = forms.IntegerField(
        required=False, min_value=min(LIVELLI_FOCA), max_value=max(LIVELLI_FOCA)
    )

    def __init__(self, *args, gruppi_queryset=None, **kwargs):
        super().__init__(*args, **kwargs)
        if gruppi_queryset is not None:
            self.fields["gruppo_servizio"] = forms.ModelChoiceField(
                queryset=gruppi_queryset, to_field_name="codice"
            )


class IncaricoEsternoForm(forms.Form):
    gruppo = forms.CharField(
        max_length=100, help_text="Il gruppo in cui presta servizio, per esempio «Napoli 3»."
    )
    zona_regione = forms.CharField(
        label="Zona o regione",
        max_length=100,
        help_text="La zona, se il gruppo è in Campania, altrimenti la regione.",
    )
    funzione = forms.ChoiceField(choices=[("", "Scegli…"), *FunzioneIncarico.choices])
    branca = forms.ChoiceField(
        choices=[
            ("", "Nessuna"),
            *(c for c in BrancaUnita.choices if c[0] != BrancaUnita.SCONOSCIUTA),
        ],
        required=False,
        help_text="Obbligatoria per Capo unità e Aiuto capo unità.",
    )


class ChoiceFieldMultiploOpzionale(forms.MultipleChoiceField):
    """`MultipleChoiceField` dove il valore vuoto è sempre accettato: una
    select multipla non ha un'opzione "Tutti"/"Tutte" selezionabile fra le
    altre (non avrebbe senso combinarla con scelte reali) — nessuna
    selezione equivale a nessun filtro, non a un errore di validazione."""

    def valid_value(self, value):
        return value == "" or super().valid_value(value)


class EsportazioneAnagraficaForm(forms.Form):
    """Filtri di D-23. `gruppo`/`unita`/`funzione`/`livello_foca` sono select
    multiple (una o più scelte, nessuna scelta = nessun filtro): `gruppo` e
    `unita` diventano select coi valori realmente disponibili quando la view
    passa le scelte (`gruppi_choices`/`unita_choices`/`livello_foca_choices`);
    restano tuple di stringhe in `cleaned_data`, gestite da
    `_filtri_da_dati()` in views.py. Il perimetro (D-23, CG solo il proprio
    gruppo) resta comunque verificato nel service layer
    (`esportazione.genera_righe_esportazione`), non qui — la select è solo
    un aiuto alla compilazione, non il controllo di sicurezza."""

    FORMATO_CHOICES = [("csv", "CSV"), ("xlsx", "XLSX")]

    anno_scout = forms.IntegerField(
        label="Anno scout", min_value=ANNO_MINIMO, max_value=ANNO_MASSIMO
    )
    gruppo = ChoiceFieldMultiploOpzionale(
        label="Gruppo",
        choices=[],
        required=False,
        widget=SelectMultiploADiscesa(placeholder="Tutti"),
    )
    unita = ChoiceFieldMultiploOpzionale(
        label="Unità",
        choices=[],
        required=False,
        widget=SelectMultiploADiscesa(placeholder="Tutte"),
    )
    branca = ChoiceFieldMultiploOpzionale(
        label="Branca",
        choices=BrancaUnita.choices,
        required=False,
        widget=SelectMultiploADiscesa(placeholder="Tutte"),
    )
    funzione = ChoiceFieldMultiploOpzionale(
        label="Funzione",
        choices=list(FunzioneIncarico.choices) + [(A_DISPOSIZIONE, "A disposizione")],
        required=False,
        widget=SelectMultiploADiscesa(placeholder="Tutte"),
    )
    livello_foca = ChoiceFieldMultiploOpzionale(
        label="Livello Fo.Ca.",
        choices=[],
        required=False,
        widget=SelectMultiploADiscesa(placeholder="Tutti"),
    )
    raggruppamento = forms.ChoiceField(
        label="Raggruppamento",
        choices=RaggruppamentoEsportazione.choices,
        initial=RaggruppamentoEsportazione.NESSUNO,
    )
    profilo_colonne = forms.ChoiceField(
        label="Profilo colonne",
        choices=ProfiloColonneEsportazione.choices,
        initial=ProfiloColonneEsportazione.MINIMO,
    )
    # required=False: nella ricerca (GET, anteprima in tabella) non c'è alcun
    # bottone di esportazione premuto. Il valore arriva sempre dal bottone
    # "Esporta CSV"/"Esporta XLSX" (formmethod="post") nel template, mai da
    # un campo select — vedi EsportazioneAnagraficaView.post().
    formato = forms.ChoiceField(
        label="Formato", choices=FORMATO_CHOICES, initial="csv", required=False
    )

    def __init__(
        self,
        *args,
        gruppi_choices=None,
        unita_choices=None,
        livello_foca_choices=None,
        **kwargs,
    ):
        super().__init__(*args, **kwargs)
        if gruppi_choices is not None:
            self.fields["gruppo"].choices = gruppi_choices
        if unita_choices is not None:
            self.fields["unita"].choices = unita_choices
        if livello_foca_choices is not None:
            self.fields["livello_foca"].choices = livello_foca_choices

    def clean_gruppo(self):
        return tuple(sorted({v.strip().upper() for v in self.cleaned_data["gruppo"] if v}))

    def clean_unita(self):
        return tuple(sorted({v.strip().upper() for v in self.cleaned_data["unita"] if v}))

    def clean_funzione(self):
        return tuple(v for v in self.cleaned_data["funzione"] if v)

    def clean_livello_foca(self):
        valori = {v for v in self.cleaned_data["livello_foca"] if v not in (None, "")}
        return tuple(sorted(int(v) for v in valori))


# ── Tirocinanti (D-76) ──────────────────────────────────────────────────────


class CompletamentoTirocinioForm(forms.Form):
    data_completamento = forms.DateField()


class AnnullaDecisioneForm(forms.Form):
    decisione = forms.IntegerField()


class LivelloFocaForm(forms.Form):
    livello = forms.TypedChoiceField(choices=SCELTE_LIVELLO_FOCA, coerce=int)


class EsportaTirocinantiForm(forms.Form):
    """Senza scelta si esportano solo i confermati, senza formato il PDF."""

    scelta = forms.TypedChoiceField(
        choices=Scelta.choices, coerce=Scelta, empty_value=Scelta.CONFERMATI, required=False
    )
    formato = forms.TypedChoiceField(
        choices=Formato.choices, coerce=Formato, empty_value=Formato.PDF, required=False
    )
