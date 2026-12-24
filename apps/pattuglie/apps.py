from django.apps import AppConfig


class PattuglieConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.pattuglie"
    verbose_name = "Pattuglie e Consiglio di Zona"

    def ready(self):
        from auditlog.registry import auditlog
        from django.db.models.signals import post_save

        from apps.organizzazione.models import StatoGruppoAnno

        from .composizione import su_stato_gruppo
        from .models import (
            AllegatoVerbale,
            Appuntamento,
            ComponenteOrgano,
            IncaricoZona,
            ModelloDocumento,
            NominaZona,
            Organo,
            Presenza,
            PuntoOdG,
            PuntoPredefinito,
            SegretarioOrgano,
            SpostamentoManuale,
            TokenCalendario,
            Verbale,
        )

        auditlog.register(IncaricoZona, m2m_fields={"gruppi_tutoraggio"})
        for modello in (
            NominaZona,
            Organo,
            ComponenteOrgano,
            SpostamentoManuale,
            SegretarioOrgano,
            Appuntamento,
            PuntoOdG,
            PuntoPredefinito,
            Presenza,
            Verbale,
            AllegatoVerbale,
            ModelloDocumento,
        ):
            auditlog.register(modello)
        auditlog.register(TokenCalendario, exclude_fields=["token_hash"])
        post_save.connect(
            su_stato_gruppo, sender=StatoGruppoAnno, dispatch_uid="pattuglie_stato_gruppo"
        )
