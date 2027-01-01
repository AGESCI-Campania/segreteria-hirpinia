from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.forms import ModelForm
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.templatetags.static import static
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View
from django.views.generic import TemplateView

from apps.accounts.mixins import RuoloRequiredMixin
from apps.accounts.models import Utente

from . import novita
from .forms import CaricaImmagineTemplateEmailForm, TemplateEmailForm
from .impostazioni import (
    RUOLI_GESTIONE_IMPOSTAZIONI,
    SEZIONI,
    indirizzo_sezione,
    sezioni_consentite,
    template_email_in_uso,
)
from .invio_email import comporre_contenuto, invia_email_template, sanifica_html
from .mixins import BreadcrumbExtraMixin
from .models import ImmagineTemplateEmail, TemplateEmail
from .template_email import VARIABILI_GLOBALI, VARIABILI_PER_CODICE, contesto_esempio
from .versione import versione_app

DIMENSIONE_MASSIMA_IMMAGINE_BYTES = 5 * 1024 * 1024


class HomeView(LoginRequiredMixin, TemplateView):
    template_name = "core/home.html"

    def get_context_data(self, **kwargs):
        # Importato qui: da_fare usa tutti i moduli, che a loro volta usano apps.core.
        from apps.core import da_fare

        contesto = super().get_context_data(**kwargs)
        assert isinstance(self.request.user, Utente)
        contesto["da_fare"] = da_fare.voci(self.request.user)
        contesto["prossimi_appuntamenti"] = da_fare.prossimi_appuntamenti(self.request.user)
        return contesto


class ManifestView(View):
    """Il manifest che rende il sito installabile sul telefono: pubblico e senza dati. Solo
    online, per decisione di Andrea: nessun service worker."""

    def get(self, request):
        def icona(nome: str, lato: int, **extra) -> dict:
            misura = f"{lato}x{lato}"
            return {"src": static(f"pwa/{nome}.png"), "sizes": misura, "type": "image/png"} | extra

        manifest = {
            "id": "/",
            "name": "Segreteria Hirpinia",
            "short_name": "Segreteria",
            "description": "Piattaforma di segreteria della AGESCI Zona Hirpinia",
            "lang": "it",
            "start_url": reverse("core:home"),
            "scope": "/",
            "display": "standalone",
            "background_color": "#ffffff",
            "theme_color": "#7a1e99",
            "icons": [
                icona("icona-192", 192),
                icona("icona-512", 512),
                icona("icona-192-maskable", 192, purpose="maskable"),
                icona("icona-512-maskable", 512, purpose="maskable"),
            ],
        }
        risposta = JsonResponse(manifest, content_type="application/manifest+json")
        risposta["Cache-Control"] = "public, max-age=3600"
        return risposta


class VersioneView(View):
    """La versione in uso, per le pagine rimaste aperte (`static/js/aggiornamento.js`). Pubblica:
    il browser la chiede senza cookie, così il controllo non allunga la sessione."""

    def get(self, request):
        risposta = JsonResponse({"versione": versione_app()})
        risposta["Cache-Control"] = "no-store"
        return risposta


class NovitaLetteView(LoginRequiredMixin, View):
    """«Ho capito» e il pulsante di una novità: segnano come letti i messaggi mostrati."""

    def post(self, request):
        novita.segna_lette(request.user, request.POST.getlist("codice"))
        pagina = novita.pagina(request.user, request.POST.get("vai", ""))
        prossima = pagina or request.POST.get("next", "")
        if not url_has_allowed_host_and_scheme(
            prossima, allowed_hosts={request.get_host()}, require_https=request.is_secure()
        ):
            prossima = reverse("core:home")
        return HttpResponseRedirect(prossima)


class PrivacyPolicyView(TemplateView):
    """Pubblica, senza login: linkata dal footer mostrato anche pre-login."""

    template_name = "core/privacy.html"


class ImpostazioniView(LoginRequiredMixin, UserPassesTestMixin, View):
    """Una sezione per modulo (`impostazioni.SEZIONI`), ognuna con il suo form e il suo
    «Salva». Ciascuno vede e salva solo le sue: a chi non ne ha nessuna, 403."""

    request: HttpRequest
    template_name = "core/impostazioni.html"

    def test_func(self) -> bool:
        assert isinstance(self.request.user, Utente)
        self.sezioni = sezioni_consentite(self.request.user)
        return bool(self.sezioni)

    def _pagina(self, aperta: str = "", con_errori: ModelForm | None = None) -> HttpResponse:
        utente = self.request.user
        assert isinstance(utente, Utente)
        voci = []
        for sezione in self.sezioni:
            attuali = sezione.modello.corrente()
            form = con_errori if sezione.codice == aperta else None
            voci.append(
                {
                    "sezione": sezione,
                    "aperta": sezione.codice == aperta or len(self.sezioni) == 1,
                    # Lo stato viene dai valori salvati, non da quelli rifiutati.
                    "stato": sezione.stato(attuali),
                    "attuali": attuali,
                    "form": form or sezione.crea_form(utente, instance=attuali),
                    **sezione.contesto(),
                }
            )
        contesto = {"voci": voci, "messaggi_nella_sezione": any(v["aperta"] for v in voci)}
        return render(self.request, self.template_name, contesto)

    def get(self, request):
        return self._pagina(request.GET.get("sezione", ""))

    @transaction.atomic
    def post(self, request):
        codice = request.POST.get("sezione", "")
        if codice not in {s.codice for s in SEZIONI}:
            raise Http404("Sezione sconosciuta.")
        sezione = next((s for s in self.sezioni if s.codice == codice), None)
        if sezione is None:
            raise PermissionDenied("Non puoi modificare queste impostazioni.")
        form = sezione.crea_form(request.user, request.POST, instance=sezione.modello.corrente())
        if form.is_valid():
            try:
                sezione.salva(request, form)
            except ValidationError as errore:
                form.add_error(None, errore)
            else:
                messages.success(request, f"Impostazioni salvate: {sezione.titolo}.")
                # Il parametro riapre la sezione anche senza JavaScript.
                pagina = reverse("core:impostazioni")
                return HttpResponseRedirect(f"{pagina}?sezione={codice}#{codice}")
        return self._pagina(codice, form)


class TemplateEmailListaView(RuoloRequiredMixin, View):
    """L'elenco sta nella sezione «Email» delle impostazioni: qui resta l'indirizzo."""

    ruoli_ammessi = RUOLI_GESTIONE_IMPOSTAZIONI
    ruoli_ammessi_solo_diretti = True

    def get(self, request):
        return HttpResponseRedirect(indirizzo_sezione("email"))


class TemplateEmailModificaView(BreadcrumbExtraMixin, RuoloRequiredMixin, View):
    """Anteprima e invio di test (M8.4) riusano lo stesso motore di
    sostituzione/sanitizzazione di `invia_email_template` — nessun percorso
    di invio parallelo. `codice` non è mai modificabile da qui (M8.1)."""

    ruoli_ammessi = RUOLI_GESTIONE_IMPOSTAZIONI
    ruoli_ammessi_solo_diretti = True
    template_name = "core/template_email_modifica.html"

    @classmethod
    def breadcrumb_extra(cls, request):
        return [
            {"label": "Amministrazione"},
            {"label": "Impostazioni", "url": reverse("core:impostazioni")},
            {"label": "Testi delle email", "url": indirizzo_sezione("email")},
            {"label": "Modifica"},
        ]

    def _contesto_pagina(self, template: TemplateEmail, form: TemplateEmailForm, **extra) -> dict:
        contesto = {
            "template": template,
            "form": form,
            "variabili": VARIABILI_PER_CODICE.get(template.codice, []),
            "variabili_globali": VARIABILI_GLOBALI,
        }
        contesto.update(extra)
        return contesto

    def get(self, request, pk):
        template = get_object_or_404(template_email_in_uso(), pk=pk)
        form = TemplateEmailForm(instance=template)
        return render(request, self.template_name, self._contesto_pagina(template, form))

    def post(self, request, pk):
        template = get_object_or_404(template_email_in_uso(), pk=pk)
        form = TemplateEmailForm(request.POST, instance=template)
        azione = request.POST.get("azione", "salva")

        if not form.is_valid():
            return render(request, self.template_name, self._contesto_pagina(template, form))

        contesto_di_esempio = contesto_esempio(template.codice)

        if azione == "anteprima":
            oggetto, corpo_testo, corpo_html = comporre_contenuto(
                oggetto=form.cleaned_data["oggetto"],
                corpo_testo=form.cleaned_data["corpo_testo"],
                corpo_html=form.cleaned_data["corpo_html"],
                contesto=contesto_di_esempio,
            )
            anteprima = {
                "oggetto": oggetto,
                "corpo_testo": corpo_testo,
                "corpo_html": sanifica_html(corpo_html),
            }
            return render(
                request,
                self.template_name,
                self._contesto_pagina(template, form, anteprima=anteprima),
            )

        form.save()

        if azione == "test":
            invia_email_template(
                codice_template=template.codice,
                destinatari=[request.user.email],
                contesto=contesto_di_esempio,
            )
            messages.success(request, f"Email di test inviata a {request.user.email}.")
        else:
            messages.success(request, "Template aggiornato.")
        return redirect(reverse("core:template_email_modifica", args=[template.pk]))


class CaricaImmagineTemplateEmailView(RuoloRequiredMixin, View):
    """Upload immagini per l'editor Rich Text (M-tabelle-immagini): stesso
    perimetro della sezione «Email» delle impostazioni, mai un accesso pubblico. A
    differenza delle altre `FileField` del progetto, qui `.url` è pensato per
    essere pubblico (i client email dei destinatari lo scaricano senza
    sessione Django) — vedi `ImmagineTemplateEmail`."""

    ruoli_ammessi = RUOLI_GESTIONE_IMPOSTAZIONI
    ruoli_ammessi_solo_diretti = True

    def post(self, request):
        file = request.FILES.get("file")
        if file is not None and file.size > DIMENSIONE_MASSIMA_IMMAGINE_BYTES:
            return JsonResponse({"error": "File troppo grande (max 5 MB)."}, status=400)

        # forms.ImageField (non il campo modello) verifica davvero il
        # contenuto con Pillow: Model.full_clean() da solo non lo farebbe.
        form = CaricaImmagineTemplateEmailForm(request.POST, request.FILES)
        if not form.is_valid():
            errori = "; ".join(form.errors.get("file", ["File non valido."]))
            return JsonResponse({"error": errori}, status=400)

        immagine = ImmagineTemplateEmail.objects.create(
            file=form.cleaned_data["file"], caricata_da=request.user
        )
        return JsonResponse({"location": f"{settings.SITE_URL}{immagine.file.url}"})
