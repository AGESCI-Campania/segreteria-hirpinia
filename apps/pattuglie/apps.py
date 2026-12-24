from django.apps import AppConfig


class PattuglieConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.pattuglie"
    verbose_name = "Pattuglie e Consiglio di Zona"

    def ready(self):
        from auditlog.registry import auditlog

        from .models import IncaricoZona, NominaZona

        auditlog.register(IncaricoZona, m2m_fields={"gruppi_tutoraggio"})
        auditlog.register(NominaZona)
