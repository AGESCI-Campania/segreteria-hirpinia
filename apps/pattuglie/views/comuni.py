from __future__ import annotations

from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.http import Http404, HttpRequest
from django.urls import reverse

from apps.accounts.models import Utente
from apps.core.mixins import BreadcrumbExtraMixin

from ..models import Organo, TipoOrgano
from ..permessi import accede_al_modulo, organi_visibili


def url_organo(organo: Organo) -> str:
    if organo.tipo == TipoOrgano.CONSIGLIO:
        return reverse("pattuglie:consiglio")
    if organo.tipo == TipoOrgano.COMITATO:
        return reverse("pattuglie:comitato")
    if organo.tipo == TipoOrgano.ALLARGATO:
        return reverse("pattuglie:allargato")
    return reverse("pattuglie:organo", args=[organo.pk])


class AccedeAlModuloMixin(BreadcrumbExtraMixin, LoginRequiredMixin, UserPassesTestMixin):
    """Chi non vede qualcosa riceve 404: non deve sapere che esiste."""

    request: HttpRequest
    titolo_breadcrumb = "Organi di Zona"

    def test_func(self) -> bool:
        assert isinstance(self.request.user, Utente)
        return accede_al_modulo(self.request.user)

    @property
    def utente(self) -> Utente:
        assert isinstance(self.request.user, Utente)
        return self.request.user

    @classmethod
    def breadcrumb_extra(cls, request):
        return [
            {"label": "Organi di Zona", "url": reverse("pattuglie:panoramica")},
            {"label": cls.titolo_breadcrumb},
        ]

    @classmethod
    def percorso_da_impostazioni(cls) -> list[dict]:
        """Per «Mailing list» e «Modelli», che si aprono da Impostazioni."""
        from apps.core.impostazioni import indirizzo_sezione

        return [
            {"label": "Amministrazione"},
            {"label": "Impostazioni", "url": indirizzo_sezione("organi-di-zona")},
        ]

    def organo_visibile(self, **filtro) -> Organo:
        organo = organi_visibili(self.utente).filter(**filtro).first()
        if organo is None:
            raise Http404
        return organo
