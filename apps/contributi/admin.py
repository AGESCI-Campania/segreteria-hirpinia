from django.contrib import admin

from .campagne import STATI_MODIFICABILI
from .models import (
    AllegatoPartecipazione,
    Campagna,
    ContributoPartecipazione,
    ImportazionePartecipazioni,
    Partecipazione,
    TipologiaCampo,
)


@admin.register(Campagna)
class CampagnaAdmin(admin.ModelAdmin):
    # `stato` è un FSMField(protected=True): un ModelAdmin senza readonly su
    # questo campo va in crash al primo salvataggio (ModelForm ri-assegna ogni
    # campo del form anche se invariato). Nessun @transition da esporre in M4.
    list_display = ["anno", "stato", "budget", "tetto_per_partecipazione", "creata_da"]
    list_filter = ["stato"]
    readonly_fields = ["stato"]

    # Dopo la chiusura gli importi sono congelati: stessa regola di
    # `campagne.modifica_campagna()`, altrimenti il riepilogo, che si calcola
    # da budget e tetto, non tornerebbe più. Django controlla l'oggetto anche
    # nell'azione «Elimina selezionati».
    def has_change_permission(self, request, obj=None):
        if obj is not None and obj.stato not in STATI_MODIFICABILI:
            return False
        return super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        if obj is not None and obj.stato not in STATI_MODIFICABILI:
            return False
        return super().has_delete_permission(request, obj)


@admin.register(TipologiaCampo)
class TipologiaCampoAdmin(admin.ModelAdmin):
    list_display = [
        "codice",
        "nome",
        "livello",
        "approvazione_automatica",
        "quota_default",
        "attiva",
    ]
    list_filter = ["livello", "attiva", "approvazione_automatica"]
    search_fields = ["codice", "nome"]


def _campagna_chiusa(partecipazione: Partecipazione | None) -> bool:
    return partecipazione is not None and (partecipazione.campagna.stato not in STATI_MODIFICABILI)


@admin.register(Partecipazione)
class PartecipazioneAdmin(admin.ModelAdmin):
    list_display = ["capo", "campagna", "gruppo", "tipologia", "stato", "quota_versata"]
    list_filter = ["campagna", "gruppo", "stato", "tipologia"]
    search_fields = ["capo__codice_socio", "capo__cognome", "capo__nome"]
    readonly_fields = ["stato"]

    # Come per la campagna: da chiusa gli importi sono congelati.
    def has_change_permission(self, request, obj=None):
        return not _campagna_chiusa(obj) and super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        return not _campagna_chiusa(obj) and super().has_delete_permission(request, obj)

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        # Né una nuova partecipazione né una spostata finisce in una campagna chiusa.
        if db_field.name == "campagna":
            kwargs["queryset"] = Campagna.objects.filter(stato__in=STATI_MODIFICABILI)
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


@admin.register(ImportazionePartecipazioni)
class ImportazionePartecipazioniAdmin(admin.ModelAdmin):
    # È un report, non un modulo di editing.
    list_display = ["campagna", "eseguita_il", "utente"]
    list_filter = ["campagna"]
    readonly_fields = ["campagna", "file", "conteggi", "anomalie", "utente", "eseguita_il"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(ContributoPartecipazione)
class ContributoPartecipazioneAdmin(admin.ModelAdmin):
    # Congelato dal service layer (simulazione o chiusura): sola lettura.
    list_display = ["partecipazione", "importo", "is_simulazione", "calcolato_il"]
    list_filter = ["is_simulazione"]
    readonly_fields = ["partecipazione", "importo", "is_simulazione", "calcolato_il"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        # Un importo definitivo, scritto alla chiusura, non si elimina.
        if obj is not None and not obj.is_simulazione:
            return False
        return super().has_delete_permission(request, obj)


@admin.register(AllegatoPartecipazione)
class AllegatoPartecipazioneAdmin(admin.ModelAdmin):
    # Creato solo da apps.contributi.valutazione::carica_allegato.
    list_display = ["partecipazione", "tipo", "caricato_da", "caricato_il"]
    readonly_fields = ["partecipazione", "file", "tipo", "caricato_da", "caricato_il"]

    def has_add_permission(self, request):
        return False
