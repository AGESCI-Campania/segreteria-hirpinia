from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone

PERCORSI_ESCLUSI = ("/accounts/", "/hijack/", "/static/", "/media/", "/admin/")

CHIAVE_SESSIONE_ULTIMA_ATTIVITA = "ultima_attivita"


def _percorso_escluso(path: str) -> bool:
    return any(path.startswith(prefisso) for prefisso in PERCORSI_ESCLUSI)


class RuoloInUsoMiddleware:
    """Indica sull'utente il ruolo con cui sta operando (D-73). A differenza
    degli altri middleware vale anche sotto `/accounts/` e `/hijack/`: ruoli,
    deleghe e impersonificazione dipendono dal ruolo in uso."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from . import ruolo_in_uso

        if request.user.is_authenticated:
            ruolo_in_uso.applica(request)
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        from . import ruolo_in_uso

        # Qui i messaggi sono già disponibili, in `__call__` non ancora.
        ruolo_in_uso.avvisa_se_decaduto(request)
        return None


class SessionInactivityMiddleware:
    """Disconnette l'utente autenticato dopo un periodo di inattività
    configurabile da interfaccia (`ImpostazioniPiattaforma.durata_inattivita_minuti`).
    Timeout scorrevole: ogni richiesta autenticata aggiorna il timestamp di
    ultima attività salvato nella sessione stessa, non in un model esterno."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated and not _percorso_escluso(request.path):
            ora = timezone.now().timestamp()
            ultima_attivita = request.session.get(CHIAVE_SESSIONE_ULTIMA_ATTIVITA)
            if ultima_attivita is not None:
                timeout_secondi = self._timeout_minuti() * 60
                if ora - ultima_attivita > timeout_secondi:
                    logout(request)
                    messages.info(request, "Sessione scaduta per inattività: accedi di nuovo.")
                    return redirect(settings.LOGIN_URL)
            request.session[CHIAVE_SESSIONE_ULTIMA_ATTIVITA] = ora
        return self.get_response(request)

    @staticmethod
    def _timeout_minuti() -> int:
        from apps.core.models import ImpostazioniPiattaforma

        valore = (
            ImpostazioniPiattaforma.objects.filter(pk=1)
            .values_list("durata_inattivita_minuti", flat=True)
            .first()
        )
        if valore is not None:
            return valore
        return ImpostazioniPiattaforma._meta.get_field("durata_inattivita_minuti").default


class StatoUtenteMiddleware:
    """Un utente IN_ATTESA o SOSPESO può autenticarsi ma non accede ai moduli
    (D-06): vede solo una pagina di cortesia. Stesso principio per un account
    funzionale di gruppo il cui gruppo non è più attivo (D-24): "l'account
    funzionale del gruppo non può più autenticarsi" si traduce qui, come per
    IN_ATTESA/SOSPESO, in "autentica ma vede solo una pagina di cortesia"."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from .models import StatoUtente, TipoUtente

        if request.user.is_authenticated and not _percorso_escluso(request.path):
            if getattr(request.user, "stato", StatoUtente.ATTIVO) != StatoUtente.ATTIVO:
                return redirect(reverse("accounts:attesa"))
            if self._gruppo_non_attivo(request.user, TipoUtente):
                return redirect(reverse("accounts:gruppo_non_attivo"))
        return self.get_response(request)

    @staticmethod
    def _gruppo_non_attivo(utente, tipo_utente) -> bool:
        from apps.organizzazione.models import anno_scout_corrente

        if utente.tipo != tipo_utente.GRUPPO or not utente.gruppo_id:
            return False
        return not utente.gruppo.e_attivo(anno_scout_corrente())


class MFAEnforcementMiddleware:
    """Chi detiene direttamente (non per delega) un ruolo in
    RUOLI_MFA_OBBLIGATORIA deve configurare un fattore fra quelli accettati
    per quel ruolo (D-05, D-20; passkey per ADMIN/SEGRETERIA, issue #10)
    prima di accedere ai moduli."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if (
            request.user.is_authenticated
            and not _percorso_escluso(request.path)
            and self._richiede_mfa_non_configurata(request)
        ):
            return redirect(reverse("mfa_index"))
        return self.get_response(request)

    @staticmethod
    def _richiede_mfa_non_configurata(request) -> bool:
        from allauth.mfa.adapter import get_adapter as get_mfa_adapter

        from .mfa import tipi_mfa_accettati

        tipi_accettati = tipi_mfa_accettati(request.user)
        if not tipi_accettati:
            return False
        return not get_mfa_adapter().is_mfa_enabled(request.user, types=list(tipi_accettati))
