from django.apps import AppConfig


class PattuglieConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.pattuglie"
    verbose_name = "Pattuglie e Consiglio di Zona"

    def ready(self):
        from auditlog.registry import auditlog
        from django.db.models.signals import post_delete, post_save

        from apps.accounts.models import Utente
        from apps.anagrafica.models import Capo
        from apps.core.models import ImpostazioniPiattaforma
        from apps.organizzazione.models import StatoGruppoAnno

        from .composizione import su_stato_gruppo
        from .mailing_list import su_modifica
        from .models import (
            AllegatoVerbale,
            Appuntamento,
            AssistenteInLista,
            ComponenteOrgano,
            EsclusoDaLista,
            IncaricoZona,
            MailingList,
            MandatoPassato,
            ModelloDocumento,
            NominaZona,
            Organo,
            Presenza,
            PuntoOdG,
            PuntoPredefinito,
            SegretarioOrgano,
            SpostamentoManuale,
            TokenCalendario,
            Tutoraggio,
            Verbale,
        )

        for modello in (
            IncaricoZona,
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
            AssistenteInLista,
            EsclusoDaLista,
            MandatoPassato,
            Tutoraggio,
        ):
            auditlog.register(modello)
        auditlog.register(TokenCalendario, exclude_fields=["token_hash"])
        # Solo ciò che decide una persona, non ciò che cambia a ogni aggiornamento.
        # `IscrittoLista` ed `EsitoLista` restano fuori: il primo contiene indirizzi.
        auditlog.register(
            MailingList,
            include_fields=["tipo", "organo", "indirizzo", "accesa", "accesa_da", "accesa_il"],
        )
        post_save.connect(
            su_stato_gruppo, sender=StatoGruppoAnno, dispatch_uid="pattuglie_stato_gruppo"
        )
        # Tutto ciò da cui dipende chi riceve una mailing list (D-74).
        for modello in (
            ComponenteOrgano,
            NominaZona,
            IncaricoZona,
            Capo,
            Utente,
            ImpostazioniPiattaforma,
        ):
            for segnale in (post_save, post_delete):
                segnale.connect(
                    su_modifica, sender=modello, dispatch_uid=f"mailing_list_{modello.__name__}"
                )
