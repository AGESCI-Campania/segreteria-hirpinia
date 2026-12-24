from django.contrib import admin

from .models import IncaricoZona, NominaZona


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
