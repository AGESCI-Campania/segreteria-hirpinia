from __future__ import annotations

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views import View

from apps.anagrafica.models import Capo
from apps.core.messaggi import messaggio_utente
from apps.core.richiesta import codice_o_404
from apps.organizzazione.models import Gruppo, anno_scout_corrente

from .. import composizione, mailing_list
from ..forms import ComponenteForm, SpostamentoForm
from ..models import (
    Appuntamento,
    Organo,
    Presenza,
    SegretarioOrgano,
    StatoAppuntamento,
    TipoAppuntamento,
    TipoOrgano,
    VersoSpostamento,
)
from ..permessi import (
    capo_collegato,
    gestisce_tutto,
    gruppi_da_capogruppo,
    organi_visibili,
    puo_gestire,
    puo_gestire_organigramma,
    puo_nominare_segretari,
    puo_vedere_organigramma,
    vede_tutta_la_zona,
)
from ..presenze import effettive
from ..ricerca import cerca_capi
from ..riunioni import appuntamenti_visibili, dell_anno
from .comuni import AccedeAlModuloMixin, url_organo
from .riunioni import anno_richiesto


class PanoramicaView(AccedeAlModuloMixin, View):
    def get(self, request):
        organi = organi_visibili(self.utente)
        return render(
            request,
            "pattuglie/panoramica.html",
            {
                "calendario": organi.exists(),
                "cruscotto": vede_tutta_la_zona(self.utente)
                or bool(gruppi_da_capogruppo(self.utente)),
                "prossimi": appuntamenti_visibili(self.utente)
                .filter(fine__gte=timezone.now())
                .exclude(stato=StatoAppuntamento.ANNULLATA)[:5],
                "organigramma": puo_vedere_organigramma(self.utente),
                "pattuglie": organi.filter(tipo__in=[TipoOrgano.BRANCA, TipoOrgano.INCARICO]),
                "consiglio": organi.filter(tipo=TipoOrgano.CONSIGLIO).exists(),
                "comitato": organi.filter(tipo=TipoOrgano.COMITATO).exists(),
                "allargato": organi.filter(tipo=TipoOrgano.ALLARGATO).exists(),
                "mailing_list": gestisce_tutto(self.utente),
            },
        )


class PattuglieView(AccedeAlModuloMixin, View):
    titolo_breadcrumb = "Pattuglie"

    def get(self, request):
        oggi = timezone.localdate()
        schede = []
        for organo in organi_visibili(self.utente).filter(
            tipo__in=[TipoOrgano.BRANCA, TipoOrgano.INCARICO]
        ):
            componenti = composizione.componenti_al(organo, oggi)
            schede.append(
                {
                    "organo": organo,
                    "incaricati": [c for c in componenti if c.incaricato],
                    "quanti": len(componenti),
                }
            )
        return render(request, "pattuglie/pattuglie.html", {"schede": schede})


class OrganoView(AccedeAlModuloMixin, View):
    """Pagina di una pattuglia, del Consiglio o del Comitato."""

    titolo_breadcrumb = "Pattuglia"
    tipo = ""

    def get(self, request, pk=None):
        organo = self.organo_visibile(**({"pk": pk} if pk else {"tipo": self.tipo}))
        if pk and not organo.e_pattuglia:
            return redirect(url_organo(organo))
        oggi = timezone.localdate()
        componenti = composizione.componenti_al(organo, oggi)
        segretari = composizione.segretari_al(organo, oggi)
        gia_segretari = {s.capo_id for s in segretari}
        appuntamenti = Appuntamento.objects.filter(organo=organo).select_related("organo")
        anno, anni = anno_richiesto(request, appuntamenti)
        passate = appuntamenti.filter(inizio__date__lt=oggi, tipo=TipoAppuntamento.RIUNIONE)
        capo = capo_collegato(self.utente)
        mie = (
            {
                e.presenza.appuntamento_id: e
                for e in effettive(
                    Presenza.objects.filter(capo=capo, appuntamento__organo=organo).select_related(
                        "appuntamento__organo"
                    )
                )
            }
            if capo is not None
            else {}
        )
        nomina_segretari = puo_nominare_segretari(self.utente, organo)
        return render(
            request,
            "pattuglie/organo.html",
            {
                "organo": organo,
                "anno": anno,
                "vede_statistiche": vede_tutta_la_zona(self.utente)
                or puo_gestire(self.utente, organo),
                "anni": anni,
                "prossimi": appuntamenti.filter(fine__date__gte=oggi),
                "passate": [
                    (a, mie.get(a.pk)) for a in dell_anno(passate, anno).order_by("-inizio")
                ],
                "componenti": componenti,
                "incaricati": [c for c in componenti if c.incaricato],
                "mailing": mailing_list.vista_in_pattuglia(self.utente, organo),
                "segretari": segretari,
                "candidati_segretari": [
                    c for c in componenti if c.capo.pk not in gia_segretari and not c.incaricato
                ],
                "puo_gestire": puo_gestire(self.utente, organo),
                "puo_nominare_segretari": nomina_segretari,
                "puo_comporre": organo.e_pattuglia and puo_gestire_organigramma(self.utente),
            },
        )


class ConsiglioView(OrganoView):
    titolo_breadcrumb = "Consiglio di Zona"
    tipo = TipoOrgano.CONSIGLIO


class ComitatoView(OrganoView):
    titolo_breadcrumb = "Comitato di Zona"
    tipo = TipoOrgano.COMITATO


class AllargatoView(OrganoView):
    titolo_breadcrumb = "Comitato di Zona Allargato"
    tipo = TipoOrgano.ALLARGATO


class ComponentiView(AccedeAlModuloMixin, View):
    """Componenti di una pattuglia di incarico, o spostamenti di inizio anno di
    una pattuglia di branca. Solo Segreteria e RdZ."""

    titolo_breadcrumb = "Componenti"

    def test_func(self) -> bool:
        return super().test_func() and puo_gestire_organigramma(self.utente)

    def _organo(self, pk) -> Organo:
        return get_object_or_404(Organo, pk=pk, tipo__in=[TipoOrgano.BRANCA, TipoOrgano.INCARICO])

    def _form(self, organo, dati=None):
        return (ComponenteForm if organo.tipo == TipoOrgano.INCARICO else SpostamentoForm)(dati)

    def _pagina(self, request, organo, form):
        oggi = timezone.localdate()
        return render(
            request,
            "pattuglie/componenti.html",
            {
                "organo": organo,
                "form": form,
                "righe": organo.righe.alla(oggi)
                .select_related("capo", "gruppo_servizio")
                .order_by("capo__cognome", "capo__nome"),
                "spostamenti": organo.spostamenti.filter(sostituito_il__isnull=True).select_related(
                    "capo", "gruppo_servizio"
                ),
            },
        )

    def get(self, request, pk):
        organo = self._organo(pk)
        return self._pagina(request, organo, self._form(organo))

    def post(self, request, pk):
        organo = self._organo(pk)
        form = self._form(organo, request.POST)
        if form.is_valid():
            capo = form.cleaned_data["codice_socio"]
            try:
                if organo.tipo == TipoOrgano.INCARICO:
                    composizione.aggiungi(self.utente, organo, capo)
                else:
                    composizione.registra_spostamento(
                        self.utente,
                        organo=organo,
                        capo=capo,
                        gruppo=form.cleaned_data["gruppo_servizio"],
                        verso=VersoSpostamento.ENTRA,
                    )
            except (PermissionDenied, ValidationError) as exc:
                form.add_error(None, messaggio_utente(exc))
            else:
                messages.success(request, f"{capo.nome} {capo.cognome} è in pattuglia.")
                return redirect("pattuglie:componenti", pk=pk)
        return self._pagina(request, organo, form)


class ComponenteEsceView(ComponentiView):
    http_method_names = ["post"]

    def post(self, request, pk):
        organo = self._organo(pk)
        capo = get_object_or_404(Capo, pk=codice_o_404(request.POST.get("codice_socio")))
        try:
            if organo.tipo == TipoOrgano.INCARICO:
                composizione.togli(self.utente, organo, capo)
            else:
                gruppo = get_object_or_404(Gruppo, pk=codice_o_404(request.POST.get("gruppo")))
                composizione.registra_spostamento(
                    self.utente,
                    organo=organo,
                    capo=capo,
                    gruppo=gruppo,
                    verso=VersoSpostamento.ESCE,
                )
        except (PermissionDenied, ValidationError) as exc:
            messages.error(request, messaggio_utente(exc))
        else:
            messages.success(request, f"{capo.nome} {capo.cognome} non è più in pattuglia.")
        return redirect("pattuglie:componenti", pk=pk)


class ComponentiCercaView(ComponentiView):
    http_method_names = ["get"]

    def get(self, request, pk):
        self._organo(pk)
        return JsonResponse(
            {"risultati": cerca_capi(request.GET.get("q", ""), anno_scout_corrente())}
        )


class SegretarioNominaView(AccedeAlModuloMixin, View):
    def post(self, request, pk):
        organo = self.organo_visibile(pk=pk)
        capo = get_object_or_404(Capo, pk=codice_o_404(request.POST.get("codice_socio")))
        try:
            composizione.nomina_segretario(self.utente, organo, capo)
        except (PermissionDenied, ValidationError) as exc:
            messages.error(request, messaggio_utente(exc))
        else:
            messages.success(request, f"{capo.nome} {capo.cognome} è segretario.")
        return redirect(url_organo(organo))


class SegretarioRevocaView(AccedeAlModuloMixin, View):
    def post(self, request, pk):
        segretario = get_object_or_404(SegretarioOrgano.objects.select_related("organo"), pk=pk)
        organo = self.organo_visibile(pk=segretario.organo_id)
        try:
            composizione.revoca_segretario(self.utente, segretario)
        except PermissionDenied as exc:
            messages.error(request, messaggio_utente(exc))
        else:
            messages.success(request, "Segretario revocato.")
        return redirect(url_organo(organo))
