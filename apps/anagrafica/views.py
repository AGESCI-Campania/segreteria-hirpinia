"""Viste dell'import CSV BuonaStrada (§6.1) e dell'import PDF di
autorizzazione (§6.2): due fasi, anteprima e conferma, mai una scrittura sul
database prima della conferma esplicita (CLAUDE.md)."""

import base64
import csv
import io
import re
from contextlib import contextmanager

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.base import ContentFile
from django.db import connection, transaction
from django.db.models import OuterRef, Q, Subquery
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View
from django.views.generic import ListView
from openpyxl import Workbook

from apps.accounts.mixins import RuoloRequiredMixin
from apps.accounts.models import Utente
from apps.accounts.permessi import gruppi_visibili, ruoli_effettivi
from apps.core.messaggi import messaggi_per_campo, messaggio_utente
from apps.core.mixins import BreadcrumbExtraMixin, PercorsoMixin, passo
from apps.core.richiesta import intero_o_nulla
from apps.organizzazione.gruppi import (
    RUOLI_GESTIONE_GRUPPI,
    verifica_ruolo_gestione_dati_gruppo,
)
from apps.organizzazione.models import Gruppo, anno_scout_corrente

from . import incarichi_esterni
from .conteggi import conteggi_leggibili
from .esportazione import (
    RUOLI_VISUALIZZA_ANAGRAFICA,
    RUOLI_VISUALIZZAZIONE_ESPORTAZIONI,
    FiltriEsportazione,
    RigaEsportazione,
    colonne_per_profilo,
    etichetta_unita,
    genera_righe_esportazione,
    ordina_per_raggruppamento,
    permessi_visualizza_anagrafica,
    raggruppa_righe,
    tabella_per_capo,
)
from .forms import (
    EsportazioneAnagraficaForm,
    ImportazioneAutorizzazioniForm,
    ImportazioneCSVForm,
    IncaricoEsternoForm,
    IncaricoManualeForm,
    RicercaCapoForm,
)
from .importazione import (
    RUOLI_IMPORT_ANAGRAFICA,
    applica_piano,
    costruisci_piano,
    ultima_importazione_completata,
)
from .importazione_autorizzazioni import (
    applica_piano_autorizzazioni,
    costruisci_piano_autorizzazioni,
    estrai_pdf_da_file_caricati,
)
from .incarichi import (
    RUOLI_ASSEGNAZIONE_INCARICHI,
    RUOLI_RICERCA_CAPO,
    assegna_incarico_manuale,
    cerca_capo_per_codice_socio,
    cessa_incarico_manuale,
    incarichi_cessabili,
)
from .models import (
    Capo,
    CensimentoCapo,
    EsportazioneAnagrafica,
    ImportazioneAutorizzazioni,
    ImportazioneCSV,
    IncaricoEsterno,
    IncaricoUnita,
)
from .parser.buonacaccia import parse_csv
from .visibilita import capi_senza_incarichi, capi_visibili

_SESSION_TESTO = "anagrafica_import_csv_testo"
_SESSION_NOME_FILE = "anagrafica_import_csv_nome_file"
_SESSION_UTENTE_ID = "anagrafica_import_csv_utente_id"


# Importazione nata dall'ultima conferma: a chi conferma due volte si mostra quella.
_SESSION_ULTIMA = "anagrafica_import_ultima"
_BLOCCO_IMPORT = 7_300_001


@contextmanager
def _una_conferma_alla_volta(request):
    """Le conferme passano una per volta, anche da processi diversi, e ognuna
    rilegge la sessione dal database: con un doppio clic la seconda trova i file
    già tolti dalla prima e non importa di nuovo. Tutto in una transazione, così
    file tolti e importazione valgono insieme."""
    with transaction.atomic():
        with connection.cursor() as cursore:
            cursore.execute("SELECT pg_advisory_xact_lock(%s)", [_BLOCCO_IMPORT])
        yield type(request.session)(request.session.session_key)


def _chiudi_conferma(request, chiavi: tuple[str, ...], importazione) -> None:
    for chiave in chiavi:
        request.session.pop(chiave, None)
    request.session[_SESSION_ULTIMA] = [importazione._meta.model_name, importazione.pk]
    request.session.save()


def _gia_confermata(request, sessione, modello, url_name: str):
    """Risposta alla seconda conferma della stessa anteprima, se è questo il caso."""
    nome, pk = sessione.get(_SESSION_ULTIMA) or ("", None)
    if nome != modello._meta.model_name:
        return None
    messages.info(request, "L'importazione era già stata confermata: non è stata ripetuta.")
    return redirect(reverse(url_name, args=[pk]))


_ANAGRAFICA = ("Anagrafica",)
_IMPORTA = (_ANAGRAFICA, ("Importa", "anagrafica:importazione_cruscotto"))
_VISUALIZZA = (_ANAGRAFICA, ("Visualizza anagrafica", "anagrafica:esportazione"))


class _PercorsoImportazioneMixin(BreadcrumbExtraMixin):
    """Percorso del resoconto di un'importazione, con lo stesso titolo della pagina."""

    modello: type[ImportazioneCSV] | type[ImportazioneAutorizzazioni]
    titolo: str

    @classmethod
    def breadcrumb_extra(cls, request):
        pk = intero_o_nulla(str(request.resolver_match.kwargs.get("pk")))
        anno = cls.modello.objects.filter(pk=pk).values_list("anno_scout", flat=True).first()
        titolo = cls.titolo if anno is None else f"{cls.titolo} anno {anno}"
        return [*(passo(*voce) for voce in _IMPORTA), passo(titolo)]


class ImportazioneAnteprimaView(PercorsoMixin, RuoloRequiredMixin, View):
    """L'anteprima non scrive nulla: il file caricato si legge solo in
    memoria e il testo decodificato si tiene in sessione (DB-backed) per la
    conferma, mai su disco (D-17: niente pulizia differita via Celery)."""

    ruoli_ammessi = RUOLI_IMPORT_ANAGRAFICA
    template_name = "anagrafica/importazione_anteprima.html"
    percorso = (*_IMPORTA, ("Import CSV BuonaStrada",))

    def get(self, request):
        return render(request, self.template_name, {"form": ImportazioneCSVForm()})

    def post(self, request):
        form = ImportazioneCSVForm(request.POST, request.FILES)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form})

        file = form.cleaned_data["file"]
        try:
            testo = file.read().decode("utf-8-sig")
        except UnicodeDecodeError:
            testo = ""
        if not testo or "\x00" in testo:
            form.add_error("file", "Il file non è un CSV leggibile: scaricalo di nuovo.")
            return render(request, self.template_name, {"form": form})
        risultato = parse_csv(io.StringIO(testo))
        piano = costruisci_piano(risultato)

        if not piano.valido:
            dettaglio = "; ".join(risultato.anomalie_file) or "file non riconosciuto."
            form.add_error("file", f"Impossibile determinare l'anno scout dal file: {dettaglio}")
            return render(request, self.template_name, {"form": form})

        request.session[_SESSION_TESTO] = testo
        request.session[_SESSION_NOME_FILE] = file.name
        request.session[_SESSION_UTENTE_ID] = request.user.pk

        contesto = {
            "piano": piano,
            "ultima_importazione": ultima_importazione_completata(piano.anno_scout),
        }
        return render(request, self.template_name, contesto)


class ImportazioneConfermaView(RuoloRequiredMixin, View):
    """POST-only: rilegge il CSV dalla sessione e ricalcola il piano da zero
    (mai riusa quello dell'anteprima), poi scrive tutto dentro
    `applica_piano()`. Anteprima e conferma devono avvenire nella stessa
    sessione utente."""

    ruoli_ammessi = RUOLI_IMPORT_ANAGRAFICA

    def post(self, request):
        with _una_conferma_alla_volta(request) as sessione:
            return self._conferma(request, sessione)

    def _conferma(self, request, sessione):
        testo = sessione.get(_SESSION_TESTO)
        utente_id = sessione.get(_SESSION_UTENTE_ID)
        if not testo or utente_id != request.user.pk:
            gia_fatta = _gia_confermata(
                request, sessione, ImportazioneCSV, "anagrafica:importazione_dettaglio"
            )
            if gia_fatta is not None:
                return gia_fatta
            messages.error(
                request,
                "L'anteprima è scaduta o non è più valida: ripeti il caricamento del file.",
            )
            return redirect("anagrafica:importazione_anteprima")

        risultato = parse_csv(io.StringIO(testo))
        piano = costruisci_piano(risultato)
        if not piano.valido:
            messages.error(request, "Il file non è più valido: ripeti il caricamento.")
            return redirect("anagrafica:importazione_anteprima")

        nome_file = sessione.get(_SESSION_NOME_FILE) or "ricercasoci.csv"
        file_originale = ContentFile(testo.encode("utf-8-sig"), name=nome_file)
        importazione = applica_piano(piano, file_originale=file_originale, utente=request.user)

        _chiudi_conferma(
            request, (_SESSION_TESTO, _SESSION_NOME_FILE, _SESSION_UTENTE_ID), importazione
        )

        messages.success(request, "Importazione completata.")
        return redirect(reverse("anagrafica:importazione_dettaglio", args=[importazione.pk]))


class ImportazioneCruscottoView(RuoloRequiredMixin, View):
    """Punto di ingresso unico ai due flussi di import (CSV BuonaStrada e PDF
    di autorizzazione, M3 del piano di sviluppo): stesso perimetro
    `RUOLI_IMPORT_ANAGRAFICA` per entrambi. I flussi restano backend separati
    (modelli e parser distinti, CLAUDE.md): qui si aggregano solo in Python i
    due elenchi per un riepilogo unico, non un `UNION` SQL."""

    ruoli_ammessi = RUOLI_IMPORT_ANAGRAFICA
    template_name = "anagrafica/importazione_cruscotto.html"

    def get(self, request):
        righe = [
            {
                "tipo": "CSV anagrafica",
                "importazione": importazione,
                "con_anomalie": bool(importazione.anomalie),
                "url_dettaglio": reverse(
                    "anagrafica:importazione_dettaglio", args=[importazione.pk]
                ),
            }
            for importazione in ImportazioneCSV.objects.select_related("utente")
        ] + [
            {
                "tipo": "Autorizzazioni PDF",
                "importazione": importazione,
                "con_anomalie": bool(importazione.anomalie),
                "url_dettaglio": reverse(
                    "anagrafica:importazione_autorizzazioni_dettaglio", args=[importazione.pk]
                ),
            }
            for importazione in ImportazioneAutorizzazioni.objects.select_related("utente")
        ]
        righe.sort(key=lambda riga: riga["importazione"].eseguita_il, reverse=True)
        return render(request, self.template_name, {"righe": righe})


class ImportazioneListaView(PercorsoMixin, RuoloRequiredMixin, ListView):
    percorso = (*_IMPORTA, ("Importazioni CSV BuonaStrada",))
    ruoli_ammessi = RUOLI_IMPORT_ANAGRAFICA
    template_name = "anagrafica/importazione_lista.html"
    context_object_name = "importazioni"
    paginate_by = 50

    def get_queryset(self):
        return ImportazioneCSV.objects.select_related("utente")


class ImportazioneDettaglioView(_PercorsoImportazioneMixin, RuoloRequiredMixin, View):
    modello = ImportazioneCSV
    titolo = "Importazione"
    ruoli_ammessi = RUOLI_IMPORT_ANAGRAFICA
    template_name = "anagrafica/importazione_dettaglio.html"

    def get(self, request, pk):
        importazione = get_object_or_404(ImportazioneCSV.objects.select_related("utente"), pk=pk)
        contesto = {
            "importazione": importazione,
            "conteggi": conteggi_leggibili(importazione.conteggi),
        }
        return render(request, self.template_name, contesto)


class ImportazioneReportCSVView(RuoloRequiredMixin, View):
    """Streaming del report generato al volo da ImportazioneCSV, mai un link
    diretto a `file.url` (nessuna `MEDIA_URL` pubblica per questi file)."""

    ruoli_ammessi = RUOLI_IMPORT_ANAGRAFICA

    def get(self, request, pk):
        importazione = get_object_or_404(ImportazioneCSV, pk=pk)
        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = (
            f'attachment; filename="importazione_{importazione.pk}_report.csv"'
        )
        writer = csv.writer(response, delimiter=";")
        writer.writerow(["Conteggio", "Valore"])
        writer.writerows(conteggi_leggibili(importazione.conteggi))
        writer.writerow([])
        writer.writerow(["Riga", "Livello", "Campo", "Dettaglio", "Codice socio"])
        for anomalia in importazione.anomalie:
            writer.writerow(
                [
                    anomalia.get("numero_riga"),
                    anomalia.get("livello"),
                    anomalia.get("campo"),
                    anomalia.get("dettaglio"),
                    anomalia.get("codice_socio"),
                ]
            )
        return response


# ── Import PDF di autorizzazione (§6.2, M3) ─────────────────────────────────

_SESSION_PDF_FILES = "anagrafica_import_pdf_files"
_SESSION_PDF_UTENTE_ID = "anagrafica_import_pdf_utente_id"


class ImportazioneAutorizzazioniAnteprimaView(PercorsoMixin, RuoloRequiredMixin, View):
    """L'anteprima non scrive nulla: i PDF/ZIP caricati si leggono solo in
    memoria e i bytes originali si tengono in sessione (DB-backed, base64) per
    la conferma, mai su disco (D-17)."""

    ruoli_ammessi = RUOLI_IMPORT_ANAGRAFICA
    template_name = "anagrafica/importazione_autorizzazioni_anteprima.html"
    percorso = (*_IMPORTA, ("Import PDF di autorizzazione",))

    def get(self, request):
        return render(request, self.template_name, {"form": ImportazioneAutorizzazioniForm()})

    def post(self, request):
        form = ImportazioneAutorizzazioniForm(request.POST, request.FILES)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form})

        file_caricati = [(f.name, f.read()) for f in form.cleaned_data["file"]]
        pdf_caricati, anomalie_estrazione = estrai_pdf_da_file_caricati(file_caricati)
        piano = costruisci_piano_autorizzazioni(pdf_caricati)
        piano.anomalie = anomalie_estrazione + piano.anomalie

        if not piano.valido:
            dettaglio = "; ".join(a.dettaglio for a in piano.anomalie) or "nessun PDF riconosciuto."
            form.add_error("file", f"Impossibile elaborare il caricamento: {dettaglio}")
            return render(request, self.template_name, {"form": form})

        request.session[_SESSION_PDF_FILES] = [
            {"nome": nome, "b64": base64.b64encode(contenuto).decode("ascii")}
            for nome, contenuto in file_caricati
        ]
        request.session[_SESSION_PDF_UTENTE_ID] = request.user.pk

        return render(request, self.template_name, {"piano": piano})


class ImportazioneAutorizzazioniConfermaView(RuoloRequiredMixin, View):
    """POST-only: rilegge i file dalla sessione e ricalcola il piano da zero
    (mai riusa quello dell'anteprima), poi applica."""

    ruoli_ammessi = RUOLI_IMPORT_ANAGRAFICA

    def post(self, request):
        with _una_conferma_alla_volta(request) as sessione:
            return self._conferma(request, sessione)

    def _conferma(self, request, sessione):
        file_sessione = sessione.get(_SESSION_PDF_FILES)
        utente_id = sessione.get(_SESSION_PDF_UTENTE_ID)
        if not file_sessione or utente_id != request.user.pk:
            gia_fatta = _gia_confermata(
                request,
                sessione,
                ImportazioneAutorizzazioni,
                "anagrafica:importazione_autorizzazioni_dettaglio",
            )
            if gia_fatta is not None:
                return gia_fatta
            messages.error(
                request,
                "L'anteprima è scaduta o non è più valida: ripeti il caricamento dei file.",
            )
            return redirect("anagrafica:importazione_autorizzazioni_anteprima")

        file_caricati = [(voce["nome"], base64.b64decode(voce["b64"])) for voce in file_sessione]
        pdf_caricati, anomalie_estrazione = estrai_pdf_da_file_caricati(file_caricati)
        piano = costruisci_piano_autorizzazioni(pdf_caricati)
        piano.anomalie = anomalie_estrazione + piano.anomalie

        if not piano.valido:
            messages.error(request, "Il caricamento non è più valido: ripeti l'operazione.")
            return redirect("anagrafica:importazione_autorizzazioni_anteprima")

        importazione = applica_piano_autorizzazioni(piano, utente=request.user)

        _chiudi_conferma(request, (_SESSION_PDF_FILES, _SESSION_PDF_UTENTE_ID), importazione)

        messages.success(request, "Importazione autorizzazioni completata.")
        return redirect(
            reverse("anagrafica:importazione_autorizzazioni_dettaglio", args=[importazione.pk])
        )


class ImportazioneAutorizzazioniListaView(PercorsoMixin, RuoloRequiredMixin, ListView):
    percorso = (*_IMPORTA, ("Importazioni PDF di autorizzazione",))
    ruoli_ammessi = RUOLI_IMPORT_ANAGRAFICA
    template_name = "anagrafica/importazione_autorizzazioni_lista.html"
    context_object_name = "importazioni"
    paginate_by = 50

    def get_queryset(self):
        return ImportazioneAutorizzazioni.objects.select_related("utente")


class ImportazioneAutorizzazioniDettaglioView(_PercorsoImportazioneMixin, RuoloRequiredMixin, View):
    modello = ImportazioneAutorizzazioni
    titolo = "Importazione autorizzazioni"
    ruoli_ammessi = RUOLI_IMPORT_ANAGRAFICA
    template_name = "anagrafica/importazione_autorizzazioni_dettaglio.html"

    def get(self, request, pk):
        importazione = get_object_or_404(
            ImportazioneAutorizzazioni.objects.select_related("utente").prefetch_related(
                "file_pdf"
            ),
            pk=pk,
        )
        contesto = {
            "importazione": importazione,
            "conteggi": conteggi_leggibili(importazione.conteggi),
        }
        return render(request, self.template_name, contesto)


class ImportazioneAutorizzazioniReportCSVView(RuoloRequiredMixin, View):
    """Streaming del report generato al volo, mai un link diretto a `file.url`."""

    ruoli_ammessi = RUOLI_IMPORT_ANAGRAFICA

    def get(self, request, pk):
        importazione = get_object_or_404(ImportazioneAutorizzazioni, pk=pk)
        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = (
            f'attachment; filename="importazione_autorizzazioni_{importazione.pk}_report.csv"'
        )
        writer = csv.writer(response, delimiter=";")
        writer.writerow(["Conteggio", "Valore"])
        writer.writerows(conteggi_leggibili(importazione.conteggi))
        writer.writerow([])
        writer.writerow(["Riga", "Livello", "Campo", "Dettaglio", "Codice socio"])
        for anomalia in importazione.anomalie:
            writer.writerow(
                [
                    anomalia.get("numero_riga"),
                    anomalia.get("livello"),
                    anomalia.get("campo"),
                    anomalia.get("dettaglio"),
                    anomalia.get("codice_socio"),
                ]
            )
        return response


# ── Assegnazione manuale degli incarichi (M3b) ──────────────────────────────


class RicercaCapoView(PercorsoMixin, RuoloRequiredMixin, View):
    """Ricerca per codice socio esatto (D-34): riservata a chi ha perimetro
    di Zona. Deciso con l'utente: D-32 vale alla lettera, un account di
    gruppo (CG) non cerca capi censiti altrove."""

    ruoli_ammessi = RUOLI_RICERCA_CAPO
    template_name = "anagrafica/ricerca_capo.html"
    percorso = (*_VISUALIZZA, ("Cerca capo in servizio esterno al gruppo",))

    def get(self, request):
        form = RicercaCapoForm(request.GET or None)
        trovato = None
        cercato = False
        if form.is_valid():
            cercato = True
            trovato = cerca_capo_per_codice_socio(
                form.cleaned_data["codice_socio"], anno_scout=anno_scout_corrente()
            )
        contesto = {"form": form, "trovato": trovato, "cercato": cercato}
        contesto.update(permessi_visualizza_anagrafica(request.user))
        return render(request, self.template_name, contesto)


LIMITE_RISULTATI_AUTOCOMPLETE = 15
MINIMO_CARATTERI_AUTOCOMPLETE = 2


class RicercaSociAutocompleteView(RuoloRequiredMixin, View):
    """Autocompletamento per l'assegnazione incarico (M7): endpoint
    **esplicitamente diverso** da `RicercaCapoView`/`cerca_capo_per_codice_socio`
    (D-34, riservato a ricerca per codice socio esatto, nessun elenco
    sfogliabile, nessuna ricerca per cognome). Qui, per decisione dell'utente,
    la ricerca per nome/cognome/gruppo/codice socio **copre tutti i gruppi**
    (non solo `gruppi_visibili`), ma la risposta contiene solo nome, cognome e
    gruppo di censimento — mai altri dati. Non riusare questo endpoint per il
    flusso di ricerca capo censito altrove: sono due regole di perimetro
    diverse e vanno tenute isolate."""

    ruoli_ammessi = RUOLI_ASSEGNAZIONE_INCARICHI

    def get(self, request):
        query = request.GET.get("q", "").strip()
        if len(query) < MINIMO_CARATTERI_AUTOCOMPLETE:
            return JsonResponse({"risultati": []})

        censimenti = (
            CensimentoCapo.objects.filter(anno_scout=anno_scout_corrente(), capo__attivo=True)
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
                # Non un dato riservato al pari del nome (D-34 vieta solo
                # recapiti/dati anagrafici): serve al client per precompilare
                # gruppo_servizio col gruppo di censimento del capo scelto.
                "gruppo_codice": c.gruppo_id,
            }
            for c in censimenti
        ]
        return JsonResponse({"risultati": risultati})


def _capo_visibile(utente, codice_socio: str) -> Capo | None:
    """Per il percorso: compare anche nelle pagine di errore, quindi il nome si
    scrive solo di un capo nel perimetro di chi guarda."""
    if not codice_socio:
        return None
    censimento = (
        capi_visibili(utente, anno_scout_corrente())
        .filter(capo_id=codice_socio)
        .select_related("capo")
        .first()
    )
    return censimento.capo if censimento else None


def _passi_gruppo(utente, codice: str) -> list[dict]:
    """Dal gruppo ai suoi incarichi, con i soli link che `utente` può aprire."""
    gruppo = Gruppo.objects.filter(pk=codice).first()
    if gruppo is None:
        return []
    ruoli = ruoli_effettivi(utente)
    if any(r.tipo in RUOLI_GESTIONE_GRUPPI for r in ruoli):
        passi = [
            passo("Gruppi", "organizzazione:gruppo_lista"),
            passo(gruppo.nome, "organizzazione:gruppo_gestione", gruppo.codice),
        ]
    elif any(r.gruppo and r.gruppo.codice == gruppo.codice for r in ruoli):
        passi = [passo("Il mio gruppo", "organizzazione:gruppo_gestione", gruppo.codice)]
    else:
        return []
    return [*passi, passo("Incarichi", "anagrafica:gruppo_incarichi", gruppo.codice)]


class AssegnaIncaricoView(BreadcrumbExtraMixin, RuoloRequiredMixin, View):
    """Punto di ingresso unico dopo M6: non più una voce di menu di primo
    livello, ma raggiungibile dalla subview incarichi di "Gestione gruppo"
    (`?gruppo=<codice>`, precompila `gruppo_servizio`) o dalla ricerca capo
    (`?codice_socio=<codice>`, D-34). `assegna_incarico_manuale` non cambia:
    qui cambiano solo punto di ingresso e valore iniziale."""

    ruoli_ammessi = RUOLI_ASSEGNAZIONE_INCARICHI
    template_name = "anagrafica/assegna_incarico.html"

    @classmethod
    def breadcrumb_extra(cls, request):
        """Il passo precedente è la pagina da cui si arriva: «Senza incarichi»
        passa capo e gruppo, il gruppo solo il gruppo, le altre solo il capo."""
        codice_socio = request.GET.get("codice_socio", "")
        gruppo = request.GET.get("gruppo", "")
        passi: list[dict] = []
        if codice_socio and gruppo:
            if any(r.tipo in cls.ruoli_ammessi for r in ruoli_effettivi(request.user)):
                passi = [passo("Senza incarichi", "anagrafica:senza_incarichi")]
        elif gruppo:
            passi = _passi_gruppo(request.user, gruppo)
        elif capo := _capo_visibile(request.user, codice_socio):
            passi = [passo(f"Incarichi di {capo}", "anagrafica:capo_incarichi", capo.pk)]
        return [passo(*_ANAGRAFICA), *passi, passo("Assegna incarico manuale")]

    def get(self, request):
        anno = anno_scout_corrente()
        codice_socio = request.GET.get("codice_socio", "")
        gruppi = gruppi_visibili(request.user, anno)
        initial = {"codice_socio": codice_socio, "anno_scout": anno}
        gruppo_servizio = request.GET.get("gruppo", "")
        if gruppo_servizio:
            initial["gruppo_servizio"] = gruppo_servizio
        form = IncaricoManualeForm(initial=initial, gruppi_queryset=gruppi)
        return render(request, self.template_name, {"form": form})

    def post(self, request):
        anno = anno_scout_corrente()
        gruppi = gruppi_visibili(request.user, anno)
        form = IncaricoManualeForm(request.POST, gruppi_queryset=gruppi)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form})

        dati = form.cleaned_data
        try:
            incarico = assegna_incarico_manuale(
                utente=request.user,
                codice_socio=dati["codice_socio"],
                anno_scout=dati["anno_scout"],
                gruppo_servizio=dati["gruppo_servizio"],
                codice_unita=dati["codice_unita"],
                nome_unita=dati["nome_unita"],
                branca=dati["branca"],
                genere_unita=dati["genere_unita"],
                funzione=dati["funzione"],
                livello_foca=dati["livello_foca"],
            )
        except (PermissionDenied, ValidationError) as exc:
            form.add_error(None, messaggio_utente(exc))
            return render(request, self.template_name, {"form": form})

        messages.success(request, "Incarico assegnato.")
        return redirect("anagrafica:capo_incarichi", codice_socio=incarico.capo_id)


class CessaIncaricoView(RuoloRequiredMixin, View):
    ruoli_ammessi = RUOLI_ASSEGNAZIONE_INCARICHI

    def post(self, request, pk):
        incarico = get_object_or_404(IncaricoUnita, pk=pk)
        try:
            cessa_incarico_manuale(utente=request.user, incarico=incarico)
        except (PermissionDenied, ValidationError) as exc:
            messages.error(request, messaggio_utente(exc))
        else:
            messages.success(request, "Incarico cessato.")
        return redirect("anagrafica:gruppo_incarichi", codice=incarico.gruppo_servizio_id)


class CapoIncarichiView(BreadcrumbExtraMixin, RuoloRequiredMixin, View):
    """Elenco degli incarichi (attivi e cessati) di un capo per l'anno
    corrente: punto di atterraggio dopo l'assegnazione. Solo per i capi nel
    perimetro dell'utente (`capi_visibili()`): il codice socio è nell'indirizzo."""

    ruoli_ammessi = RUOLI_ASSEGNAZIONE_INCARICHI
    template_name = "anagrafica/capo_incarichi.html"

    @classmethod
    def breadcrumb_extra(cls, request):
        capo = _capo_visibile(request.user, request.resolver_match.kwargs.get("codice_socio", ""))
        return [passo(*_ANAGRAFICA), passo(f"Incarichi di {capo}" if capo else "Incarichi")]

    def get(self, request, codice_socio):
        anno = anno_scout_corrente()
        censimento = get_object_or_404(
            capi_visibili(request.user, anno).select_related("capo"), capo_id=codice_socio
        )
        incarichi = (
            IncaricoUnita.objects.filter(capo_id=codice_socio, anno_scout=anno)
            .select_related("gruppo_servizio")
            .order_by("-cessato_il", "codice_unita")
        )
        return render(
            request,
            self.template_name,
            {
                "capo": censimento.capo,
                "anno_scout": anno,
                "incarichi": incarichi,
                "cessabili": incarichi_cessabili(request.user, incarichi),
                "esterni": IncaricoEsterno.objects.in_vigore(anno).filter(capo_id=codice_socio),
            },
        )


class GruppoIncarichiView(BreadcrumbExtraMixin, LoginRequiredMixin, View):
    """Subview di "Gestione gruppo" (D-35, M5.4): vive in `apps.anagrafica`,
    non in `apps.organizzazione`, perché quest'ultima non deve importare
    logica/modelli da `apps.anagrafica` (organizzazione è la base della
    catena di dipendenze) — qui è il verso opposto, già in uso altrove in
    questo modulo. Stesso perimetro di `GruppoGestioneView`: chi gestisce i
    dati del gruppo vede anche i suoi incarichi."""

    template_name = "anagrafica/gruppo_incarichi.html"

    @classmethod
    def breadcrumb_extra(cls, request):
        codice = request.resolver_match.kwargs.get("codice")
        gruppo = Gruppo.objects.filter(pk=codice).first()
        return [
            {"label": "Gruppi"},
            {"label": gruppo.nome if gruppo else codice},
            {"label": "Incarichi"},
        ]

    def get(self, request, codice):
        gruppo = get_object_or_404(Gruppo, pk=codice)
        verifica_ruolo_gestione_dati_gruppo(request.user, gruppo)

        storico = request.GET.get("storico") == "1"
        incarichi = IncaricoUnita.objects.filter(gruppo_servizio=gruppo).select_related("capo")
        if not storico:
            incarichi = incarichi.filter(cessato_il__isnull=True, capo__attivo=True)
        incarichi = incarichi.order_by("-anno_scout", "capo_id", "codice_unita")

        return render(
            request,
            self.template_name,
            {
                "gruppo": gruppo,
                "incarichi": incarichi,
                "storico": storico,
                "cessabili": incarichi_cessabili(request.user, incarichi),
            },
        )


class SenzaIncarichiView(RuoloRequiredMixin, View):
    """Capi attivi che l'ultima autorizzazione del gruppo non elenca (D-75): il
    capogruppo vede i suoi, RdZ, Segreteria e amministratori tutta la Zona."""

    ruoli_ammessi = RUOLI_ASSEGNAZIONE_INCARICHI
    template_name = "anagrafica/senza_incarichi.html"

    def get(self, request):
        censimenti = list(capi_senza_incarichi(request.user))
        da_confermare = incarichi_esterni.da_confermare([c.capo_id for c in censimenti])
        return render(
            request,
            self.template_name,
            {
                "righe": [(c, da_confermare.get(c.capo_id, [])) for c in censimenti],
                "esterni": incarichi_esterni.elenco(request.user),
                "etichetta_anno": _etichetta_anno(anno_scout_corrente()),
            },
        )


def _etichetta_anno(anno: int) -> str:
    return f"{anno - 1}/{anno}"


class IncaricoEsternoView(BreadcrumbExtraMixin, RuoloRequiredMixin, View):
    """Servizio in un gruppo di un'altra zona o regione (D-78)."""

    ruoli_ammessi = RUOLI_ASSEGNAZIONE_INCARICHI
    template_name = "anagrafica/incarico_esterno.html"

    @classmethod
    def breadcrumb_extra(cls, request):
        return [
            {"label": "Senza incarichi", "url": reverse("anagrafica:senza_incarichi")},
            {"label": "Incarico esterno"},
        ]

    def _pagina(self, request, capo, form):
        contesto = {
            "capo": capo,
            "form": form,
            "etichetta_anno": _etichetta_anno(anno_scout_corrente()),
        }
        return render(request, self.template_name, contesto)

    def _capo(self, codice_socio) -> Capo:
        assert isinstance(self.request.user, Utente)
        capo = incarichi_esterni.capo_gestibile(self.request.user, codice_socio)
        if capo is None:
            raise Http404
        return capo

    def get(self, request, codice_socio):
        return self._pagina(request, self._capo(codice_socio), IncaricoEsternoForm())

    def post(self, request, codice_socio):
        capo = self._capo(codice_socio)
        form = IncaricoEsternoForm(request.POST)
        if form.is_valid():
            try:
                incarichi_esterni.registra(request.user, capo.pk, **form.cleaned_data)
            except (PermissionDenied, ValidationError) as exc:
                for campo, testo in (
                    messaggi_per_campo(exc) or {"": messaggio_utente(exc)}
                ).items():
                    form.add_error(campo if campo in form.fields else None, testo)
            else:
                messages.success(request, f"Incarico esterno di {capo} registrato.")
                return redirect("anagrafica:senza_incarichi")
        return self._pagina(request, capo, form)


class IncaricoEsternoConfermaView(RuoloRequiredMixin, View):
    ruoli_ammessi = RUOLI_ASSEGNAZIONE_INCARICHI
    http_method_names = ["post"]

    def post(self, request, codice_socio):
        try:
            incarichi_esterni.conferma_anno(request.user, codice_socio)
        except (PermissionDenied, ValidationError) as exc:
            messages.error(request, messaggio_utente(exc))
        else:
            messages.success(request, "Incarico esterno confermato per quest'anno.")
        return redirect("anagrafica:senza_incarichi")


class IncaricoEsternoChiudiView(RuoloRequiredMixin, View):
    ruoli_ammessi = RUOLI_ASSEGNAZIONE_INCARICHI
    http_method_names = ["post"]

    def post(self, request, pk):
        incarico = get_object_or_404(IncaricoEsterno, pk=pk)
        try:
            incarichi_esterni.chiudi(request.user, incarico)
        except (PermissionDenied, ValidationError) as exc:
            messages.error(request, messaggio_utente(exc))
        else:
            messages.success(request, "Incarico esterno chiuso.")
        return redirect("anagrafica:senza_incarichi")


class ArchivioCapiView(RuoloRequiredMixin, ListView):
    """Capi disattivati (D-22, D-75): l'unica pagina che li mostra ancora."""

    ruoli_ammessi = RUOLI_IMPORT_ANAGRAFICA
    template_name = "anagrafica/archivio.html"
    context_object_name = "capi"
    paginate_by = 50

    def get_queryset(self):
        ultimo = CensimentoCapo.objects.filter(capo=OuterRef("pk")).order_by("-anno_scout")
        capi = Capo.objects.filter(attivo=False).annotate(
            ultimo_gruppo=Subquery(ultimo.values("gruppo__nome")[:1]),
            ultimo_anno=Subquery(ultimo.values("anno_scout")[:1]),
        )
        testo = self.request.GET.get("q", "").strip()
        if testo:
            capi = capi.filter(
                Q(nome__icontains=testo)
                | Q(cognome__icontains=testo)
                | Q(codice_socio__icontains=testo)
                | Q(ultimo_gruppo__icontains=testo)
            )
        return capi.order_by("cognome", "nome")

    def get_context_data(self, **kwargs):
        return super().get_context_data(q=self.request.GET.get("q", "").strip(), **kwargs)


# ── Export anagrafica (M8, D-23) ────────────────────────────────────────────


def _filtri_da_dati(dati: dict) -> FiltriEsportazione:
    return FiltriEsportazione(
        anno_scout=dati["anno_scout"],
        gruppo=dati["gruppo"],
        unita=dati["unita"],
        branca=dati["branca"],
        funzione=dati["funzione"],
        livello_foca=dati["livello_foca"],
        raggruppamento=dati["raggruppamento"],
        profilo_colonne=dati["profilo_colonne"],
    )


def _scelte_form_esportazione(utente) -> dict:
    """Valori attivi (gruppo) o presenti nelle anagrafiche (unità, livello
    Fo.Ca.) per popolare le select di EsportazioneAnagraficaForm, invece di
    lasciarli come campi di testo libero."""
    gruppi = gruppi_visibili(utente, anno_scout_corrente())
    nomi_unita: dict[str, str] = {}
    for codice, nome in (
        IncaricoUnita.objects.exclude(codice_unita="")
        .values_list("codice_unita", "nome_unita")
        .distinct()
        .order_by("codice_unita")
    ):
        nomi_unita.setdefault(codice, nome)
    livelli_foca = (
        CensimentoCapo.objects.exclude(livello_foca__isnull=True)
        .values_list("livello_foca", flat=True)
        .distinct()
        .order_by("livello_foca")
    )
    return {
        "gruppi_choices": [(g.codice, f"{g.nome} ({g.codice})") for g in gruppi.order_by("nome")],
        "unita_choices": [
            (codice, etichetta_unita(codice, nome)) for codice, nome in sorted(nomi_unita.items())
        ],
        "livello_foca_choices": [(str(livello), str(livello)) for livello in livelli_foca],
    }


class EsportazioneAnagraficaView(RuoloRequiredMixin, View):
    """D-23: la ricerca (GET, senza effetti collaterali, bookmarkabile) mostra
    l'elenco dei capi che rispettano i filtri come tabella; l'esportazione
    vera e propria (POST, tracciata in EsportazioneAnagrafica) genera e
    scarica subito il file con **gli stessi filtri** già mostrati in
    tabella — mai una ricerca separata da quella che poi si esporta.

    Perimetro d'accesso alla view (M4, "Visualizza anagrafica") allargato
    all'unione delle tre schede (`RUOLI_VISUALIZZA_ANAGRAFICA`): il perimetro
    specifico della scheda di ricerca/export (`RUOLI_EXPORT_ANAGRAFICA`)
    resta verificato esplicitamente in `get`/`post`, non solo nel template."""

    ruoli_ammessi = RUOLI_VISUALIZZA_ANAGRAFICA
    template_name = "anagrafica/esportazione_form.html"

    def get(self, request):
        contesto = permessi_visualizza_anagrafica(request.user)
        if not contesto["puo_esportare"]:
            return render(request, self.template_name, contesto)

        form = EsportazioneAnagraficaForm(
            request.GET or None,
            initial={"anno_scout": anno_scout_corrente()},
            **_scelte_form_esportazione(request.user),
        )
        contesto["form"] = form
        if request.GET and form.is_valid():
            filtri = _filtri_da_dati(form.cleaned_data)
            try:
                righe = genera_righe_esportazione(request.user, filtri)
            except PermissionDenied as exc:
                form.add_error("gruppo", messaggio_utente(exc))
            else:
                contesto["intestazioni"], contesto["righe_tabella"] = tabella_per_capo(
                    righe, filtri
                )
                contesto["numero_capi"] = len({r.codice_socio for r in righe})
        return render(request, self.template_name, contesto)

    def post(self, request):
        permessi = permessi_visualizza_anagrafica(request.user)
        if not permessi["puo_esportare"]:
            raise PermissionDenied("Non hai il permesso di esportare l'anagrafica.")

        form = EsportazioneAnagraficaForm(request.POST, **_scelte_form_esportazione(request.user))
        if not form.is_valid():
            contesto = {**permessi, "form": form}
            return render(request, self.template_name, contesto)

        dati = form.cleaned_data
        formato = dati.get("formato") or "csv"
        filtri = _filtri_da_dati(dati)
        try:
            righe = genera_righe_esportazione(request.user, filtri)
        except PermissionDenied as exc:
            form.add_error("gruppo", messaggio_utente(exc))
            return render(request, self.template_name, {**permessi, "form": form})

        EsportazioneAnagrafica.objects.create(
            utente=request.user,
            anno_scout=filtri.anno_scout,
            filtri={
                "gruppo": filtri.gruppo,
                "unita": filtri.unita,
                "branca": filtri.branca,
                "funzione": filtri.funzione,
                "livello_foca": filtri.livello_foca,
                "raggruppamento": filtri.raggruppamento,
                "formato": formato,
            },
            profilo_colonne=filtri.profilo_colonne,
            numero_righe=len(righe),
            numero_capi=len({r.codice_socio for r in righe}),
        )

        colonne = colonne_per_profilo(filtri.profilo_colonne)
        if formato == "xlsx":
            return _esportazione_xlsx(righe, colonne, filtri.raggruppamento, filtri.anno_scout)
        return _esportazione_csv(righe, colonne, filtri.raggruppamento, filtri.anno_scout)


class EsportazioneAnagraficaListaView(PercorsoMixin, RuoloRequiredMixin, ListView):
    """Registro delle esportazioni, visibile solo ad ADMIN (D-23)."""

    ruoli_ammessi = RUOLI_VISUALIZZAZIONE_ESPORTAZIONI
    template_name = "anagrafica/esportazione_lista.html"
    percorso = (*_VISUALIZZA, ("Registro esportazioni anagrafica",))
    context_object_name = "esportazioni"
    paginate_by = 50

    def get_queryset(self):
        return EsportazioneAnagrafica.objects.select_related("utente")

    def get_context_data(self, **kwargs):
        contesto = super().get_context_data(**kwargs)
        contesto.update(permessi_visualizza_anagrafica(self.request.user))
        return contesto


def _righe_colonne(righe: list[RigaEsportazione], colonne) -> list[list]:
    return [[getter(riga) for _, getter in colonne] for riga in righe]


def _esportazione_csv(righe, colonne, raggruppamento: str, anno_scout: int) -> HttpResponse:
    righe_ordinate = ordina_per_raggruppamento(righe, raggruppamento)
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = f'attachment; filename="anagrafica_{anno_scout}.csv"'
    response.write("\ufeff")
    writer = csv.writer(response, delimiter=";")
    writer.writerow([etichetta for etichetta, _ in colonne])
    for valori in _righe_colonne(righe_ordinate, colonne):
        writer.writerow(valori)
    return response


def _nome_foglio(etichetta: str) -> str:
    # Excel: massimo 31 caratteri, niente : \ / ? * [ ]
    pulito = re.sub(r"[:\\/?*\[\]]", "", etichetta).strip()
    return (pulito or "Capi")[:31]


def _esportazione_xlsx(righe, colonne, raggruppamento: str, anno_scout: int) -> HttpResponse:
    gruppi = raggruppa_righe(righe, raggruppamento)
    cartella = Workbook()
    cartella.remove(cartella.active)
    for etichetta, righe_gruppo in gruppi.items():
        foglio = cartella.create_sheet(_nome_foglio(etichetta))
        foglio.append([intestazione for intestazione, _ in colonne])
        for valori in _righe_colonne(righe_gruppo, colonne):
            foglio.append(valori)
    buffer = io.BytesIO()
    cartella.save(buffer)
    response = HttpResponse(
        buffer.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = f'attachment; filename="anagrafica_{anno_scout}.xlsx"'
    return response
