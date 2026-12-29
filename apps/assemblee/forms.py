from __future__ import annotations

from collections.abc import Sequence
from typing import cast

from django import forms

from apps.anagrafica.models import BrancaUnita, FunzioneIncarico
from apps.core.richiesta import verifica_testo
from apps.core.validatori import (
    ANNO_MASSIMO,
    ANNO_MINIMO,
    EMAIL_MASSIMA,
    FormatoSeCambiatoMixin,
    valida_cap,
    valida_codice_fiscale,
    valida_provincia,
)
from apps.organizzazione.models import Gruppo, anno_scout_corrente

from .models import (
    Assemblea,
    AventeDiritto,
    CanaleVoto,
    PosizioneVoto,
    Provenienza,
    PuntoOdG,
    Seduta,
    Sesso,
    TipoVotazione,
    VariazioneRappresentante,
    VerbaleSeduta,
)
from .verbale import note_finali_html, sanifica_note_finali
from .votazioni import voci as voci_risultati

# Limiti larghi: servono solo a rifiutare un numero scritto per sbaglio, che la
# colonna non conterrebbe. Le regole vere restano nel service layer.
POSTI_MASSIMI = 100
VOTI_MASSIMI = 100_000


class AssembleaCreaForm(forms.ModelForm):
    """Creazione dell'assemblea insieme alla sua prima convocazione: le
    successive si aggiungono solo se la precedente non ha il quorum (D-70)."""

    anno_scout = forms.IntegerField(
        label="Anno associativo",
        min_value=ANNO_MINIMO,
        max_value=ANNO_MASSIMO,
        help_text=Assemblea._meta.get_field("anno_scout").help_text,
    )
    data_convocazione = forms.DateField(
        label="Data della prima convocazione", widget=forms.DateInput(attrs={"type": "date"})
    )
    ora_convocazione = forms.TimeField(
        label="Ora", required=False, widget=forms.TimeInput(attrs={"type": "time"})
    )
    luogo = forms.CharField(label="Luogo", max_length=255, required=False)

    class Meta:
        model = Assemblea
        fields = [
            "titolo",
            "tipo",
            "anno_scout",
            "sessione",
            "sistema_voto",
            "modalita_voto",
            "di_prova",
            "email_solo_mailpit",
        ]
        help_texts = {
            "sistema_voto": (
                "Per le votazioni a scrutinio segreto. Si può cambiare fino all'apertura della "
                "prima votazione."
            ),
            "modalita_voto": "Solo per il voto in app; si può cambiare anche il giorno stesso.",
            "email_solo_mailpit": (
                "Solo per le assemblee di prova: codici di voto e inviti non arrivano ai "
                "destinatari, restano su Mailpit e si leggono dalla pagina dell'assemblea. Si può "
                "cambiare dopo."
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["anno_scout"].initial = anno_scout_corrente()
        self.fields["email_solo_mailpit"].initial = True
        # Se non indicati valgono i default del modello (app del Nazionale).
        for nome in ("sistema_voto", "modalita_voto"):
            self.fields[nome].required = False

    def clean(self):
        dati = super().clean()
        for nome in ("sistema_voto", "modalita_voto"):
            if not dati.get(nome):
                dati[nome] = Assemblea._meta.get_field(nome).get_default()
        # Mailpit vale solo per le assemblee di prova.
        if not dati.get("di_prova"):
            dati["email_solo_mailpit"] = False
        return dati

    def save(self, commit: bool = True) -> Assemblea:
        assemblea = super().save(commit=commit)
        if commit:
            Seduta.objects.create(
                assemblea=assemblea,
                convocazione=Seduta.Convocazione.PRIMA,
                data=self.cleaned_data["data_convocazione"],
                ora=self.cleaned_data["ora_convocazione"],
                luogo=self.cleaned_data["luogo"],
            )
        return assemblea


class AssembleaNuovaForm(AssembleaCreaForm):
    """Creazione da zero: si sceglie anche con quale elenco parte (D19)."""

    TUTTI = "TUTTI"
    VUOTA = "VUOTA"

    elenco_iniziale = forms.ChoiceField(
        label="Elenco degli aventi diritto",
        choices=[
            (TUTTI, "Tutti i censiti della Zona"),
            (VUOTA, "Vuoto: scelgo io i capi da importare"),
        ],
        initial=TUTTI,
        required=False,
        widget=forms.RadioSelect,
        help_text=(
            "Un elenco vuoto serve per assemblee ristrette o di prova; tutti i censiti si "
            "possono importare anche dopo."
        ),
    )

    def clean_elenco_iniziale(self) -> str:
        return self.cleaned_data.get("elenco_iniziale") or self.TUTTI


class TitoloAssembleaForm(forms.ModelForm):
    class Meta:
        model = Assemblea
        fields = ["titolo"]


class AggiungiGruppoForm(forms.Form):
    gruppo = forms.ModelChoiceField(label="Gruppo", queryset=Gruppo.objects.none())

    def __init__(self, *args, gruppi, **kwargs):
        super().__init__(*args, **kwargs)
        cast(forms.ModelChoiceField, self.fields["gruppo"]).queryset = Gruppo.objects.filter(
            pk__in=[g.pk for g in gruppi]
        ).order_by("nome")


class ComitatoAggiungiForm(forms.Form):
    """Nuovo componente del comitato elettorale: un avente diritto scelto con
    l'autocompletamento (il campo nascosto porta l'id)."""

    avente = forms.ModelChoiceField(queryset=AventeDiritto.objects.none(), widget=forms.HiddenInput)
    accesso = forms.BooleanField(
        label="Crea l'account e invia l'invito",
        required=False,
        initial=True,
        help_text=(
            "Serve per registrare presenze, deleghe e risultati. Senza, il capo compare solo "
            "nel verbale."
        ),
    )

    def __init__(self, *args, assemblea: Assemblea, **kwargs):
        super().__init__(*args, **kwargs)
        cast(
            forms.ModelChoiceField, self.fields["avente"]
        ).queryset = assemblea.aventi_diritto.nell_elenco().exclude(
            comitato_elettorale__isnull=False
        )


class AventeInserisciForm(forms.Form):
    """Nuovo capo nell'elenco (D-70): nome, cognome, gruppo e provenienza
    obbligatori; codice socio facoltativo."""

    cognome = forms.CharField(max_length=100)
    nome = forms.CharField(max_length=100)
    gruppo = forms.ModelChoiceField(queryset=Gruppo.objects.none())
    provenienza = forms.ChoiceField(choices=Provenienza.choices, initial=Provenienza.NON_NOTA)
    codice_socio = forms.CharField(
        max_length=20,
        required=False,
        help_text="Facoltativo. Se è fra i censiti già in Segreteria Hirpinia, il capo vota in app.",
    )
    email = forms.EmailField(
        required=False,
        max_length=EMAIL_MASSIMA,
        help_text="Facoltativa. Serve per il tracciato e per ricevere il codice di voto.",
    )
    sesso = forms.ChoiceField(
        choices=[("", "Non noto"), *Sesso.choices],
        required=False,
        help_text="Facoltativo. Se vuoto e il codice socio è in anagrafica, si prende da lì.",
    )

    def __init__(self, *args, assemblea: Assemblea, **kwargs):
        super().__init__(*args, **kwargs)
        cast(forms.ModelChoiceField, self.fields["gruppo"]).queryset = Gruppo.objects.attivi(
            assemblea.anno_scout
        ).order_by("nome")
        if assemblea.voto_catello:
            self.fields["codice_socio"].help_text = "Facoltativo: con il voto in app non serve."


class EmailAventeForm(forms.Form):
    email = forms.EmailField(
        required=False,
        max_length=EMAIL_MASSIMA,
        help_text="Vale solo per questa assemblea: l'anagrafica non cambia.",
    )
    sesso = forms.ChoiceField(
        choices=[("", "Non noto"), *Sesso.choices],
        required=False,
        help_text="Vale solo per questa assemblea: l'anagrafica non cambia.",
    )


class ImportEmailForm(forms.Form):
    file = forms.FileField(
        label="File Excel del gruppo",
        widget=forms.ClearableFileInput(attrs={"accept": ".xlsx"}),
        help_text="Il file scaricato da qui, con la colonna Email verificata dal capogruppo.",
    )

    def clean_file(self):
        file = self.cleaned_data["file"]
        if file.size > 2 * 1024 * 1024:
            raise forms.ValidationError("Il file supera i 2 MB.")
        return file


class IncaricoDichiaratoForm(forms.Form):
    funzione = forms.ChoiceField(
        choices=[("", "—"), *FunzioneIncarico.choices], required=False, label="Funzione"
    )
    branca = forms.ChoiceField(
        choices=[("", "—"), *BrancaUnita.choices], required=False, label="Branca"
    )
    nome_unita = forms.CharField(max_length=100, required=False, label="Unità")


IncaricoDichiaratoFormSet = forms.formset_factory(IncaricoDichiaratoForm, extra=3)


class TrasferisciForm(forms.Form):
    gruppo = forms.ModelChoiceField(queryset=Gruppo.objects.none(), label="Nuovo gruppo")

    def __init__(self, *args, assemblea: Assemblea, attuale: Gruppo, **kwargs):
        super().__init__(*args, **kwargs)
        cast(forms.ModelChoiceField, self.fields["gruppo"]).queryset = (
            Gruppo.objects.attivi(assemblea.anno_scout).exclude(pk=attuale.pk).order_by("nome")
        )


class ConvocazioneForm(forms.Form):
    """Seconda o terza convocazione: data, ora e luogo decisi dal Consiglio di Zona."""

    data_convocazione = forms.DateField(
        label="Data", widget=forms.DateInput(attrs={"type": "date"})
    )
    ora_convocazione = forms.TimeField(
        label="Ora", required=False, widget=forms.TimeInput(attrs={"type": "time"})
    )
    luogo = forms.CharField(label="Luogo", max_length=255, required=False)


class _AventeChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.cognome} {obj.nome} — {obj.gruppo.nome}"


class _AventiMultipliField(forms.ModelMultipleChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.cognome} {obj.nome} — {obj.gruppo.nome}"


class DelegaForm(forms.Form):
    delegante = _AventeChoiceField(queryset=AventeDiritto.objects.none(), label="AE che delega")
    delegato = _AventeChoiceField(queryset=AventeDiritto.objects.none(), label="Delegato")

    def __init__(self, *args, deleganti: list[AventeDiritto], aventi, **kwargs):
        super().__init__(*args, **kwargs)
        cast(forms.ModelChoiceField, self.fields["delegante"]).queryset = (
            AventeDiritto.objects.filter(pk__in=[a.pk for a in deleganti])
            .select_related("gruppo")
            .order_by("cognome", "nome")
        )
        cast(forms.ModelChoiceField, self.fields["delegato"]).queryset = aventi


class QualificheForm(forms.Form):
    ae_zona = forms.BooleanField(label="AE di Zona", required=False)
    rdz = forms.BooleanField(label="Responsabile di Zona", required=False)
    comitato = forms.BooleanField(
        label="Membro del Comitato di Zona",
        required=False,
        help_text="Un Responsabile di Zona è sempre anche membro del Comitato.",
    )


class PosizioneForm(forms.Form):
    incarico = forms.CharField(
        label="Incarico da eleggere",
        max_length=200,
        help_text="Es. membro del Comitato di Zona, Responsabile di Zona.",
    )
    posti_maschili = forms.IntegerField(
        label="Posti maschili", min_value=0, max_value=POSTI_MASSIMI, initial=0
    )
    posti_femminili = forms.IntegerField(
        label="Posti femminili", min_value=0, max_value=POSTI_MASSIMI, initial=0
    )
    posti_indifferenti = forms.IntegerField(
        label="Posti indifferenti",
        min_value=0,
        max_value=POSTI_MASSIMI,
        initial=0,
        help_text="Posti che può occupare un candidato di qualunque sesso.",
    )
    punto = forms.ModelChoiceField(
        label="Punto all'ordine del giorno", queryset=PuntoOdG.objects.none(), required=False
    )

    def __init__(self, *args, assemblea: Assemblea, **kwargs):
        super().__init__(*args, **kwargs)
        cast(forms.ModelChoiceField, self.fields["punto"]).queryset = assemblea.punti_odg.all()


class CandidaturaForm(forms.Form):
    """Un avente diritto (campo nascosto, dall'autocompletamento) oppure un
    nome scritto a mano con il suo sesso."""

    avente = forms.ModelChoiceField(
        queryset=AventeDiritto.objects.none(), required=False, widget=forms.HiddenInput
    )
    nome = forms.CharField(
        label="Oppure nome e cognome",
        max_length=200,
        required=False,
        help_text="Solo per chi non è nell'elenco degli aventi diritto.",
    )
    sesso = forms.ChoiceField(
        label="Sesso",
        choices=[("", "Non noto"), *Sesso.choices],
        required=False,
        help_text="Solo per un nome scritto a mano: per un capo dell'elenco vale quello dell'elenco.",
    )
    arrivata_il = forms.DateField(
        label="Arrivata il",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )

    def __init__(self, *args, assemblea: Assemblea, **kwargs):
        super().__init__(*args, **kwargs)
        cast(forms.ModelChoiceField, self.fields["avente"]).queryset = (
            assemblea.aventi_diritto.nell_elenco()
        )


class VotazioneForm(forms.Form):
    posizione = forms.ModelChoiceField(
        label="Elezione preparata",
        queryset=PosizioneVoto.objects.none(),
        required=False,
        empty_label="Nessuna: votazione da indicare qui sotto",
        help_text=(
            "Se scegli una posizione preparata, incarico, posti e candidati vengono da lì e i "
            "campi seguenti, tranne oggetto e punto, si ignorano."
        ),
    )
    tipo = forms.ChoiceField(
        label="Tipo",
        choices=[(v, e) for v, e in TipoVotazione.choices if v != TipoVotazione.BALLOTTAGGIO],
        required=False,
    )
    oggetto = forms.CharField(
        label="Oggetto",
        max_length=500,
        required=False,
        help_text="Per un'elezione preparata, se vuoto: «Elezione: incarico».",
    )
    punto = forms.ModelChoiceField(
        label="Punto all'ordine del giorno", queryset=PuntoOdG.objects.none(), required=False
    )
    incarico = forms.CharField(
        label="Incarico da eleggere",
        max_length=200,
        required=False,
        help_text="Solo per le elezioni (es. membro del Comitato di Zona).",
    )
    posti = forms.IntegerField(
        label="Posti da eleggere",
        min_value=1,
        max_value=POSTI_MASSIMI,
        initial=1,
        required=False,
        help_text="Solo per le elezioni non preparate.",
    )
    candidati = _AventiMultipliField(
        label="Candidati dall'elenco",
        queryset=AventeDiritto.objects.none(),
        required=False,
        widget=forms.SelectMultiple(attrs={"size": 8}),
    )
    altri_candidati = forms.CharField(
        label="Altri candidati",
        required=False,
        max_length=5000,
        widget=forms.Textarea(attrs={"rows": 3}),
        help_text="Uno per riga, se non sono nell'elenco degli aventi diritto.",
    )

    def __init__(self, *args, assemblea: Assemblea, **kwargs):
        super().__init__(*args, **kwargs)
        cast(forms.ModelChoiceField, self.fields["posizione"]).queryset = (
            assemblea.posizioni.order_by("creata_il")
        )
        cast(forms.ModelChoiceField, self.fields["punto"]).queryset = assemblea.punti_odg.all()
        cast(forms.ModelChoiceField, self.fields["candidati"]).queryset = (
            assemblea.aventi_diritto.nell_elenco()
            .select_related("gruppo")
            .order_by("cognome", "nome")
        )

    def clean_altri_candidati(self) -> str:
        testo = self.cleaned_data["altri_candidati"]
        for numero, nome in enumerate(testo.splitlines(), start=1):
            verifica_testo(nome.strip(), 200, campo=f"Riga {numero}")
        return testo

    def clean(self):
        dati = super().clean()
        if not dati.get("posizione"):
            if not dati.get("tipo"):
                self.add_error("tipo", "Indica il tipo di votazione.")
            if not (dati.get("oggetto") or "").strip():
                self.add_error("oggetto", "Indica l'oggetto della votazione.")
        return dati


# Nella revoca le schede bianche contano come astenuti: l'etichetta lo dice.
ETICHETTE_VOCI = {
    (TipoVotazione.REVOCA, "astenuti"): "Astenuti e schede bianche",
    (TipoVotazione.REVOCA, "nulle"): "Schede nulle",
}


def form_risultati(votazione, canali_voto: list[str], data=None) -> forms.Form:
    """Form dei risultati costruito sulla votazione: voti per candidato nelle
    elezioni, poi per canale le voci di `votazioni.voci()`."""
    campi: dict[str, forms.Field] = {}
    elezione = votazione.tipo in (TipoVotazione.ELEZIONE, TipoVotazione.BALLOTTAGGIO)
    etichette = dict(CanaleVoto.choices)
    # Prima i voti dei candidati, poi schede bianche e nulle: l'ordine dello spoglio.
    if elezione:
        for candidato in votazione.candidati.all():
            for canale in canali_voto:
                chiave = "voti_app" if canale == CanaleVoto.APP else "voti_carta"
                campi[f"candidato_{candidato.pk}_{chiave}"] = forms.IntegerField(
                    label=f"{candidato.nome} ({etichette[canale].lower()})",
                    min_value=0,
                    max_value=VOTI_MASSIMI,
                    initial=0,
                )
    for canale in canali_voto:
        for voce in voci_risultati(votazione, canale):
            nome = ETICHETTE_VOCI.get((votazione.tipo, voce), voce.capitalize())
            campi[f"{canale}_{voce}"] = forms.IntegerField(
                label=f"{nome} ({etichette[canale].lower()})",
                min_value=0,
                max_value=VOTI_MASSIMI,
                initial=0,
            )
    classe = type("RisultatiForm", (forms.Form,), campi)
    return classe(data)


class PuntoOdGForm(forms.Form):
    titolo = forms.CharField(label="Titolo", max_length=500)
    testo = forms.CharField(
        label="Discussione (per il verbale)",
        required=False,
        widget=forms.Textarea(attrs={"rows": 10}),
        help_text="Breve cenno dei fatti e delle questioni proposte (art. 8 del regolamento).",
    )


class SottopuntoOdGForm(forms.Form):
    titolo = forms.CharField(label="Titolo", max_length=500)


class DiscussioneForm(forms.Form):
    """Solo la discussione: per chi compila il verbale senza poter cambiare i
    punti."""

    testo = PuntoOdGForm.base_fields["testo"]


class RigaProgrammaForm(forms.Form):
    """Una riga del programma dei lavori; i controlli sono in programma.py."""

    inizio = forms.TimeField(label="Inizio", widget=forms.TimeInput(attrs={"type": "time"}))
    fine = forms.TimeField(
        label="Fine", required=False, widget=forms.TimeInput(attrs={"type": "time"})
    )
    attivita = forms.CharField(
        label="Attività",
        max_length=300,
        required=False,
        help_text="Se vuota, valgono i titoli dei punti dell'ordine del giorno.",
    )
    punti = forms.ModelMultipleChoiceField(
        label="Punti dell'ordine del giorno",
        queryset=PuntoOdG.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple,
        help_text="Anche più di uno; nessuno per pause e accoglienza.",
    )

    def __init__(self, *args, assemblea: Assemblea, **kwargs):
        super().__init__(*args, **kwargs)
        punti = cast(forms.ModelMultipleChoiceField, self.fields["punti"])
        punti.queryset = assemblea.punti_odg.order_by("ordine")


class VerbaleForm(forms.ModelForm):
    class Meta:
        model = VerbaleSeduta
        fields = [
            "ora_apertura",
            "ora_chiusura",
            "luogo",
            "presidente",
            "presidente_2",
            "segretario",
            "scrutatore_1",
            "scrutatore_2",
            "comitato_mozioni",
            "rdz_femminile",
            "rdz_maschile",
            "note_finali",
        ]
        labels = {
            "ora_apertura": "Ora di apertura",
            "ora_chiusura": "Ora di chiusura",
            "scrutatore_1": "Primo scrutatore",
            "scrutatore_2": "Secondo scrutatore",
            "comitato_mozioni": "Comitato mozioni",
        }
        help_texts = {
            "presidente_2": "Solo se la presidenza è affidata a due persone, di sesso diverso.",
            "comitato_mozioni": "I tre membri, separati da virgola.",
        }
        widgets = {
            "ora_apertura": forms.TimeInput(attrs={"type": "time"}),
            "ora_chiusura": forms.TimeInput(attrs={"type": "time"}),
            # Suggerimenti dall'elenco (datalist nel template), testo libero ammesso.
            "presidente": forms.TextInput(attrs={"list": "nomi-aventi"}),
            "presidente_2": forms.TextInput(attrs={"list": "nomi-aventi"}),
            "segretario": forms.TextInput(attrs={"list": "nomi-aventi"}),
            "rdz_femminile": forms.TextInput(attrs={"list": "nomi-aventi"}),
            "rdz_maschile": forms.TextInput(attrs={"list": "nomi-aventi"}),
            # Editor TinyMCE nel template (solo formattazione, niente immagini).
            "note_finali": forms.Textarea(attrs={"rows": 8}),
        }

    def __init__(self, *args, nomi_comitato: Sequence[str] = (), **kwargs):
        super().__init__(*args, **kwargs)
        # Gli scrutatori si scelgono fra i componenti del comitato elettorale
        # (D11); un nome già scritto prima resta selezionabile.
        for campo in ("scrutatore_1", "scrutatore_2"):
            nomi = list(nomi_comitato)
            attuale = self.initial.get(campo) or ""
            if attuale and attuale not in nomi:
                nomi.append(attuale)
            self.fields[campo] = forms.ChoiceField(
                label=self.fields[campo].label,
                required=False,
                choices=[("", "—"), *[(n, n) for n in nomi]],
                help_text="Fra i componenti del comitato elettorale.",
            )
        # Le note scritte prima dell'editor sono testo semplice: nell'editor
        # arrivano già divise in paragrafi.
        if self.instance.pk:
            self.initial["note_finali"] = note_finali_html(self.instance.note_finali)

    def clean_note_finali(self) -> str:
        return sanifica_note_finali(self.cleaned_data["note_finali"]).strip()


class VariazioneRappresentanteForm(FormatoSeCambiatoMixin, forms.ModelForm):
    formati = {
        "codice_fiscale": valida_codice_fiscale,
        "provincia_nascita": valida_provincia,
        "cap": valida_cap,
        "provincia_residenza": valida_provincia,
        "sede_cap": valida_cap,
        "sede_provincia": valida_provincia,
    }

    class Meta:
        model = VariazioneRappresentante
        fields = [
            "ora_apertura",
            "ora_chiusura",
            "cognome",
            "nome",
            "codice_fiscale",
            "comune_nascita",
            "provincia_nascita",
            "data_nascita",
            "indirizzo",
            "civico",
            "cap",
            "comune_residenza",
            "provincia_residenza",
            "varia_sede",
            "sede_indirizzo",
            "sede_civico",
            "sede_cap",
            "sede_comune",
            "sede_provincia",
            "varie",
        ]
        labels = {
            "ora_apertura": "Ora di apertura di questa parte",
            "ora_chiusura": "Ora di chiusura di questa parte",
            "codice_fiscale": "Codice fiscale",
            "comune_nascita": "Comune di nascita",
            "provincia_nascita": "Provincia di nascita",
            "data_nascita": "Data di nascita",
            "comune_residenza": "Comune di residenza",
            "provincia_residenza": "Provincia di residenza",
            "sede_indirizzo": "Indirizzo della nuova sede",
            "sede_civico": "Civico",
            "sede_cap": "CAP",
            "sede_comune": "Comune",
            "sede_provincia": "Provincia",
        }
        widgets = {
            "ora_apertura": forms.TimeInput(attrs={"type": "time"}),
            "ora_chiusura": forms.TimeInput(attrs={"type": "time"}),
            "data_nascita": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "varie": forms.Textarea(attrs={"rows": 3}),
        }
