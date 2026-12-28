from django.contrib import admin

from . import modulo
from .models import (
    Appuntamento,
    AvvisoEmail,
    ComponenteOrgano,
    EsitoLista,
    IncaricoZona,
    MailingList,
    ModelloDocumento,
    NominaZona,
    Organo,
    Presenza,
    PuntoPredefinito,
    SegretarioOrgano,
    SpostamentoManuale,
    Verbale,
)


class _SolaLettura(admin.ModelAdmin):
    """Consultazione: si scrive solo dal service layer, che applica le regole e
    allinea i ruoli. A modulo spento non compare."""

    def has_module_permission(self, request):
        return modulo.attivo() and super().has_module_permission(request)

    def has_view_permission(self, request, obj=None):
        return modulo.attivo() and super().has_view_permission(request, obj)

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


@admin.register(Appuntamento)
class AppuntamentoAdmin(_SolaLettura):
    list_display = ["titolo", "organo", "tipo", "inizio", "stato"]
    list_filter = ["organo", "tipo", "stato"]


@admin.register(Presenza)
class PresenzaAdmin(_SolaLettura):
    list_display = ["appuntamento", "capo", "esito"]
    list_filter = ["appuntamento__organo"]


@admin.register(PuntoPredefinito)
class PuntoPredefinitoAdmin(_SolaLettura):
    list_display = ["tipo_organo", "ordine", "titolo"]


@admin.register(Verbale)
class VerbaleAdmin(_SolaLettura):
    list_display = ["appuntamento", "stato", "pubblicato_da", "pubblicato_il"]
    list_filter = ["stato"]


@admin.register(ModelloDocumento)
class ModelloDocumentoAdmin(_SolaLettura):
    list_display = ["tipo", "caricato_da", "caricato_il"]


@admin.register(AvvisoEmail)
class AvvisoEmailAdmin(_SolaLettura):
    list_display = ["tipo", "appuntamento", "capo", "stato", "tentativi", "inviato_il"]
    list_filter = ["tipo", "stato"]


@admin.register(MailingList)
class MailingListAdmin(_SolaLettura):
    list_display = ["nome", "indirizzo", "accesa", "aggiornata_il", "problema"]


@admin.register(EsitoLista)
class EsitoListaAdmin(_SolaLettura):
    list_display = ["lista", "quando", "entrati", "usciti", "rifiutati", "messaggio"]
