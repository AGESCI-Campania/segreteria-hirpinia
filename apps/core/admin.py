from django.contrib import admin

from .models import ImpostazioniPiattaforma


@admin.register(ImpostazioniPiattaforma)
class ImpostazioniPiattaformaAdmin(admin.ModelAdmin):
    # Singleton (D-A5): si modifica solo l'unica riga esistente.
    list_display = ["causale_bonifico_default"]
    # Solo da Impostazioni: il modulo riallinea anche i ruoli, e proprietario e
    # caselle delle mailing list non si cambiano impersonando qualcuno.
    readonly_fields = [
        "modulo_pattuglie_attivo",
        "modulo_assemblee_attivo",
        "modulo_note_spese_attivo",
        "modulo_contributo_attivo",
        "mailing_list_dominio",
        "mailing_list_proprietario",
        "mailing_list_caselle",
        "mailing_list_caselle_solo_invio",
    ]

    def has_add_permission(self, request):
        return not ImpostazioniPiattaforma.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False
