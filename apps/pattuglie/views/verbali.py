from __future__ import annotations

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views import View

from apps.core.messaggi import messaggio_utente

from .. import avvisi_email, documenti, riunioni, verbali
from ..forms import VerbaleForm, righe
from ..models import (
    AllegatoVerbale,
    Appuntamento,
    ModelloDocumento,
    Organo,
    TipoDocumento,
    TipoOrgano,
    Verbale,
)
from ..permessi import gestisce_tutto, puo_gestire
from .comuni import AccedeAlModuloMixin
from .riunioni import SuAppuntamentoMixin


def risposta_documento(word: bytes, formato: str, nome: str) -> HttpResponse:
    """`nome` senza estensione. Solleva `PdfNonDisponibile`."""
    if formato == "pdf":
        contenuto, tipo, estensione = documenti.in_pdf(word), documenti.TIPO_PDF, "pdf"
    else:
        contenuto, tipo, estensione = word, documenti.TIPO_WORD, "docx"
    risposta = HttpResponse(contenuto, content_type=tipo)
    risposta["Content-Disposition"] = f'attachment; filename="{nome}.{estensione}"'
    return risposta


AVVISO_PDF = "Non riesco a preparare il PDF in questo momento: scarica il documento Word."


class VerbaleScriviView(SuAppuntamentoMixin, View):
    titolo_breadcrumb = "Verbale"

    def _riunione(self, pk) -> Appuntamento:
        riunione = self.appuntamento(pk)
        if not puo_gestire(self.utente, riunione.organo):
            raise PermissionDenied
        return riunione

    def _pagina(self, request, riunione, form):
        return render(request, "pattuglie/verbale_form.html", {"form": form, "a": riunione})

    def get(self, request, pk):
        riunione = self._riunione(pk)
        verbale = verbali.verbale_della(riunione)
        if not riunione.svolta or (verbale and verbale.pubblicato):
            return redirect("pattuglie:appuntamento", pk=pk)
        if verbale is not None:
            iniziali = {
                campo: getattr(verbale, campo)
                for campo in ("ora_apertura", "ora_chiusura", "premessa", "varie_ed_eventuali")
            }
        else:
            iniziali = {
                "ora_apertura": timezone.localtime(riunione.inizio).time(),
                "ora_chiusura": timezone.localtime(riunione.fine).time(),
            }
        form = VerbaleForm(initial=iniziali, punti=riunione.punti.all())
        return self._pagina(request, riunione, form)

    def post(self, request, pk):
        riunione = self._riunione(pk)
        form = VerbaleForm(request.POST, punti=riunione.punti.all())
        if not form.is_valid():
            return self._pagina(request, riunione, form)
        try:
            verbali.salva_bozza(self.utente, riunione, form.testi(), **form.valori())
        except ValidationError as exc:
            form.add_error(None, messaggio_utente(exc))
            return self._pagina(request, riunione, form)
        messages.success(request, "Bozza salvata.")
        return redirect("pattuglie:appuntamento", pk=pk)


class SuVerbaleMixin(SuAppuntamentoMixin):
    def verbale(self, pk) -> Verbale:
        verbale = verbali.verbale_della(self.appuntamento(pk))
        if verbale is None or not verbali.puo_vedere_verbale(self.utente, verbale):
            raise Http404
        return verbale

    def esegui_sul_verbale(self, request, pk, azione, messaggio: str):
        verbale = self.verbale(pk)
        return self.esegui(request, pk, lambda _: azione(verbale), messaggio)


class VerbalePubblicaView(SuVerbaleMixin, View):
    def post(self, request, pk):
        ai_componenti = "ai_componenti" in request.POST
        ai_capigruppo = "ai_capigruppo" in request.POST
        avvisa = ai_componenti or ai_capigruppo

        @transaction.atomic
        def pubblica(verbale: Verbale) -> None:
            if avvisa:
                avvisi_email.verifica_invio_verbale()
            verbali.pubblica(request, verbale)
            if avvisa:
                avvisi_email.invia_verbale(
                    self.utente,
                    verbale,
                    ai_componenti=ai_componenti,
                    ai_capigruppo=ai_capigruppo,
                )

        return self.esegui_sul_verbale(
            request,
            pk,
            pubblica,
            (
                "Verbale pubblicato: le email arrivano nei prossimi minuti."
                if avvisa
                else "Verbale pubblicato."
            ),
        )


class VerbaleInBozzaView(SuVerbaleMixin, View):
    def post(self, request, pk):
        return self.esegui_sul_verbale(
            request,
            pk,
            lambda v: verbali.riporta_in_bozza(request, v),
            "Il verbale è di nuovo in bozza: ora lo vede solo chi gestisce.",
        )


class VerbaleScaricaView(SuVerbaleMixin, View):
    def get(self, request, pk, formato):
        verbale = self.verbale(pk)
        nome = documenti.nome_file(verbale.appuntamento, "verbale")
        if not verbale.pubblicato:
            nome = f"bozza-{nome}"
        try:
            return risposta_documento(documenti.verbale_word(verbale), formato, nome)
        except documenti.PdfNonDisponibile:
            messages.error(request, AVVISO_PDF)
            return redirect("pattuglie:appuntamento", pk=pk)


class ConvocazioneScaricaView(SuAppuntamentoMixin, View):
    def get(self, request, pk, formato):
        riunione = self.appuntamento(pk)
        if not riunione.e_riunione or not documenti.ha_convocazione(riunione.organo):
            raise Http404
        nome = documenti.nome_file(riunione, "convocazione")
        try:
            return risposta_documento(documenti.convocazione_word(riunione), formato, nome)
        except documenti.PdfNonDisponibile:
            messages.error(request, AVVISO_PDF)
            return redirect("pattuglie:appuntamento", pk=pk)


class AllegatoAggiungiView(SuVerbaleMixin, View):
    def post(self, request, pk):
        file = request.FILES.get("file")
        if file is None:
            messages.error(request, "Scegli un file da allegare.")
            return redirect("pattuglie:appuntamento", pk=pk)
        return self.esegui_sul_verbale(
            request, pk, lambda v: verbali.allega(self.utente, v, file), "File allegato."
        )


class AllegatoView(SuVerbaleMixin, View):
    """Scarica (GET) o toglie (POST) un allegato."""

    def _allegato(self, pk, allegato_pk) -> AllegatoVerbale:
        return get_object_or_404(self.verbale(pk).allegati, pk=allegato_pk)

    def get(self, request, pk, allegato_pk):
        allegato = self._allegato(pk, allegato_pk)
        return FileResponse(allegato.file.open("rb"), as_attachment=True, filename=allegato.nome)

    def post(self, request, pk, allegato_pk):
        allegato = self._allegato(pk, allegato_pk)
        return self.esegui(
            request,
            pk,
            lambda _: verbali.togli_allegato(self.utente, allegato),
            "Allegato eliminato.",
        )


# --- Modelli dei documenti --------------------------------------------------


class ModelliMixin(AccedeAlModuloMixin):
    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and not gestisce_tutto(request.user):
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)


class ModelliView(ModelliMixin, View):
    """Modelli Word e punti predefiniti dell'ordine del giorno."""

    titolo_breadcrumb = "Modelli dei documenti"

    def get(self, request):
        ultimi: dict[str, ModelloDocumento] = {}
        for modello in ModelloDocumento.objects.select_related("caricato_da"):
            ultimi.setdefault(modello.tipo, modello)
        return render(
            request,
            "pattuglie/modelli.html",
            {
                "modelli": [
                    {
                        "tipo": tipo,
                        "nome": nome,
                        "caricato": ultimi.get(tipo),
                        "segnaposto": [
                            (s, spiegazione, s in documenti.OBBLIGATORI[tipo])
                            for s, spiegazione in documenti.SEGNAPOSTO[tipo].items()
                        ],
                    }
                    for tipo, nome in TipoDocumento.choices
                ],
                "punti": [
                    (organo, "\n".join(riunioni.punti_predefiniti(organo)))
                    for organo in Organo.objects.filter(
                        tipo__in=[TipoOrgano.CONSIGLIO, TipoOrgano.COMITATO]
                    ).order_by("-tipo")
                ],
            },
        )

    def post(self, request):
        """Salva i punti predefiniti di Consiglio o Comitato."""
        organo = get_object_or_404(Organo, tipo=request.POST.get("tipo", ""))
        try:
            riunioni.salva_punti_predefiniti(
                self.utente, organo.tipo, righe(request.POST.get("punti", ""))
            )
        except ValidationError as exc:
            messages.error(request, messaggio_utente(exc))
        else:
            messages.success(request, f"Punti salvati: {organo.nome}.")
        return redirect("pattuglie:modelli")


class ModelloView(ModelliMixin, View):
    """Scarica il modello (`word`), quello di partenza (`fornito`) o un'anteprima
    con dati di esempio (`anteprima`); in POST lo sostituisce."""

    def _tipo(self, tipo: str) -> str:
        if tipo not in TipoDocumento.values:
            raise Http404
        return tipo

    def get(self, request, tipo, azione):
        tipo = self._tipo(tipo)
        nome = tipo.lower().replace("_", "-")
        if azione == "anteprima":
            try:
                return risposta_documento(documenti.anteprima(tipo), "pdf", f"anteprima-{nome}")
            except documenti.PdfNonDisponibile:
                return risposta_documento(documenti.anteprima(tipo), "word", f"anteprima-{nome}")
        contenuto = (
            documenti.modello_corrente(tipo)
            if azione == "word"
            else documenti.modello_fornito(tipo)
        )
        return risposta_documento(contenuto, "word", f"modello-{nome}")

    def post(self, request, tipo, azione):
        tipo = self._tipo(tipo)
        file = request.FILES.get("file")
        if file is None:
            messages.error(request, "Scegli il file del modello.")
        elif (file.size or 0) > documenti.DIMENSIONE_MASSIMA:
            messages.error(request, "Il file supera i 5 MB.")
        else:
            try:
                documenti.salva_modello(self.utente, tipo, file.read())
            except ValidationError as exc:
                messages.error(request, messaggio_utente(exc))
            else:
                messages.success(request, "Modello aggiornato: guarda l'anteprima.")
        return redirect("pattuglie:modelli")
