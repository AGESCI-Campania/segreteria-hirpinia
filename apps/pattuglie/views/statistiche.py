from __future__ import annotations

from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.utils.text import slugify
from django.views import View

from apps.organizzazione.models import Gruppo

from .. import statistiche
from ..models import Organo
from ..permessi import gruppi_da_capogruppo, organi_visibili, vede_tutta_la_zona
from ..riunioni import appuntamenti_visibili
from .comuni import AccedeAlModuloMixin
from .riunioni import anno_richiesto

TIPO_EXCEL = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class QuadroMixin(AccedeAlModuloMixin):
    """Lo stesso quadro come pagina, PDF o Excel (`?formato=`)."""

    def rispondi(self, request, quadro: statistiche.Quadro, **extra):
        formato = request.GET.get("formato")
        if formato not in ("pdf", "excel"):
            return render(
                request,
                "pattuglie/statistiche.html",
                {**statistiche.contesto(quadro, "currentColor"), **extra},
            )
        if formato == "pdf":
            contenuto, tipo, estensione = statistiche.genera_pdf(quadro), "application/pdf", "pdf"
        else:
            contenuto, tipo, estensione = statistiche.genera_excel(quadro), TIPO_EXCEL, "xlsx"
        risposta = HttpResponse(contenuto, content_type=tipo)
        nome = f"presenze-{slugify(quadro.titolo.replace('/', ''))}-{quadro.anno}"
        risposta["Content-Disposition"] = f'attachment; filename="{nome}.{estensione}"'
        return risposta


class CruscottoView(QuadroMixin, View):
    """Zona per Comitato, Segreteria e RdZ, con la scelta del gruppo; il proprio
    gruppo per il capogruppo; per gli altri le proprie presenze."""

    titolo_breadcrumb = "Cruscotto"

    def get(self, request):
        anno, anni = anno_richiesto(request, appuntamenti_visibili(self.utente))
        tutta = vede_tutta_la_zona(self.utente)
        gruppi = (
            Gruppo.objects.attivi(anno)
            if tutta
            else Gruppo.objects.filter(codice__in=gruppi_da_capogruppo(self.utente))
        )
        gruppi = [g for g in gruppi.order_by("nome") if not g.is_comitato_zona]
        if not gruppi and not tutta:
            return redirect("pattuglie:mie_presenze")
        codice = request.GET.get("gruppo", "")
        if codice and codice not in {g.codice for g in gruppi}:
            raise PermissionDenied
        scelto = next((g for g in gruppi if g.codice == codice), None if tutta else gruppi[0])
        if scelto is None:
            quadro = statistiche.quadro_zona(self.utente, anno)
        else:
            quadro = statistiche.cruscotto_gruppo(self.utente, scelto, anno)
        return self.rispondi(
            request,
            quadro,
            anni=anni,
            anno=anno,
            gruppi=gruppi if tutta or len(gruppi) > 1 else [],
            gruppo=scelto,
            tutta=tutta,
        )


class StatisticheOrganoView(QuadroMixin, View):
    titolo_breadcrumb = "Statistiche"

    def get(self, request, pk):
        organo: Organo = self.organo_visibile(pk=pk)
        anno, anni = anno_richiesto(request, organo.appuntamenti.all())
        quadro = statistiche.statistiche_organo(self.utente, organo, anno)
        return self.rispondi(request, quadro, anni=anni, anno=anno, organo=organo)


class MiePresenzeView(AccedeAlModuloMixin, View):
    titolo_breadcrumb = "Le mie presenze"

    def get(self, request):
        anno, anni = anno_richiesto(request, appuntamenti_visibili(self.utente))
        return render(
            request,
            "pattuglie/mie_presenze.html",
            {
                "mie": statistiche.mie_presenze(self.utente, anno),
                # Una pattuglia lasciata non si apre più: niente link.
                "visibili": list(organi_visibili(self.utente)),
                "anno": anno,
                "anni": anni,
            },
        )
