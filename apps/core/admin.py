from django.contrib import admin

from .models import ImpostazioniPiattaforma


@admin.register(ImpostazioniPiattaforma)
class ImpostazioniPiattaformaAdmin(admin.ModelAdmin):
    # Singleton (D-A5): si modifica solo l'unica riga esistente.
    list_display = ["causale_bonifico_default"]
    # Solo da Impostazioni: il modulo riallinea anche i ruoli, e il proprietario
    # delle mailing list non si cambia impersonando qualcuno.
    readonly_fields = [
        "modulo_pattuglie_attivo",
        "mailing_list_dominio",
        "mailing_list_proprietario",
    ]

    def has_add_permission(self, request):
        return not ImpostazioniPiattaforma.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False
