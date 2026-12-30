"""Pagina «Tirocinanti» (D-76): regole, permessi e perimetro stanno tutti in
`tirocinio.py`."""

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.exceptions import ValidationError
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views import View

from apps.accounts.models import Utente
from apps.core.messaggi import messaggio_utente

from . import tirocinio
from .foca import SCELTE_LIVELLO_FOCA, etichetta_livello
from .forms import (
    AnnullaDecisioneForm,
    CompletamentoTirocinioForm,
    EsportaTirocinantiForm,
    LivelloFocaForm,
)
from .tirocinio import Sezione


class VedeTirocinantiMixin(LoginRequiredMixin, UserPassesTestMixin):
    request: HttpRequest

    def test_func(self) -> bool:
        assert isinstance(self.request.user, Utente)
        return tirocinio.puo_vedere(self.request.user)


class TirocinantiView(VedeTirocinantiMixin, View):
    def get(self, request):
        elenco = tirocinio.elenco(request.user)
        livello = etichetta_livello(tirocinio.LIVELLO_TIROCINANTE)
        anno = elenco.etichetta_anno
        sezioni = [
            (
                Sezione.TIROCINANTI,
                f"Capi a livello {livello} entrati in Comunità Capi nel {elenco.anno} o dopo, "
                f"confermati ancora in tirocinio per il {anno}, oppure nuovi e confermati a mano. "
                "L'anno di ingresso dei capi nuovi viene dall'autorizzazione.",
            ),
            (
                Sezione.POTENZIALI,
                f"Capi a livello {livello} entrati in Comunità Capi prima del {elenco.anno}, o "
                "senza un anno di ingresso valido: va deciso se sono ancora in tirocinio.",
            ),
            (
                Sezione.DA_VERIFICARE,
                "Capi presenti nell'autorizzazione ma non ancora nella ricerca soci, senza "
                f"livello, senza anno di ingresso o entrati prima del {elenco.anno}: il livello "
                f"{livello} va confermato o corretto.",
            ),
            (
                Sezione.COMPLETATI,
                "Capi che hanno completato il tirocinio, qualunque sia il livello Fo.Ca. in "
                "anagrafica.",
            ),
        ]
        return render(
            request,
            "anagrafica/tirocinanti.html",
            {
                "etichetta_anno": anno,
                "sezioni": [(s, frase, elenco.della_sezione(s)) for s, frase in sezioni],
                "ancora_correggibili": elenco.ancora_correggibili,
                "puo_decidere": elenco.perimetro.decide,
                "livelli": SCELTE_LIVELLO_FOCA,
                "oggi": timezone.localdate(),
            },
        )


class _AzioneView(VedeTirocinantiMixin, View):
    http_method_names = ["post"]
    messaggio: str

    def esegui(self, request, codice_socio: str) -> None:
        raise NotImplementedError

    def post(self, request, codice_socio):
        try:
            self.esegui(request, codice_socio)
        except ValidationError as exc:
            messages.error(request, messaggio_utente(exc))
        else:
            messages.success(request, self.messaggio)
        return redirect("anagrafica:tirocinanti")


class TirocinioCompletatoView(_AzioneView):
    messaggio = "Tirocinio segnato come completato."

    def esegui(self, request, codice_socio):
        form = CompletamentoTirocinioForm(request.POST)
        form.is_valid()
        # Una data mancante o scritta male la rifiuta il service layer, dopo i permessi.
        tirocinio.segna_completato(
            request.user, codice_socio, form.cleaned_data.get("data_completamento")
        )


class TirocinioInCorsoView(_AzioneView):
    messaggio = "Confermato ancora in tirocinio per quest'anno."

    def esegui(self, request, codice_socio):
        tirocinio.segna_in_corso(request.user, codice_socio)


class TirocinioAnnullaView(_AzioneView):
    messaggio = "Decisione annullata."

    def esegui(self, request, codice_socio):
        form = AnnullaDecisioneForm(request.POST)
        form.is_valid()
        tirocinio.annulla_decisione(request.user, codice_socio, form.cleaned_data.get("decisione"))


class TirocinioConfermaView(_AzioneView):
    messaggio = "Tirocinante confermato."

    def esegui(self, request, codice_socio):
        tirocinio.conferma_tirocinante(request.user, codice_socio)


class TirocinioLivelloView(_AzioneView):
    messaggio = "Livello Fo.Ca. corretto."

    def esegui(self, request, codice_socio):
        form = LivelloFocaForm(request.POST)
        form.is_valid()
        tirocinio.correggi_livello(request.user, codice_socio, form.cleaned_data.get("livello"))


class TirocinantiEsportaView(VedeTirocinantiMixin, View):
    """POST come le altre esportazioni di dati personali: ognuna lascia una traccia."""

    http_method_names = ["post"]

    def post(self, request):
        form = EsportaTirocinantiForm(request.POST)
        if not form.is_valid():
            messages.error(request, "Scegli che cosa esportare e in quale formato.")
            return redirect("anagrafica:tirocinanti")
        file = tirocinio.esporta(
            request.user, form.cleaned_data["formato"], form.cleaned_data["scelta"]
        )
        risposta = HttpResponse(file.contenuto, content_type=file.tipo)
        risposta["Content-Disposition"] = f'attachment; filename="{file.nome}"'
        return risposta
