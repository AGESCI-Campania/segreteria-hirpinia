from django.contrib import admin

from .models import (
    ComponenteOrgano,
    IncaricoZona,
    NominaZona,
    Organo,
    SegretarioOrgano,
    SpostamentoManuale,
)


class _SolaLettura(admin.ModelAdmin):
    """Consultazione: si scrive solo dal service layer, che applica le regole e
    allinea i ruoli."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(IncaricoZona)
class IncaricoZonaAdmin(_SolaLettura):
    list_display = ["nome", "anno_scout", "area", "ruolo_tipo", "diarchia"]
    list_filter = ["anno_scout", "area"]


@admin.register(NominaZona)
class NominaZonaAdmin(_SolaLettura):
    list_display = ["incarico", "posto", "capo", "data_inizio", "data_fine", "cessata_il"]
    list_filter = ["incarico__anno_scout", "posto"]


@admin.register(Organo)
class OrganoAdmin(_SolaLettura):
    list_display = ["nome", "tipo", "attivo"]


@admin.register(ComponenteOrgano)
class ComponenteOrganoAdmin(_SolaLettura):
    list_display = ["organo", "capo", "origine", "gruppo_servizio", "qualifica", "dal", "al"]
    list_filter = ["organo", "origine"]
    search_fields = ["capo__codice_socio", "capo__cognome", "capo__nome"]


@admin.register(SpostamentoManuale)
class SpostamentoManualeAdmin(_SolaLettura):
    list_display = ["organo", "capo", "gruppo_servizio", "verso", "sostituito_il"]


@admin.register(SegretarioOrgano)
class SegretarioOrganoAdmin(_SolaLettura):
    list_display = ["organo", "capo", "dal", "al"]
