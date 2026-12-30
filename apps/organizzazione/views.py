"""Viste del ciclo di vita del gruppo (D-24): creazione, disattivazione,
riattivazione — stesso schema di `apps/contributi/views.py` (try/except
PermissionDenied/ValidationError → messaggio, mai una scrittura prima della
conferma esplicita)."""

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.debug import sensitive_post_parameters
from django.views.generic import ListView

from apps.accounts.inviti import candidati_invito_massivo, invia_inviti_multipli
from apps.accounts.mixins import RuoloRequiredMixin
from apps.accounts.models import Utente
from apps.contributi.disattivazione_gruppo import conta_effetti_disattivazione
from apps.core.messaggi import messaggio_utente
from apps.core.mixins import BreadcrumbExtraMixin, PercorsoMixin, passo
from apps.core.richiesta import interi_validi

from .allowlist import crea_voce_allowlist, elimina_voce_allowlist
from .forms import (
    AllowlistCreaForm,
    GruppoCreaForm,
    GruppoDisattivaForm,
    GruppoModificaForm,
    GruppoRiattivaForm,
)
from .gruppi import (
    RUOLI_GESTIONE_GRUPPI,
    crea_gruppo,
    disattiva_gruppo,
    modifica_dati_gruppo,
    riattiva_gruppo,
    verifica_ruolo_gestione_dati_gruppo,
)
from .iban import iban_da_correggere
from .models import AllowlistGruppo, Gruppo, anno_scout_corrente


class GruppoListaView(RuoloRequiredMixin, ListView):
    ruoli_ammessi = RUOLI_GESTIONE_GRUPPI
    template_name = "organizzazione/gruppo_lista.html"
    context_object_name = "gruppi"

    def get_queryset(self):
        return Gruppo.objects.all()

    def get_context_data(self, **kwargs):
        contesto = super().get_context_data(**kwargs)
        anno = anno_scout_corrente()
        # e_attivo(anno) richiede un argomento: non richiamabile dal
        # template, si precalcola qui un attributo semplice per riga.
        for gruppo in contesto["gruppi"]:
            gruppo.attivo_anno_corrente = gruppo.e_attivo(anno)
        contesto["anno_corrente"] = anno
        return contesto


_GRUPPI = (("Anagrafica",), ("Gruppi", "organizzazione:gruppo_lista"))
_ALLOWLIST = (("Amministrazione",), ("Allowlist gruppi", "organizzazione:allowlist_lista"))


class _PercorsoStatoGruppoMixin(BreadcrumbExtraMixin):
    """Anagrafica › Gruppi › il gruppo › l'azione sul suo stato."""

    azione: str

    @classmethod
    def breadcrumb_extra(cls, request):
        codice = request.resolver_match.kwargs.get("codice", "")
        gruppo = Gruppo.objects.filter(pk=codice).first()
        passi = [passo(*voce) for voce in _GRUPPI]
        if gruppo:
            passi.append(passo(gruppo.nome, "organizzazione:gruppo_gestione", gruppo.codice))
        return [*passi, passo(cls.azione)]


class GruppoCreaView(PercorsoMixin, RuoloRequiredMixin, View):
    percorso = (*_GRUPPI, ("Nuovo gruppo",))
    ruoli_ammessi = RUOLI_GESTIONE_GRUPPI
    template_name = "organizzazione/gruppo_crea.html"

    def get(self, request):
        return render(request, self.template_name, {"form": GruppoCreaForm()})

    def post(self, request):
        form = GruppoCreaForm(request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form})
        try:
            crea_gruppo(utente=request.user, **form.cleaned_data)
        except (PermissionDenied, ValidationError) as exc:
            form.add_error(None, messaggio_utente(exc))
            return render(request, self.template_name, {"form": form})
        messages.success(request, "Gruppo creato.")
        return redirect(reverse("organizzazione:gruppo_lista"))


class GruppoDisattivaView(_PercorsoStatoGruppoMixin, RuoloRequiredMixin, View):
    azione = "Disattiva"
    ruoli_ammessi = RUOLI_GESTIONE_GRUPPI
    template_name = "organizzazione/gruppo_disattiva.html"

    def get(self, request, codice):
        gruppo = get_object_or_404(Gruppo, pk=codice)
        conteggi = conta_effetti_disattivazione(gruppo, anno_scout_corrente())
        return render(
            request,
            self.template_name,
            {"gruppo": gruppo, "conteggi": conteggi, "form": GruppoDisattivaForm()},
        )

    def post(self, request, codice):
        gruppo = get_object_or_404(Gruppo, pk=codice)
        form = GruppoDisattivaForm(request.POST)
        if not form.is_valid():
            conteggi = conta_effetti_disattivazione(gruppo, anno_scout_corrente())
            return render(
                request,
                self.template_name,
                {"gruppo": gruppo, "conteggi": conteggi, "form": form},
            )
        try:
            disattiva_gruppo(utente=request.user, gruppo=gruppo, motivo=form.cleaned_data["motivo"])
        except (PermissionDenied, ValidationError) as exc:
            form.add_error(None, messaggio_utente(exc))
            conteggi = conta_effetti_disattivazione(gruppo, anno_scout_corrente())
            return render(
                request,
                self.template_name,
                {"gruppo": gruppo, "conteggi": conteggi, "form": form},
            )
        messages.success(request, "Gruppo disattivato.")
        return redirect(reverse("organizzazione:gruppo_lista"))


class GruppoRiattivaView(_PercorsoStatoGruppoMixin, RuoloRequiredMixin, View):
    azione = "Riattiva"
    ruoli_ammessi = RUOLI_GESTIONE_GRUPPI
    template_name = "organizzazione/gruppo_riattiva.html"

    def get(self, request, codice):
        gruppo = get_object_or_404(Gruppo, pk=codice)
        ultimo = gruppo.stati_annuali.order_by("-anno_scout").first()
        anno_proposto = (ultimo.anno_scout + 1) if ultimo else anno_scout_corrente()
        form = GruppoRiattivaForm(initial={"anno_scout": anno_proposto})
        return render(request, self.template_name, {"gruppo": gruppo, "form": form})

    def post(self, request, codice):
        gruppo = get_object_or_404(Gruppo, pk=codice)
        form = GruppoRiattivaForm(request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {"gruppo": gruppo, "form": form})
        try:
            riattiva_gruppo(
                utente=request.user,
                gruppo=gruppo,
                anno_scout=form.cleaned_data["anno_scout"],
                motivo=form.cleaned_data["motivo"],
            )
        except (PermissionDenied, ValidationError) as exc:
            form.add_error(None, messaggio_utente(exc))
            return render(request, self.template_name, {"gruppo": gruppo, "form": form})
        messages.success(request, "Gruppo riattivato.")
        return redirect(reverse("organizzazione:gruppo_lista"))


class GruppoGestioneView(BreadcrumbExtraMixin, LoginRequiredMixin, View):
    """Perimetro per-oggetto (D-35), non esprimibile con `RuoloRequiredMixin`
    (che filtra solo per tipo di ruolo, mai per gruppo specifico)."""

    template_name = "organizzazione/gruppo_gestione.html"

    @classmethod
    def breadcrumb_extra(cls, request):
        codice = request.resolver_match.kwargs.get("codice")
        gruppo = Gruppo.objects.filter(pk=codice).first()
        return [
            {"label": "Gruppi"},
            {"label": gruppo.nome if gruppo else codice},
            {"label": "Gestione"},
        ]

    def _pagina(self, request, gruppo, form):
        # `form.initial` è il valore salvato: `gruppo` può avere già quello nuovo.
        contesto = {
            "gruppo": gruppo,
            "form": form,
            "iban_da_correggere": iban_da_correggere(form.initial["iban"]),
        }
        return render(request, self.template_name, contesto)

    def get(self, request, codice):
        gruppo = get_object_or_404(Gruppo, pk=codice)
        verifica_ruolo_gestione_dati_gruppo(request.user, gruppo)
        form = GruppoModificaForm(instance=gruppo)
        return self._pagina(request, gruppo, form)

    @method_decorator(sensitive_post_parameters("iban"))
    def post(self, request, codice):
        gruppo = get_object_or_404(Gruppo, pk=codice)
        verifica_ruolo_gestione_dati_gruppo(request.user, gruppo)
        form = GruppoModificaForm(request.POST, instance=gruppo)
        if not form.is_valid():
            return self._pagina(request, gruppo, form)
        try:
            modifica_dati_gruppo(utente=request.user, gruppo=gruppo, **form.cleaned_data)
        except (PermissionDenied, ValidationError) as exc:
            form.add_error(None, messaggio_utente(exc))
            return self._pagina(request, gruppo, form)
        messages.success(request, "Dati del gruppo aggiornati.")
        return redirect(reverse("organizzazione:gruppo_gestione", args=[gruppo.codice]))


class AllowlistListaView(RuoloRequiredMixin, ListView):
    ruoli_ammessi = RUOLI_GESTIONE_GRUPPI
    template_name = "organizzazione/allowlist_lista.html"
    context_object_name = "voci"

    def get_queryset(self):
        return AllowlistGruppo.objects.all()

    def get_context_data(self, **kwargs):
        contesto = super().get_context_data(**kwargs)
        pk_candidati = {c.voce.pk for c in candidati_invito_massivo()}
        # Stesso match per email (case-insensitive) già usato in
        # candidati_invito_massivo(), qui serve la data e non solo il booleano.
        ultimo_accesso_per_email = {
            email.lower(): last_login
            for email, last_login in Utente.objects.filter(last_login__isnull=False).values_list(
                "email", "last_login"
            )
        }
        # Precalcolato qui: il template non può richiamare pk in un set con
        # una lookup diretta su un oggetto, serve un attributo per riga.
        for voce in contesto["voci"]:
            voce.mai_effettuato_accesso = voce.pk in pk_candidati
            voce.ultimo_accesso = ultimo_accesso_per_email.get(voce.email.lower())
        contesto["numero_candidati"] = len(pk_candidati)
        return contesto


class AllowlistInvitoMassivoView(RuoloRequiredMixin, View):
    """Invio massivo dell'invito OTP (D-20) alle voci allowlist mai accedute
    (D-24: solo se il gruppo è ancora attivo). Nessuna vista GET separata:
    la selezione avviene direttamente in `AllowlistListaView`, il POST è già
    la conferma esplicita."""

    ruoli_ammessi = RUOLI_GESTIONE_GRUPPI

    def post(self, request):
        pk_selezionati = set(interi_validi(request.POST.getlist("voce_id")))
        # Ri-derivato qui, non fidandosi delle sole checkbox: un indirizzo
        # potrebbe aver effettuato l'accesso fra il caricamento della pagina
        # e l'invio del form.
        da_invitare = [c for c in candidati_invito_massivo() if c.voce.pk in pk_selezionati]
        if not da_invitare:
            messages.warning(request, "Nessun destinatario selezionato o ancora invitabile.")
            return redirect(reverse("organizzazione:allowlist_lista"))

        try:
            risultati = invia_inviti_multipli(
                [{"email": c.voce.email, "gruppo": c.gruppo} for c in da_invitare],
                creato_da=request.user,
            )
        except ValidationError as errore:
            messages.error(request, " ".join(errore.messages))
            return redirect(reverse("organizzazione:allowlist_lista"))
        successi = sum(1 for _, esito, _ in risultati if esito)
        falliti = [email for email, esito, _ in risultati if not esito]
        if successi:
            messages.success(request, f"Invito inviato a {successi} indirizzo/i.")
        if falliti:
            messages.error(request, f"Invio fallito per: {', '.join(falliti)}.")
        return redirect(reverse("organizzazione:allowlist_lista"))


class AllowlistCreaView(PercorsoMixin, RuoloRequiredMixin, View):
    percorso = (*_ALLOWLIST, ("Nuova voce allowlist",))
    ruoli_ammessi = RUOLI_GESTIONE_GRUPPI
    template_name = "organizzazione/allowlist_crea.html"

    def get(self, request):
        return render(request, self.template_name, {"form": AllowlistCreaForm()})

    def post(self, request):
        form = AllowlistCreaForm(request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form})
        try:
            crea_voce_allowlist(utente=request.user, **form.cleaned_data)
        except (PermissionDenied, ValidationError) as exc:
            form.add_error(None, messaggio_utente(exc))
            return render(request, self.template_name, {"form": form})
        messages.success(request, "Voce allowlist creata.")
        return redirect(reverse("organizzazione:allowlist_lista"))


class AllowlistEliminaView(PercorsoMixin, RuoloRequiredMixin, View):
    percorso = (*_ALLOWLIST, ("Elimina voce allowlist",))
    ruoli_ammessi = RUOLI_GESTIONE_GRUPPI
    template_name = "organizzazione/allowlist_elimina.html"

    def get(self, request, pk):
        voce = get_object_or_404(AllowlistGruppo, pk=pk)
        return render(request, self.template_name, {"voce": voce})

    def post(self, request, pk):
        voce = get_object_or_404(AllowlistGruppo, pk=pk)
        try:
            elimina_voce_allowlist(utente=request.user, voce=voce)
        except PermissionDenied as exc:
            messages.error(request, messaggio_utente(exc))
            return render(request, self.template_name, {"voce": voce})
        messages.success(request, "Voce allowlist eliminata.")
        return redirect(reverse("organizzazione:allowlist_lista"))
