from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.templatetags.static import static
from django.urls import reverse
from django.views import View
from django.views.generic import ListView, TemplateView

from apps.accounts.mixins import RuoloRequiredMixin
from apps.accounts.models import Ruolo, Utente
from apps.pattuglie import mailing_list
from apps.pattuglie import modulo as modulo_pattuglie

from .forms import (
    CAMPI_MAILING_LIST,
    CaricaImmagineTemplateEmailForm,
    ImpostazioniPiattaformaForm,
    TemplateEmailForm,
)
from .invio_email import comporre_contenuto, invia_email_template, sanifica_html
from .mixins import BreadcrumbExtraMixin
from .models import (
    CODICI_PATTUGLIE,
    ImmagineTemplateEmail,
    ImpostazioniPiattaforma,
    TemplateEmail,
)
from .template_email import VARIABILI_GLOBALI, VARIABILI_PER_CODICE, contesto_esempio

RUOLI_GESTIONE_IMPOSTAZIONI = frozenset({Ruolo.Tipo.ADMIN, Ruolo.Tipo.SEGRETERIA, Ruolo.Tipo.RDZ})

DIMENSIONE_MASSIMA_IMMAGINE_BYTES = 5 * 1024 * 1024


def template_email_in_uso():
    """Senza quelli del modulo Pattuglie quando è spento."""
    if modulo_pattuglie.attivo():
        return TemplateEmail.objects.all()
    return TemplateEmail.objects.exclude(codice__in=CODICI_PATTUGLIE)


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


class PrivacyPolicyView(TemplateView):
    """Pubblica, senza login: linkata dal footer mostrato anche pre-login."""

    template_name = "core/privacy.html"


class ImpostazioniPiattaformaView(RuoloRequiredMixin, View):
    # D-11: stesso perimetro dei parametri di campagna, esclusi i delegati.
    ruoli_ammessi = RUOLI_GESTIONE_IMPOSTAZIONI
    ruoli_ammessi_solo_diretti = True
    template_name = "core/impostazioni.html"

    def _pagina(self, request, form):
        contesto = {"form": form, "ruoli_da_nomina": modulo_pattuglie.persone_con_ruolo_da_nomina()}
        return render(request, self.template_name, contesto)

    def get(self, request):
        return self._pagina(
            request, ImpostazioniPiattaformaForm(instance=ImpostazioniPiattaforma.corrente())
        )

    @transaction.atomic
    def post(self, request):
        form = ImpostazioniPiattaformaForm(
            request.POST, instance=ImpostazioniPiattaforma.corrente()
        )
        if not form.is_valid():
            return self._pagina(request, form)
        prima = ImpostazioniPiattaforma.corrente()
        if any(getattr(prima, c) != getattr(form.instance, c) for c in CAMPI_MAILING_LIST):
            mailing_list.verifica_cambio_impostazioni(request)
        if "modulo_pattuglie_attivo" in form.changed_data:
            try:
                modulo_pattuglie.imposta(
                    request, acceso=form.cleaned_data["modulo_pattuglie_attivo"]
                )
            except ValidationError as errore:
                form.add_error("modulo_pattuglie_attivo", errore)
                return self._pagina(request, form)
        form.save()
        messages.success(request, "Impostazioni aggiornate.")
        return redirect(reverse("core:impostazioni"))


class TemplateEmailListaView(BreadcrumbExtraMixin, RuoloRequiredMixin, ListView):
    ruoli_ammessi = RUOLI_GESTIONE_IMPOSTAZIONI
    ruoli_ammessi_solo_diretti = True
    template_name = "core/template_email_lista.html"
    context_object_name = "template_email"

    @classmethod
    def breadcrumb_extra(cls, request):
        return [
            {"label": "Amministrazione"},
            {"label": "Impostazioni", "url": reverse("core:impostazioni")},
            {"label": "Template email"},
        ]

    def get_queryset(self):
        return template_email_in_uso()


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
            {"label": "Template email", "url": reverse("core:template_email_lista")},
            {"label": "Modifica template"},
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
    perimetro di `ImpostazioniPiattaformaView`, mai un accesso pubblico. A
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
