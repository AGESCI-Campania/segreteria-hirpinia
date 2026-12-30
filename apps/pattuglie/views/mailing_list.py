"""Pagine delle mailing list (D-74), per Segreteria, RdZ e amministratori. Le regole
e i permessi stanno in `apps/pattuglie/mailing_list.py`."""

from __future__ import annotations

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View

from apps.core.messaggi import messaggio_utente

from .. import mailing_list
from ..google_gruppi import ErroreGoogle
from ..models import MailingList, TipoOrgano
from ..permessi import puo_gestire_organigramma
from .comuni import AccedeAlModuloMixin

ERRORI = (PermissionDenied, ValidationError, ErroreGoogle)


class GestisceListeMixin(AccedeAlModuloMixin):
    def test_func(self) -> bool:
        return super().test_func() and puo_gestire_organigramma(self.utente)

    @classmethod
    def breadcrumb_extra(cls, request: HttpRequest) -> list[dict]:
        percorso = cls.percorso_da_impostazioni()
        pk = request.resolver_match.kwargs.get("pk") if request.resolver_match else None
        lista = MailingList.objects.select_related("organo").filter(pk=pk).first() if pk else None
        if lista is None:
            return [*percorso, {"label": "Mailing list"}]
        return [
            *percorso,
            {"label": "Mailing list", "url": reverse("pattuglie:mailing_list")},
            {"label": lista.nome},
        ]


class MailingListView(GestisceListeMixin, View):
    """Tutte le liste, senza indirizzi delle persone."""

    def get(self, request: HttpRequest) -> HttpResponse:
        mailing_list.assicura_liste()
        righe = [
            {
                "lista": lista,
                "indirizzo": mailing_list.indirizzo_di(lista),
                "iscritti": mailing_list.quanti_iscritti(lista),
            }
            for lista in mailing_list.liste()
        ]
        contesto = {"righe": righe, "mancanze": mailing_list.mancanze()}
        return render(request, "pattuglie/mailing_list.html", contesto)


class CollegamentoView(GestisceListeMixin, View):
    """«Controlla il collegamento»: legge soltanto."""

    def post(self, request: HttpRequest) -> HttpResponse:
        problemi = mailing_list.controlla_collegamento(request)
        for problema in problemi:
            messages.error(request, problema)
        if not problemi:
            messages.success(request, "Il collegamento con Google funziona.")
        return redirect("pattuglie:mailing_list")


class ListaView(GestisceListeMixin, View):
    def lista(self, pk: int) -> MailingList:
        return get_object_or_404(MailingList.objects.select_related("organo"), pk=pk)

    def get(self, request: HttpRequest, pk: int) -> HttpResponse:
        lista = self.lista(pk)
        indirizzo = mailing_list.indirizzo_di(lista)
        nome, _, dominio = indirizzo.partition("@")
        attesi = mailing_list.membri_attesi(lista)
        del_consiglio = lista.organo is not None and lista.organo.tipo == TipoOrgano.CONSIGLIO
        return render(
            request,
            "pattuglie/mailing_list_lista.html",
            {
                "lista": lista,
                "indirizzo": indirizzo,
                "nome_indirizzo": nome,
                "dominio": dominio,
                "attesi": attesi,
                "righe": mailing_list.righe_iscritti(lista, attesi),
                "mancanze": mailing_list.mancanze(),
                "esiti": lista.esiti.all()[: mailing_list.ESITI_MOSTRATI],
                "assistenti": mailing_list.assistenti_di_gruppo() if del_consiglio else [],
                "del_consiglio": del_consiglio,
                "esclusi": mailing_list.esclusi(lista),
            },
        )


class AzioneListaView(ListaView):
    """Un pulsante della pagina di una lista: esegue, avvisa e ci torna."""

    http_method_names = ["post"]

    def esegui(self, lista: MailingList) -> str:
        raise NotImplementedError

    def post(self, request: HttpRequest, pk: int) -> HttpResponse:
        lista = self.lista(pk)
        try:
            messages.success(request, self.esegui(lista))
        except ERRORI as errore:
            messages.error(request, messaggio_utente(errore))
        return redirect("pattuglie:mailing_list_lista", pk=pk)


class IndirizzoView(AzioneListaView):
    def esegui(self, lista: MailingList) -> str:
        mailing_list.imposta_indirizzo(self.request, lista, self.request.POST.get("nome", ""))
        return "Indirizzo salvato."


class SpegniView(AzioneListaView):
    def esegui(self, lista: MailingList) -> str:
        mailing_list.spegni(self.request, lista)
        return "La lista non si aggiorna più. Il gruppo resta su Google, con i suoi iscritti."


class AggiornaView(AzioneListaView):
    def esegui(self, lista: MailingList) -> str:
        mailing_list.aggiorna_adesso(self.request, lista)
        return "Aggiornamento avviato: ricarica la pagina fra poco per vedere com'è andato."


class AssistentiView(AzioneListaView):
    def esegui(self, lista: MailingList) -> str:
        codice_socio = self.request.POST.get("codice_socio", "")
        if self.request.POST.get("azione") == "togli":
            capo = mailing_list.togli_assistente(self.request, codice_socio)
            return f"{capo.nome} {capo.cognome} non è più nella lista del Consiglio."
        capo = mailing_list.aggiungi_assistente(self.request, codice_socio)
        return f"{capo.nome} {capo.cognome} è nella lista del Consiglio."


class EsclusiView(AzioneListaView):
    def esegui(self, lista: MailingList) -> str:
        codice_socio = self.request.POST.get("codice_socio", "")
        if self.request.POST.get("azione") == "riammetti":
            capo = mailing_list.riammetti(self.request, lista, codice_socio)
            return f"{capo.nome} {capo.cognome} torna nella lista."
        capo = mailing_list.escludi(self.request, lista, codice_socio)
        return f"{capo.nome} {capo.cognome} è fuori dalla lista finché non viene riammesso."


class ConfermaView(ListaView):
    """L'elenco di chi entra e chi esce, da vedere prima di accendere, riaccendere
    o sbloccare una lista. Legge Google, scrive solo dopo la conferma."""

    def get(self, request: HttpRequest, pk: int) -> HttpResponse:
        lista = self.lista(pk)
        try:
            vista = mailing_list.anteprima(lista)
        except ERRORI as errore:
            messages.error(request, messaggio_utente(errore))
            return redirect("pattuglie:mailing_list_lista", pk=pk)
        contesto = {"lista": lista, "vista": vista}
        return render(request, "pattuglie/mailing_list_conferma.html", contesto)

    def post(self, request: HttpRequest, pk: int) -> HttpResponse:
        lista = self.lista(pk)
        try:
            mailing_list.accendi(request, lista, request.POST.get("firma", ""))
        except ERRORI as errore:
            messages.error(request, messaggio_utente(errore))
            if isinstance(errore, ValidationError):
                # Un elenco cambiato si ricontrolla subito.
                return redirect("pattuglie:mailing_list_conferma", pk=pk)
        else:
            messages.success(
                request, "Confermato: ricarica la pagina fra poco per vedere com'è andato."
            )
        return redirect("pattuglie:mailing_list_lista", pk=pk)
