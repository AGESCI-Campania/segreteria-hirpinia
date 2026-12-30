"""Viste di `contributi`: apertura campagna, inserimento manuale, caricamento
massivo a due fasi (D-21) — stesso schema anteprima/conferma già in uso in
`apps/anagrafica/views.py` (mai una scrittura prima della conferma esplicita,
CLAUDE.md)."""

import base64
import csv
import io
import mimetypes

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.base import ContentFile
from django.db.models import Q
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.views import View
from django.views.generic import ListView
from openpyxl import Workbook

from apps.accounts.mixins import RuoloRequiredMixin
from apps.accounts.permessi import gruppi_visibili, ha_perimetro_zona, ruoli_effettivi
from apps.accounts.ruolo_in_uso import altre_scelte_che
from apps.anagrafica.conteggi import conteggi_leggibili
from apps.anagrafica.models import CensimentoCapo
from apps.core.messaggi import messaggi_per_campo, messaggio_utente
from apps.core.mixins import BreadcrumbExtraMixin
from apps.core.models import ImpostazioniPiattaforma
from apps.core.pdf import contesto_carta_intestata
from apps.core.richiesta import codice_o_404
from apps.core.views import RUOLI_GESTIONE_IMPOSTAZIONI
from apps.organizzazione.models import Gruppo

from .avvisi_email import destinatari
from .bonifici import RigaBonifico, genera_righe_bonifici, verifica_iban
from .campagne import (
    RUOLI_GESTIONE_CAMPAGNA,
    anno_modificabile,
    apri_campagna,
    avvia_valutazione,
    chiudi_campagna,
    liquida_campagna,
    modifica_campagna,
    puo_gestire_campagna,
    puo_modificare_campagna,
    riapri_campagna,
)
from .forms import (
    AllegatoPartecipazioneForm,
    BonificiGeneraForm,
    CampagnaForm,
    ImportazionePartecipazioniForm,
    LiquidaCampagnaForm,
    ModificaCampagnaForm,
    PartecipazioneManualeForm,
    RespingiPartecipazioneForm,
    RichiediDocumentiForm,
)
from .importazione_partecipazioni import (
    COLONNE_TRACCIATO,
    applica_piano_partecipazioni,
    costruisci_piano_partecipazioni,
    leggi_righe_csv,
    leggi_righe_xlsx,
)
from .inserimento import (
    RUOLI_GESTIONE_PARTECIPAZIONI,
    RUOLI_LETTURA_PARTECIPAZIONI,
    inserisci_partecipazione_manuale,
    puo_gestire_partecipazioni,
)
from .models import (
    AllegatoPartecipazione,
    Campagna,
    ImportazionePartecipazioni,
    Partecipazione,
    StatoCampagna,
    StatoPartecipazione,
    TipologiaCampo,
)
from .riepilogo import calcola_riepilogo
from .riepilogo_gruppi import (
    dichiara_nessun_rimborso,
    gruppi_azionabili,
    revoca_dichiarazione_nessun_rimborso,
    riepilogo_gruppi,
)
from .simulazione import simula_calcolo
from .valutazione import (
    RUOLI_VALUTAZIONE_PARTECIPAZIONI,
    approva_partecipazione,
    carica_allegato,
    puo_valutare_partecipazioni,
    respingi_partecipazione,
    richiedi_documenti,
)
from .visibilita import (
    STATI_CON_VISIBILITA_CROSS_GRUPPO,
    allegato_visibile,
    partecipazioni_visibili,
    totali_altri_gruppi,
)

_SESSION_FILE_B64 = "contributi_import_file_b64"
_SESSION_NOME_FILE = "contributi_import_nome_file"
_SESSION_CAMPAGNA_ID = "contributi_import_campagna_id"
_SESSION_UTENTE_ID = "contributi_import_utente_id"

_ETICHETTA_SEZIONE = "Contributo Fo.Ca."


def _etichetta_campagna(pk) -> str:
    # Issue #13: stesso schema difensivo di GruppoGestioneView.breadcrumb_extra
    # (apps/organizzazione/views.py) — fallback al pk grezzo se la campagna
    # non viene trovata, mai un breadcrumb che solleva un'eccezione.
    anno = Campagna.objects.filter(pk=pk).values_list("anno", flat=True).first()
    return f"Campagna {anno}" if anno else str(pk)


def _voce_sezione() -> dict:
    return {"label": _ETICHETTA_SEZIONE, "url": reverse("contributi:campagna_lista")}


def _voce_campagna(pk) -> dict:
    """La campagna come passo intermedio del percorso: si può tornare alla sua pagina."""
    if pk is None:  # importazione inesistente: il percorso compare anche nella pagina di errore
        return {"label": "Campagna"}
    return {
        "label": _etichetta_campagna(pk),
        "url": reverse("contributi:campagna_dettaglio", args=[pk]),
    }


class CampagnaListaView(RuoloRequiredMixin, ListView):
    ruoli_ammessi = RUOLI_LETTURA_PARTECIPAZIONI
    template_name = "contributi/campagna_lista.html"
    context_object_name = "campagne"

    def get_queryset(self):
        return Campagna.objects.all()

    def get_context_data(self, **kwargs):
        contesto = super().get_context_data(**kwargs)
        # Issue #14: stesso controllo "solo diretti" già usato da
        # `CampagnaCreaView`/`core:impostazioni` (RuoloRequiredMixin con
        # ruoli_ammessi_solo_diretti=True) — non riusare puo_gestire_campagna()
        # così com'è, non esclude i delegati e mostrerebbe il pulsante a chi
        # otterrebbe comunque 403.
        tipi_diretti = {r.tipo for r in ruoli_effettivi(self.request.user) if not r.is_delega}
        contesto["puo_gestire_campagna"] = bool(tipi_diretti & RUOLI_GESTIONE_CAMPAGNA)
        contesto["puo_gestire_impostazioni"] = bool(tipi_diretti & RUOLI_GESTIONE_IMPOSTAZIONI)
        # Issue #15: Campagna.Meta.ordering = ["-anno"], quindi il primo
        # elemento del queryset già ordinato è l'ultima campagna — nessuna
        # query aggiuntiva. Resta comunque in tabella (nessuna esclusione).
        campagne = contesto[self.context_object_name]
        contesto["ultima_campagna"] = campagne[0] if campagne else None
        return contesto


class CampagnaCreaView(RuoloRequiredMixin, BreadcrumbExtraMixin, View):
    ruoli_ammessi = RUOLI_GESTIONE_CAMPAGNA
    ruoli_ammessi_solo_diretti = True
    template_name = "contributi/campagna_crea.html"

    @classmethod
    def breadcrumb_extra(cls, request):
        return [_voce_sezione(), {"label": "Nuova campagna"}]

    def get(self, request):
        return render(request, self.template_name, {"form": CampagnaForm()})

    def post(self, request):
        form = CampagnaForm(request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form})

        try:
            campagna = apri_campagna(utente=request.user, **form.cleaned_data)
        except (PermissionDenied, ValidationError) as exc:
            form.add_error(None, messaggio_utente(exc))
            return render(request, self.template_name, {"form": form})

        messages.success(request, "Campagna creata.")
        return redirect(reverse("contributi:campagna_dettaglio", args=[campagna.pk]))


class CampagnaModificaView(RuoloRequiredMixin, BreadcrumbExtraMixin, View):
    ruoli_ammessi = RUOLI_GESTIONE_CAMPAGNA
    ruoli_ammessi_solo_diretti = True
    template_name = "contributi/campagna_modifica.html"

    @classmethod
    def breadcrumb_extra(cls, request):
        pk = request.resolver_match.kwargs.get("pk")
        return [
            _voce_sezione(),
            _voce_campagna(pk),
            {"label": "Modifica la campagna"},
        ]

    def get(self, request, pk):
        campagna = get_object_or_404(Campagna, pk=pk)
        if not puo_modificare_campagna(request.user, campagna):
            messages.error(
                request,
                f"La campagna è «{campagna.get_stato_display()}»: i suoi dati non si possono "
                "più cambiare.",
            )
            return redirect(reverse("contributi:campagna_dettaglio", args=[campagna.pk]))
        form = ModificaCampagnaForm(
            instance=campagna, anno_modificabile=anno_modificabile(campagna)
        )
        return render(request, self.template_name, {"campagna": campagna, "form": form})

    def post(self, request, pk):
        campagna = get_object_or_404(Campagna, pk=pk)
        form = ModificaCampagnaForm(
            request.POST, instance=campagna, anno_modificabile=anno_modificabile(campagna)
        )
        contesto = {"campagna": campagna, "form": form}
        if not form.is_valid():
            return render(request, self.template_name, contesto)
        try:
            modifica_campagna(request, utente=request.user, campagna=campagna, **form.cleaned_data)
        except (PermissionDenied, ValidationError) as exc:
            campi = messaggi_per_campo(exc) if isinstance(exc, ValidationError) else None
            for campo, messaggio in (campi or {"": messaggio_utente(exc)}).items():
                form.add_error(campo if campo in form.fields else None, messaggio)
            return render(request, self.template_name, contesto)

        messages.success(request, "Dati della campagna aggiornati.")
        return redirect(reverse("contributi:campagna_dettaglio", args=[pk]))


class CampagnaDettaglioView(RuoloRequiredMixin, BreadcrumbExtraMixin, View):
    ruoli_ammessi = RUOLI_LETTURA_PARTECIPAZIONI
    template_name = "contributi/campagna_dettaglio.html"

    @classmethod
    def breadcrumb_extra(cls, request):
        pk = request.resolver_match.kwargs.get("pk")
        return [_voce_sezione(), {"label": _etichetta_campagna(pk)}]

    def get(self, request, pk):
        campagna = get_object_or_404(Campagna, pk=pk)
        partecipazioni = (
            partecipazioni_visibili(request.user, campagna)
            .select_related("capo", "gruppo", "tipologia")
            .prefetch_related("contributi", "allegati")
        )
        contesto = {
            "campagna": campagna,
            "partecipazioni": partecipazioni,
            "puo_gestire_campagna": puo_gestire_campagna(request.user),
            "puo_modificare_campagna": puo_modificare_campagna(request.user, campagna),
            "puo_gestire_partecipazioni": puo_gestire_partecipazioni(request.user),
            "puo_valutare_partecipazioni": puo_valutare_partecipazioni(request.user),
        }
        if campagna.stato == StatoCampagna.APERTA and not contesto["puo_gestire_partecipazioni"]:
            contesto["ruoli_per_inserire"] = altre_scelte_che(
                request, lambda u: bool(gruppi_azionabili(u, campagna))
            )
        if campagna.stato in STATI_CON_VISIBILITA_CROSS_GRUPPO:
            contesto["riepilogo"] = calcola_riepilogo(campagna)
            contesto["totali_altri_gruppi"] = totali_altri_gruppi(request.user, campagna)
        return render(request, self.template_name, contesto)


class CampagnaRiepilogoGruppiView(RuoloRequiredMixin, BreadcrumbExtraMixin, View):
    ruoli_ammessi = RUOLI_LETTURA_PARTECIPAZIONI
    template_name = "contributi/campagna_riepilogo_gruppi.html"

    @classmethod
    def breadcrumb_extra(cls, request):
        pk = request.resolver_match.kwargs.get("pk")
        return [
            _voce_sezione(),
            _voce_campagna(pk),
            {"label": "Riepilogo gruppi"},
        ]

    def get(self, request, pk):
        campagna = get_object_or_404(Campagna, pk=pk)
        return render(
            request,
            self.template_name,
            {
                "campagna": campagna,
                "righe": riepilogo_gruppi(campagna),
                "gruppi_azionabili": gruppi_azionabili(request.user, campagna),
            },
        )

    def post(self, request, pk):
        if not puo_gestire_partecipazioni(request.user):
            raise PermissionDenied
        campagna = get_object_or_404(Campagna, pk=pk)
        gruppo = get_object_or_404(Gruppo, pk=codice_o_404(request.POST.get("gruppo")))
        azione = request.POST.get("azione")
        try:
            if azione == "dichiara":
                dichiara_nessun_rimborso(utente=request.user, campagna=campagna, gruppo=gruppo)
                messages.success(request, f"{gruppo.nome}: dichiarazione registrata.")
            elif azione == "revoca":
                revoca_dichiarazione_nessun_rimborso(
                    utente=request.user, campagna=campagna, gruppo=gruppo
                )
                messages.success(request, f"{gruppo.nome}: dichiarazione revocata.")
            else:
                raise ValidationError("Azione non riconosciuta.")
        except (PermissionDenied, ValidationError) as exc:
            messages.error(request, messaggio_utente(exc))
        return redirect(reverse("contributi:campagna_riepilogo_gruppi", args=[pk]))


class PartecipazioneInserisciView(RuoloRequiredMixin, BreadcrumbExtraMixin, View):
    ruoli_ammessi = RUOLI_GESTIONE_PARTECIPAZIONI
    template_name = "contributi/partecipazione_inserisci.html"

    @classmethod
    def breadcrumb_extra(cls, request):
        campagna_id = request.resolver_match.kwargs.get("campagna_id")
        return [
            _voce_sezione(),
            _voce_campagna(campagna_id),
            {"label": "Inserisci partecipazione"},
        ]

    def _contesto(self, campagna, form):
        # ID della tipologia "Altro" (M15): serve al JS per mostrare il
        # campo descrizione_altro solo quando quella tipologia è
        # selezionata; la validazione reale resta in Partecipazione.clean().
        tipologia_altro_pk = (
            TipologiaCampo.objects.filter(codice="ALTRO").values_list("pk", flat=True).first()
        )
        # Mappa tipologia -> quota_default (M17): serve al JS per
        # precompilare quota_versata quando cambia la tipologia scelta; il
        # fallback server-side in inserimento.py resta il punto di verità,
        # questo è solo un aiuto in UI, non validato lato client.
        quote_default = {
            str(pk): str(quota)
            for pk, quota in TipologiaCampo.objects.filter(
                attiva=True, quota_default__isnull=False
            ).values_list("pk", "quota_default")
        }
        return {
            "campagna": campagna,
            "form": form,
            "tipologia_altro_pk": tipologia_altro_pk,
            "quote_default": quote_default,
        }

    def get(self, request, campagna_id):
        campagna = get_object_or_404(Campagna, pk=campagna_id)
        return render(
            request, self.template_name, self._contesto(campagna, PartecipazioneManualeForm())
        )

    def post(self, request, campagna_id):
        campagna = get_object_or_404(Campagna, pk=campagna_id)
        form = PartecipazioneManualeForm(request.POST)
        if not form.is_valid():
            return render(request, self.template_name, self._contesto(campagna, form))

        dati = form.cleaned_data
        try:
            inserisci_partecipazione_manuale(
                utente=request.user,
                campagna=campagna,
                codice_socio=dati["codice_socio"],
                tipologia=dati["tipologia"],
                descrizione_altro=dati["descrizione_altro"],
                data_inizio=dati["data_inizio"],
                data_fine=dati["data_fine"],
                luogo=dati["luogo"],
                quota_versata=dati["quota_versata"],
                note=dati["note"],
            )
        except (PermissionDenied, ValidationError) as exc:
            campi = messaggi_per_campo(exc) if isinstance(exc, ValidationError) else None
            if campi:
                for campo, messaggio in campi.items():
                    if campo in form.fields:
                        form.add_error(campo, messaggio)
                    else:
                        form.add_error(None, messaggio)
            else:
                form.add_error(None, messaggio_utente(exc))
            return render(request, self.template_name, self._contesto(campagna, form))

        messages.success(request, "Partecipazione inserita.")
        return redirect(reverse("contributi:campagna_dettaglio", args=[campagna.pk]))


LIMITE_RISULTATI_AUTOCOMPLETE = 15
MINIMO_CARATTERI_AUTOCOMPLETE = 2


class PartecipazioniRicercaSociAutocompleteView(RuoloRequiredMixin, View):
    """Autocompletamento per "Inserisci partecipazione" (M14): **terzo**
    endpoint di ricerca soci, distinto sia da `cerca_capo_per_codice_socio`
    (D-34, solo match esatto per codice socio, nessun elenco sfogliabile) sia
    da `apps.anagrafica.views.RicercaSociAutocompleteView` (M7, che copre
    esplicitamente tutti i gruppi per decisione di prodotto presa in quella
    milestone). Qui il perimetro è quello dell'inserimento partecipazioni
    (D-21/D-34): un CG vede solo i censiti nel proprio gruppo, SEGRETERIA/
    ADMIN/RDZ vedono tutta la zona — stessa `gruppi_visibili()` già usata da
    `apps.contributi.inserimento.risolvi_gruppo_competente`. Non riusare
    questo endpoint per l'assegnazione incarico né viceversa: i due perimetri
    sono diversi per decisione esplicita."""

    ruoli_ammessi = RUOLI_GESTIONE_PARTECIPAZIONI

    def get(self, request, campagna_id):
        campagna = get_object_or_404(Campagna, pk=campagna_id)
        query = request.GET.get("q", "").strip()
        if len(query) < MINIMO_CARATTERI_AUTOCOMPLETE:
            return JsonResponse({"risultati": []})

        # Esclude E9001 (A-8), come già fa risolvi_gruppo_competente: né
        # gruppi_visibili() né GruppoQuerySet.attivi() lo escludono da soli,
        # e senza questo filtro l'autocomplete proporrebbe censiti che poi
        # l'inserimento rifiuterebbe comunque.
        gruppi = gruppi_visibili(request.user, campagna.anno).exclude(is_comitato_zona=True)
        censimenti = (
            CensimentoCapo.objects.confermati()
            .filter(anno_scout=campagna.anno, gruppo__in=gruppi, capo__attivo=True)
            .filter(
                Q(capo__nome__icontains=query)
                | Q(capo__cognome__icontains=query)
                | Q(capo__codice_socio__icontains=query)
                | Q(gruppo__nome__icontains=query)
            )
            .select_related("capo", "gruppo")
            .order_by("capo__cognome", "capo__nome")[:LIMITE_RISULTATI_AUTOCOMPLETE]
        )
        risultati = [
            {
                "codice_socio": c.capo.codice_socio,
                "nome": c.capo.nome,
                "cognome": c.capo.cognome,
                "gruppo": c.gruppo.nome,
            }
            for c in censimenti
        ]
        return JsonResponse({"risultati": risultati})


class PartecipazioniImportAnteprimaView(RuoloRequiredMixin, BreadcrumbExtraMixin, View):
    """L'anteprima non scrive nulla: il file caricato si legge solo in
    memoria e i bytes originali si tengono in sessione (DB-backed, base64)
    per la conferma, mai su disco (D-17)."""

    ruoli_ammessi = RUOLI_GESTIONE_PARTECIPAZIONI
    template_name = "contributi/partecipazioni_import_anteprima.html"

    @classmethod
    def breadcrumb_extra(cls, request):
        campagna_id = request.resolver_match.kwargs.get("campagna_id")
        return [
            _voce_sezione(),
            _voce_campagna(campagna_id),
            {"label": "Carica da xlsx/CSV"},
        ]

    def get(self, request, campagna_id):
        campagna = get_object_or_404(Campagna, pk=campagna_id)
        return render(
            request,
            self.template_name,
            {"campagna": campagna, "form": ImportazionePartecipazioniForm()},
        )

    def post(self, request, campagna_id):
        campagna = get_object_or_404(Campagna, pk=campagna_id)
        form = ImportazionePartecipazioniForm(request.POST, request.FILES)
        if not form.is_valid():
            return render(request, self.template_name, {"campagna": campagna, "form": form})

        file = form.cleaned_data["file"]
        contenuto = file.read()
        try:
            righe = _leggi_righe(file.name, contenuto)
        except Exception:  # file corrotto o di altro tipo: openpyxl solleva tipi diversi
            form.add_error("file", "Il file non è un Excel (.xlsx) o un CSV leggibile.")
            return render(request, self.template_name, {"campagna": campagna, "form": form})
        piano = costruisci_piano_partecipazioni(righe, campagna=campagna, utente=request.user)

        request.session[_SESSION_FILE_B64] = base64.b64encode(contenuto).decode("ascii")
        request.session[_SESSION_NOME_FILE] = file.name
        request.session[_SESSION_CAMPAGNA_ID] = campagna.pk
        request.session[_SESSION_UTENTE_ID] = request.user.pk

        return render(request, self.template_name, {"campagna": campagna, "piano": piano})


class PartecipazioniImportConfermaView(RuoloRequiredMixin, View):
    """POST-only: rilegge il file dalla sessione e ricalcola il piano da zero
    (mai riusa quello dell'anteprima), poi applica."""

    ruoli_ammessi = RUOLI_GESTIONE_PARTECIPAZIONI

    def post(self, request, campagna_id):
        campagna = get_object_or_404(Campagna, pk=campagna_id)

        file_b64 = request.session.get(_SESSION_FILE_B64)
        utente_id = request.session.get(_SESSION_UTENTE_ID)
        campagna_sessione_id = request.session.get(_SESSION_CAMPAGNA_ID)
        if not file_b64 or utente_id != request.user.pk or campagna_sessione_id != campagna.pk:
            messages.error(
                request, "L'anteprima è scaduta o non è più valida: ripeti il caricamento del file."
            )
            return redirect(
                reverse("contributi:partecipazioni_import_anteprima", args=[campagna.pk])
            )

        nome_file = request.session.get(_SESSION_NOME_FILE) or "partecipazioni"
        contenuto = base64.b64decode(file_b64)
        righe = _leggi_righe(nome_file, contenuto)
        piano = costruisci_piano_partecipazioni(righe, campagna=campagna, utente=request.user)

        if not piano.valido:
            messages.error(request, "Il caricamento non è più valido: ripeti l'operazione.")
            return redirect(
                reverse("contributi:partecipazioni_import_anteprima", args=[campagna.pk])
            )

        file_originale = ContentFile(contenuto, name=nome_file)
        importazione = applica_piano_partecipazioni(
            piano, file_originale=file_originale, utente=request.user
        )

        for chiave in (
            _SESSION_FILE_B64,
            _SESSION_NOME_FILE,
            _SESSION_CAMPAGNA_ID,
            _SESSION_UTENTE_ID,
        ):
            request.session.pop(chiave, None)

        messages.success(request, "Importazione partecipazioni completata.")
        return redirect(
            reverse("contributi:importazione_partecipazioni_dettaglio", args=[importazione.pk])
        )


class ImportazionePartecipazioniDettaglioView(RuoloRequiredMixin, BreadcrumbExtraMixin, View):
    ruoli_ammessi = RUOLI_GESTIONE_PARTECIPAZIONI
    template_name = "contributi/importazione_partecipazioni_dettaglio.html"

    @classmethod
    def breadcrumb_extra(cls, request):
        pk = request.resolver_match.kwargs.get("pk")
        campagna_id = (
            ImportazionePartecipazioni.objects.filter(pk=pk)
            .values_list("campagna_id", flat=True)
            .first()
        )
        return [
            _voce_sezione(),
            _voce_campagna(campagna_id),
            {"label": "Registro importazioni"},
        ]

    def get(self, request, pk):
        importazione = get_object_or_404(
            ImportazionePartecipazioni.objects.select_related("campagna", "utente"), pk=pk
        )
        # Le anomalie possono riguardare capi di altri gruppi: un capogruppo vede solo
        # le importazioni che ha fatto.
        if importazione.utente_id != request.user.pk and not ha_perimetro_zona(request.user):
            raise PermissionDenied("Puoi vedere solo le importazioni che hai fatto tu.")
        contesto = {
            "importazione": importazione,
            "conteggi": conteggi_leggibili(importazione.conteggi),
        }
        return render(request, self.template_name, contesto)


class ModelloXlsxPartecipazioniView(RuoloRequiredMixin, View):
    """Genera al volo (mai su disco) il modello xlsx vuoto con le colonne del
    tracciato di D-21."""

    ruoli_ammessi = RUOLI_GESTIONE_PARTECIPAZIONI

    def get(self, request, campagna_id):
        get_object_or_404(Campagna, pk=campagna_id)
        cartella = Workbook()
        foglio = cartella.active
        foglio.append(list(COLONNE_TRACCIATO))
        buffer = io.BytesIO()
        cartella.save(buffer)
        response = HttpResponse(
            buffer.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = 'attachment; filename="modello_partecipazioni.xlsx"'
        return response


class CampagnaAvviaValutazioneView(RuoloRequiredMixin, View):
    ruoli_ammessi = RUOLI_GESTIONE_CAMPAGNA

    def post(self, request, pk):
        campagna = get_object_or_404(Campagna, pk=pk)
        try:
            avvia_valutazione(utente=request.user, campagna=campagna)
        except (PermissionDenied, ValidationError) as exc:
            messages.error(request, messaggio_utente(exc))
        else:
            messages.success(
                request,
                "Valutazione avviata: le tipologie ad approvazione automatica "
                "sono state approvate.",
            )
        return redirect(reverse("contributi:campagna_dettaglio", args=[campagna.pk]))


class CampagnaSimulaView(RuoloRequiredMixin, View):
    ruoli_ammessi = RUOLI_GESTIONE_CAMPAGNA

    def post(self, request, pk):
        campagna = get_object_or_404(Campagna, pk=pk)
        try:
            risultato = simula_calcolo(utente=request.user, campagna=campagna)
        except (PermissionDenied, ValidationError) as exc:
            messages.error(request, messaggio_utente(exc))
        else:
            messages.success(
                request,
                f"Simulazione eseguita: {risultato.n} partecipazioni approvate, "
                f"quota proporzionale {risultato.quota_proporzionale:.2f}, "
                f"residuo {risultato.residuo:.2f}.",
            )
        return redirect(reverse("contributi:campagna_dettaglio", args=[campagna.pk]))


class CampagnaChiudiView(RuoloRequiredMixin, View):
    ruoli_ammessi = RUOLI_GESTIONE_CAMPAGNA

    def post(self, request, pk):
        campagna = get_object_or_404(Campagna, pk=pk)
        try:
            chiudi_campagna(request, utente=request.user, campagna=campagna)
        except (PermissionDenied, ValidationError) as exc:
            messages.error(request, messaggio_utente(exc))
        else:
            messages.success(request, "Campagna chiusa: importi congelati.")
        return redirect(reverse("contributi:campagna_dettaglio", args=[campagna.pk]))


class CampagnaRiapriView(RuoloRequiredMixin, View):
    ruoli_ammessi = RUOLI_GESTIONE_CAMPAGNA

    def post(self, request, pk):
        campagna = get_object_or_404(Campagna, pk=pk)
        try:
            riapri_campagna(utente=request.user, campagna=campagna)
        except (PermissionDenied, ValidationError) as exc:
            messages.error(request, messaggio_utente(exc))
        else:
            messages.success(
                request, "Campagna riaperta: è di nuovo possibile inserire partecipazioni."
            )
        return redirect(reverse("contributi:campagna_dettaglio", args=[campagna.pk]))


class BonificiGeneraView(RuoloRequiredMixin, BreadcrumbExtraMixin, View):
    ruoli_ammessi = RUOLI_GESTIONE_CAMPAGNA
    template_name = "contributi/bonifici_genera.html"

    @classmethod
    def breadcrumb_extra(cls, request):
        pk = request.resolver_match.kwargs.get("pk")
        return [
            _voce_sezione(),
            _voce_campagna(pk),
            {"label": "Genera bonifici"},
        ]

    def get(self, request, pk):
        campagna = get_object_or_404(Campagna, pk=pk)
        causale_default = ImpostazioniPiattaforma.corrente().causale_bonifico_default or (
            f"Contributo FoCa {campagna.anno} - AGESCI Zona Hirpinia"
        )
        form = BonificiGeneraForm(initial={"causale": causale_default})
        return render(request, self.template_name, {"campagna": campagna, "form": form})

    def post(self, request, pk):
        campagna = get_object_or_404(Campagna, pk=pk)
        form = BonificiGeneraForm(request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {"campagna": campagna, "form": form})

        try:
            righe = genera_righe_bonifici(campagna, causale=form.cleaned_data["causale"])
            verifica_iban(righe)
        except ValidationError as exc:
            form.add_error(None, messaggio_utente(exc))
            return render(request, self.template_name, {"campagna": campagna, "form": form})

        if form.cleaned_data["formato"] == "xlsx":
            return _bonifici_xlsx(righe, campagna)
        return _bonifici_csv(righe, campagna)


class CampagnaLiquidaView(RuoloRequiredMixin, BreadcrumbExtraMixin, View):
    ruoli_ammessi = RUOLI_GESTIONE_CAMPAGNA
    template_name = "contributi/campagna_liquida.html"

    @classmethod
    def breadcrumb_extra(cls, request):
        pk = request.resolver_match.kwargs.get("pk")
        return [
            _voce_sezione(),
            _voce_campagna(pk),
            {"label": "Liquida campagna"},
        ]

    def get(self, request, pk):
        campagna = get_object_or_404(Campagna, pk=pk)
        return render(
            request, self.template_name, {"campagna": campagna, "form": LiquidaCampagnaForm()}
        )

    def post(self, request, pk):
        campagna = get_object_or_404(Campagna, pk=pk)
        form = LiquidaCampagnaForm(request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {"campagna": campagna, "form": form})

        try:
            liquida_campagna(
                request,
                utente=request.user,
                campagna=campagna,
                data_liquidazione=form.cleaned_data["data_liquidazione"],
                riferimento_bonifico=form.cleaned_data["riferimento_bonifico"],
            )
        except (PermissionDenied, ValidationError) as exc:
            form.add_error(None, messaggio_utente(exc))
            return render(request, self.template_name, {"campagna": campagna, "form": form})

        messages.success(request, "Campagna liquidata.")
        return redirect(reverse("contributi:campagna_dettaglio", args=[campagna.pk]))


class CampagnaReportPdfView(RuoloRequiredMixin, View):
    # Documento per il Comitato/segreteria, stesso perimetro dei bonifici:
    # non per i singoli gruppi (D-13 mostra i totali altri gruppi a schermo,
    # non un PDF Zona-wide).
    ruoli_ammessi = RUOLI_GESTIONE_CAMPAGNA

    def get(self, request, pk):
        # Import locale: le librerie native di WeasyPrint (Pango/Cairo) non
        # sono sempre disponibili nell'ambiente di import (es. shell/test che
        # non toccano mai questa view); un import a livello di modulo
        # romperebbe l'avvio dell'intera app se assenti.
        from weasyprint import HTML

        campagna = get_object_or_404(Campagna, pk=pk)
        try:
            riepilogo = calcola_riepilogo(campagna)
        except ValidationError as exc:
            messages.error(request, messaggio_utente(exc))
            return redirect(reverse("contributi:campagna_dettaglio", args=[campagna.pk]))

        html = render_to_string(
            "contributi/riepilogo_pdf.html",
            {"campagna": campagna, "riepilogo": riepilogo, **contesto_carta_intestata()},
        )
        pdf = HTML(string=html).write_pdf()
        response = HttpResponse(pdf, content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="riepilogo_{campagna.anno}.pdf"'
        return response


def _avvisa_se_nessuno_riceve(request, partecipazione: Partecipazione) -> None:
    if not destinatari(partecipazione):
        messages.warning(
            request,
            "L'email di avviso non è partita: né chi ha inserito la partecipazione né i "
            f"capigruppo di {partecipazione.gruppo.nome} hanno un account attivo. "
            "Avvisa tu il gruppo.",
        )


class PartecipazioneApprovaView(RuoloRequiredMixin, View):
    ruoli_ammessi = RUOLI_VALUTAZIONE_PARTECIPAZIONI

    def post(self, request, campagna_id, pk):
        partecipazione = get_object_or_404(Partecipazione, pk=pk, campagna_id=campagna_id)
        try:
            approva_partecipazione(utente=request.user, partecipazione=partecipazione)
        except (PermissionDenied, ValidationError) as exc:
            messages.error(request, messaggio_utente(exc))
        else:
            messages.success(request, "Partecipazione approvata.")
        return redirect(reverse("contributi:campagna_dettaglio", args=[campagna_id]))


class PartecipazioneRespingiView(RuoloRequiredMixin, BreadcrumbExtraMixin, View):
    ruoli_ammessi = RUOLI_VALUTAZIONE_PARTECIPAZIONI
    template_name = "contributi/partecipazione_respingi.html"

    @classmethod
    def breadcrumb_extra(cls, request):
        campagna_id = request.resolver_match.kwargs.get("campagna_id")
        return [
            _voce_sezione(),
            _voce_campagna(campagna_id),
            {"label": "Respingi partecipazione"},
        ]

    def get(self, request, campagna_id, pk):
        partecipazione = get_object_or_404(Partecipazione, pk=pk, campagna_id=campagna_id)
        return render(
            request,
            self.template_name,
            {"partecipazione": partecipazione, "form": RespingiPartecipazioneForm()},
        )

    def post(self, request, campagna_id, pk):
        partecipazione = get_object_or_404(Partecipazione, pk=pk, campagna_id=campagna_id)
        form = RespingiPartecipazioneForm(request.POST)
        if not form.is_valid():
            return render(
                request, self.template_name, {"partecipazione": partecipazione, "form": form}
            )
        try:
            partecipazione = respingi_partecipazione(
                utente=request.user,
                partecipazione=partecipazione,
                motivazione=form.cleaned_data["motivazione"],
            )
        except (PermissionDenied, ValidationError) as exc:
            form.add_error(None, messaggio_utente(exc))
            return render(
                request, self.template_name, {"partecipazione": partecipazione, "form": form}
            )
        messages.success(request, "Partecipazione respinta.")
        _avvisa_se_nessuno_riceve(request, partecipazione)
        return redirect(reverse("contributi:campagna_dettaglio", args=[campagna_id]))


class PartecipazioneRichiediDocumentiView(RuoloRequiredMixin, BreadcrumbExtraMixin, View):
    ruoli_ammessi = RUOLI_VALUTAZIONE_PARTECIPAZIONI
    template_name = "contributi/partecipazione_documenti.html"

    @classmethod
    def breadcrumb_extra(cls, request):
        campagna_id = request.resolver_match.kwargs.get("campagna_id")
        return [
            _voce_sezione(),
            _voce_campagna(campagna_id),
            {"label": "Richiedi documenti"},
        ]

    def get(self, request, campagna_id, pk):
        partecipazione = get_object_or_404(Partecipazione, pk=pk, campagna_id=campagna_id)
        return render(
            request,
            self.template_name,
            {"partecipazione": partecipazione, "form": RichiediDocumentiForm()},
        )

    def post(self, request, campagna_id, pk):
        partecipazione = get_object_or_404(Partecipazione, pk=pk, campagna_id=campagna_id)
        form = RichiediDocumentiForm(request.POST)
        contesto = {"partecipazione": partecipazione, "form": form}
        if not form.is_valid():
            return render(request, self.template_name, contesto)
        try:
            partecipazione = richiedi_documenti(
                utente=request.user,
                partecipazione=partecipazione,
                motivo=form.cleaned_data["motivo"],
            )
        except (PermissionDenied, ValidationError) as exc:
            form.add_error(None, messaggio_utente(exc))
            return render(request, self.template_name, contesto)
        messages.success(request, "Documentazione richiesta al gruppo.")
        _avvisa_se_nessuno_riceve(request, partecipazione)
        return redirect(reverse("contributi:campagna_dettaglio", args=[campagna_id]))


class AllegatoPartecipazioneCaricaView(RuoloRequiredMixin, BreadcrumbExtraMixin, View):
    ruoli_ammessi = RUOLI_GESTIONE_PARTECIPAZIONI
    template_name = "contributi/allegato_carica.html"

    @classmethod
    def breadcrumb_extra(cls, request):
        campagna_id = request.resolver_match.kwargs.get("campagna_id")
        return [
            _voce_sezione(),
            _voce_campagna(campagna_id),
            {"label": "Carica allegato"},
        ]

    def _partecipazione(self, request, campagna_id, pk) -> Partecipazione:
        # La pagina mostra il nome del capo: solo a chi vede la partecipazione.
        campagna = get_object_or_404(Campagna, pk=campagna_id)
        return get_object_or_404(partecipazioni_visibili(request.user, campagna), pk=pk)

    def get(self, request, campagna_id, pk):
        partecipazione = self._partecipazione(request, campagna_id, pk)
        # Ci si arriva dal link dell'email, anche molto dopo.
        if partecipazione.stato != StatoPartecipazione.DOCUMENTI_RICHIESTI:
            messages.info(request, "Per questa partecipazione non servono altri documenti.")
            return redirect(reverse("contributi:campagna_dettaglio", args=[campagna_id]))
        return render(
            request,
            self.template_name,
            {"partecipazione": partecipazione, "form": AllegatoPartecipazioneForm()},
        )

    def post(self, request, campagna_id, pk):
        partecipazione = self._partecipazione(request, campagna_id, pk)
        form = AllegatoPartecipazioneForm(request.POST, request.FILES)
        if not form.is_valid():
            return render(
                request, self.template_name, {"partecipazione": partecipazione, "form": form}
            )
        try:
            carica_allegato(
                utente=request.user,
                partecipazione=partecipazione,
                file=form.cleaned_data["file"],
                tipo=form.cleaned_data["tipo"],
            )
        except (PermissionDenied, ValidationError) as exc:
            form.add_error(None, messaggio_utente(exc))
            return render(
                request, self.template_name, {"partecipazione": partecipazione, "form": form}
            )
        messages.success(request, "Documento caricato.")
        return redirect(reverse("contributi:campagna_dettaglio", args=[campagna_id]))


# I soli tipi che il browser apre nella pagina: un altro file caricato (un HTML, per
# esempio) aperto dal sito potrebbe eseguire codice, quindi si scarica e basta.
_TIPI_DA_APRIRE = frozenset({"application/pdf", "image/jpeg", "image/png"})


class AllegatoPartecipazioneScaricaView(RuoloRequiredMixin, View):
    """Unico accesso a un documento: `/media/` in produzione non è servita."""

    ruoli_ammessi = RUOLI_LETTURA_PARTECIPAZIONI

    def get(self, request, pk):
        allegato = get_object_or_404(
            AllegatoPartecipazione.objects.select_related("partecipazione__campagna"), pk=pk
        )
        if not allegato_visibile(request.user, allegato):
            raise PermissionDenied("Il documento è di un gruppo fuori dal tuo perimetro.")
        nome_file = (allegato.file.name or "").rsplit("/", 1)[-1]
        try:
            contenuto = allegato.file.open("rb")
        except FileNotFoundError as exc:
            raise Http404("Il file non c'è più.") from exc
        return FileResponse(
            contenuto,
            filename=nome_file,
            as_attachment=mimetypes.guess_type(nome_file)[0] not in _TIPI_DA_APRIRE,
        )


_COLONNE_BONIFICI = ["codice", "denominazione", "intestazione_conto", "iban", "importo", "causale"]


def _righe_bonifici_valori(righe: list[RigaBonifico]):
    for r in righe:
        yield [r.gruppo_codice, r.denominazione, r.intestazione_conto, r.iban, r.importo, r.causale]


def _bonifici_csv(righe: list[RigaBonifico], campagna: Campagna) -> HttpResponse:
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = f'attachment; filename="bonifici_{campagna.anno}.csv"'
    writer = csv.writer(response, delimiter=";")
    writer.writerow(_COLONNE_BONIFICI)
    for valori in _righe_bonifici_valori(righe):
        writer.writerow(valori)
    return response


def _bonifici_xlsx(righe: list[RigaBonifico], campagna: Campagna) -> HttpResponse:
    cartella = Workbook()
    foglio = cartella.active
    foglio.append(_COLONNE_BONIFICI)
    for valori in _righe_bonifici_valori(righe):
        foglio.append(valori)
    buffer = io.BytesIO()
    cartella.save(buffer)
    response = HttpResponse(
        buffer.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = f'attachment; filename="bonifici_{campagna.anno}.xlsx"'
    return response


def _leggi_righe(nome_file: str, contenuto: bytes):
    if nome_file.lower().endswith(".csv"):
        return leggi_righe_csv(contenuto.decode("utf-8-sig"))
    return leggi_righe_xlsx(contenuto)
