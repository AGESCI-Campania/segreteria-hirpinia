"""Form di F6c (creazione nota, evento, riga documentale), F6d (transizioni
che richiedono un input: respingimento, rilievo, liquidazione), F6f
(fusione eventi) e F7 (impostazioni del report periodico ai gestori,
D-64). Le regole di dominio vere e proprie (perimetro D-36, D-45, D-50,
permessi delle transizioni, permessi di fusione D-49) restano nel service
layer (`creazione.py`/`transizioni.py`/`eventi.py`): questi form validano
solo forma e presenza dei campi, mai una seconda copia della logica."""

from __future__ import annotations

from decimal import Decimal

from agesci_theme.forms import SelectMultiploADiscesa
from django import forms
from django.utils.formats import number_format

from apps.anagrafica.forms import ChoiceFieldMultiploOpzionale
from apps.anagrafica.models import Capo, IncaricoUnita
from apps.core.richiesta import verifica_testo
from apps.core.validatori import ANNO_MASSIMO, ANNO_MINIMO
from apps.core.widgets import DataInput

from .esportazione import RaggruppamentoEsportazione
from .models import (
    CategoriaSpesa,
    Evento,
    GiornoSettimana,
    ImpostazioniNoteSpese,
    Localita,
    ModalitaPagamento,
    RigaSpesa,
    TipoCalcolo,
)


class NotaCreaForm(forms.Form):
    beneficiario_codice_socio = forms.CharField(
        required=False,
        max_length=20,
        label="Codice socio del beneficiario",
        help_text="Lascia vuoto per creare la nota per te stesso. Compilabile solo da chi gestisce le note.",
    )
    evento = forms.ModelChoiceField(
        queryset=Evento.objects.all().order_by("-data_inizio"), label="Evento"
    )
    incarico = forms.ModelChoiceField(
        queryset=IncaricoUnita.objects.none(), required=False, label="Incarico"
    )
    incarico_altro = forms.CharField(
        required=False, max_length=100, label="Altro incarico (se non in elenco)"
    )
    iban = forms.CharField(required=False, max_length=34, label="IBAN")
    intestatario_iban = forms.CharField(required=False, max_length=150, label="Intestatario IBAN")

    def __init__(self, *args, incarichi_disponibili=None, **kwargs):
        super().__init__(*args, **kwargs)
        if incarichi_disponibili is not None:
            self.fields["incarico"].queryset = incarichi_disponibili

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("beneficiario_codice_socio"):
            # D-50: per conto terzi l'incarico strutturato eventualmente
            # selezionato appartiene a chi compila, non al beneficiario
            # indicato — non ha senso applicarlo, resta solo il testo libero.
            cleaned["incarico"] = None
        if not cleaned.get("incarico") and not cleaned.get("incarico_altro", "").strip():
            self.add_error("incarico_altro", "Indica un incarico dall'elenco o un testo libero.")
        return cleaned


class EventoForm(forms.ModelForm):
    class Meta:
        model = Evento
        fields = ["nome", "data_inizio", "data_fine"]
        widgets = {
            "data_inizio": DataInput(),
            "data_fine": DataInput(),
        }


class RigaSpesaDocumentaleForm(forms.Form):
    categoria = forms.ModelChoiceField(
        queryset=CategoriaSpesa.objects.filter(tipo_calcolo=TipoCalcolo.DOCUMENTALE, attivo=True),
        label="Categoria",
    )
    data_spesa = forms.DateField(label="Data", widget=DataInput())
    descrizione = forms.CharField(
        required=False, max_length=1000, widget=forms.Textarea(attrs={"rows": 2})
    )
    tratta_testo = forms.CharField(required=False, max_length=200, label="Tratta (da/a)")
    importo = forms.DecimalField(
        max_digits=8, decimal_places=2, min_value=Decimal("0.01"), label="Importo"
    )


def _lista_valori(grezzo: str) -> list[str]:
    return [pezzo.strip() for pezzo in grezzo.split(",") if pezzo.strip()]


class RigaSpesaAutoForm(forms.Form):
    """D-52/D-53: partenza/arrivo sono `Localita` esistenti, scelte tramite
    l'autocompletamento in `LocalitaRicercaAutocompleteView` (campo
    nascosto, valorizzato via JS) — niente ricerca/creazione di una nuova
    località estera da qui: quel percorso (D-56, geocoding al primo uso)
    resta un passo successivo, non necessario per il primo giro di
    compilazione con le sole città già in anagrafica."""

    categoria = forms.ModelChoiceField(
        queryset=CategoriaSpesa.objects.filter(tipo_calcolo=TipoCalcolo.CHILOMETRICO, attivo=True),
        label="Categoria",
    )
    data_spesa = forms.DateField(label="Data", widget=DataInput())
    localita_partenza = forms.ModelChoiceField(
        queryset=Localita.objects.all(), widget=forms.HiddenInput, label="Partenza"
    )
    localita_arrivo = forms.ModelChoiceField(
        queryset=Localita.objects.all(), widget=forms.HiddenInput, label="Arrivo"
    )
    targa = forms.CharField(required=False, max_length=15, label="Targa")
    passeggeri_codici_socio = forms.CharField(
        required=False,
        max_length=200,
        label="Altri passeggeri censiti",
        help_text="Codici socio separati da virgola. Non includere te stesso: il conducente non ha una riga propria.",
    )
    passeggeri_nomi_liberi = forms.CharField(
        required=False,
        max_length=1000,
        label="Altri passeggeri non censiti",
        help_text="Nomi separati da virgola.",
    )

    def clean_localita_arrivo(self):
        partenza = self.cleaned_data.get("localita_partenza")
        arrivo = self.cleaned_data.get("localita_arrivo")
        if partenza is not None and arrivo is not None and partenza.pk == arrivo.pk:
            raise forms.ValidationError("Partenza e arrivo non possono coincidere.")
        return arrivo

    def clean_passeggeri_codici_socio(self) -> list[Capo]:
        capi = []
        for codice in _lista_valori(self.cleaned_data["passeggeri_codici_socio"]):
            capo = Capo.objects.filter(pk=codice).first()
            if capo is None:
                raise forms.ValidationError(f"Nessun capo con codice socio {codice}.")
            capi.append(capo)
        return capi

    def clean_passeggeri_nomi_liberi(self) -> list[str]:
        nomi = _lista_valori(self.cleaned_data["passeggeri_nomi_liberi"])
        for nome in nomi:
            verifica_testo(nome, 150, campo="Nome di un passeggero")
        return nomi


class RigaDuplicaForm(forms.Form):
    data_spesa = forms.DateField(label="Data del ritorno", widget=DataInput())


class RespingiNotaForm(forms.Form):
    causale = forms.CharField(
        label="Causale del respingimento",
        max_length=1000,
        widget=forms.Textarea(attrs={"rows": 3}),
        help_text="Obbligatoria in ogni caso: un respingimento senza causale non è possibile.",
    )


class _RigaField(forms.ModelChoiceField):
    def label_from_instance(self, riga) -> str:
        importo = "" if riga.importo is None else f" — {number_format(riga.importo, 2)} €"
        return f"{riga.categoria.nome} del {riga.data:%d/%m/%Y}{importo}"


class RilievoNotaForm(forms.Form):
    """F6d: base comune a `richiedi_integrazione` (D-38, si sblocca solo con
    un nuovo allegato) e `richiedi_conferma` (si sblocca con un semplice
    assenso) — la view sceglie quale funzione di `transizioni.py` chiamare,
    il form valida solo riga e testo."""

    riga = _RigaField(queryset=RigaSpesa.objects.none(), label="Riga oggetto del rilievo")
    testo = forms.CharField(
        label="Motivo del rilievo",
        max_length=1000,
        widget=forms.Textarea(attrs={"rows": 3}),
    )

    def __init__(self, *args, righe=None, **kwargs):
        super().__init__(*args, **kwargs)
        if righe is not None:
            self.fields["riga"].queryset = righe


class LiquidaNotaForm(forms.Form):
    """D-67 (§ riquadro liquidazione): modalità/data/estremi di tracciabilità
    sono valorizzati qui, da chi liquida (segreteria/RdZ/admin) — nessun
    percorso li valorizzava prima, il PDF li mostrava vuoti."""

    anno_liquidazione = forms.IntegerField(
        label="Anno di liquidazione", min_value=ANNO_MINIMO, max_value=ANNO_MASSIMO
    )
    modalita_pagamento = forms.ChoiceField(
        label="Modalità di pagamento", choices=ModalitaPagamento.choices
    )
    data_pagamento = forms.DateField(label="Data di pagamento", widget=DataInput())
    riferimento_tracciabilita = forms.CharField(
        label="Riferimento di tracciabilità",
        required=False,
        max_length=100,
        help_text="Es. CRO del bonifico. Obbligatorio se la modalità è bonifico.",
    )

    def clean(self):
        dati = super().clean()
        if dati.get("modalita_pagamento") == ModalitaPagamento.BONIFICO and not dati.get(
            "riferimento_tracciabilita"
        ):
            self.add_error(
                "riferimento_tracciabilita",
                "Obbligatorio per la modalità di pagamento bonifico.",
            )
        return dati


class EventoFondiForm(forms.Form):
    """F6f: la queryset esclude sempre l'evento di origine — `fondi_eventi()`
    blocca comunque origine==destinazione, ma non ha senso proporlo come
    opzione selezionabile."""

    destinazione = forms.ModelChoiceField(queryset=Evento.objects.none(), label="Fondi in")

    def __init__(self, *args, origine=None, **kwargs):
        super().__init__(*args, **kwargs)
        queryset = Evento.objects.all().order_by("-data_inizio")
        if origine is not None:
            queryset = queryset.exclude(pk=origine.pk)
        self.fields["destinazione"].queryset = queryset


class ImpostazioniNoteSpeseForm(forms.ModelForm):
    """F7/D-64: `report_giorni_settimana` è dichiarato qui invece di
    lasciarlo al widget di default per un `JSONField` (una `Textarea`
    illeggibile) — stesso widget/pattern già in uso per i filtri multipli
    di D-23 (`apps.anagrafica.forms.ChoiceFieldMultiploOpzionale` +
    `SelectMultiploADiscesa`, dal tema)."""

    report_giorni_settimana = ChoiceFieldMultiploOpzionale(
        label="Giorni di invio",
        choices=GiornoSettimana.choices,
        required=False,
        help_text="Se non scegli nessun giorno il report resta spento.",
        widget=SelectMultiploADiscesa(placeholder="Nessun giorno"),
    )

    class Meta:
        model = ImpostazioniNoteSpese
        fields = [
            "autorizzazione_rdz",
            "report_giorni_settimana",
            "report_orario",
            "report_destinatari_segreteria",
            "report_destinatari_rdz",
            "report_destinatari_admin",
        ]
        widgets = {"report_orario": forms.TimeInput(attrs={"type": "time"})}
        labels = {
            "autorizzazione_rdz": "Autorizzazione degli RdZ",
            "report_orario": "Orario di invio",
            "report_destinatari_rdz": "Responsabili di Zona",
            "report_destinatari_admin": "Amministratori",
        }
        help_texts = {
            "autorizzazione_rdz": "Quante firme dei Responsabili di Zona servono per una nota.",
            "report_orario": "Serve se hai scelto almeno un giorno.",
        }

    def clean_report_giorni_settimana(self):
        # ChoiceFieldMultiploOpzionale restituisce stringhe (submit HTML):
        # GiornoSettimana/report_giorni_settimana (JSONField) vogliono int.
        return [int(valore) for valore in self.cleaned_data["report_giorni_settimana"]]


class EsportazioneNoteForm(forms.Form):
    """F8/D-68: un solo form per i quattro raggruppamenti, la scelta del
    formato riusa lo stesso schema di `apps.contributi.forms.BonificiGeneraForm`."""

    FORMATO_CHOICES = [("csv", "CSV"), ("xlsx", "XLSX")]

    anno_liquidazione = forms.IntegerField(
        label="Anno di liquidazione", min_value=ANNO_MINIMO, max_value=ANNO_MASSIMO
    )
    raggruppamento = forms.ChoiceField(
        label="Raggruppamento", choices=RaggruppamentoEsportazione.choices
    )
    formato = forms.ChoiceField(label="Formato", choices=FORMATO_CHOICES, initial="csv")
