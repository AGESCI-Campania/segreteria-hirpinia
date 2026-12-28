from __future__ import annotations

from itertools import groupby

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.utils.text import slugify
from django.views import View
from django.views.decorators.cache import never_cache

from apps.core.messaggi import messaggio_utente
from apps.organizzazione.models import anno_scout_corrente, anno_scout_del

from .. import avvisi_email, calendario, presenze, riunioni
from ..documenti import ha_convocazione
from ..forms import AppuntamentoForm, EventoForm, RiunioneForm
from ..models import Appuntamento, Organo, StatoAppuntamento, TipoAppuntamento, TipoCalendario
from ..permessi import organi_visibili, puo_gestire
from ..verbali import puo_vedere_verbale, verbale_della
from .comuni import AccedeAlModuloMixin, url_organo


def anno_richiesto(request, appuntamenti) -> tuple[int, list[tuple[int, str]]]:
    """Anno scelto e anni con almeno un appuntamento, più il corrente."""
    corrente = anno_scout_corrente()
    primo = appuntamenti.order_by("inizio").first()
    ultimo = appuntamenti.order_by("-inizio").first()
    anni = {corrente}
    if primo is not None and ultimo is not None:
        anni |= set(range(anno_scout_del(primo.giorno), anno_scout_del(ultimo.giorno) + 1))
    try:
        anno = int(request.GET.get("anno", ""))
    except ValueError:
        anno = corrente
    return (
        anno if anno in anni else corrente,
        [(a, f"{a - 1}/{a}") for a in sorted(anni, reverse=True)],
    )


class CalendarioView(AccedeAlModuloMixin, View):
    """Tutti gli appuntamenti che l'utente può vedere, mese per mese."""

    titolo_breadcrumb = "Calendario di Zona"

    def get(self, request):
        organi = organi_visibili(self.utente)
        scelto = organi.filter(pk=_intero(request.GET.get("pattuglia"))).first()
        appuntamenti = riunioni.appuntamenti_visibili(self.utente)
        anno, anni = anno_richiesto(request, appuntamenti)
        if scelto is not None:
            appuntamenti = appuntamenti.filter(organo=scelto)
        elenco = list(riunioni.dell_anno(appuntamenti, anno))
        mesi = [
            (giorno, list(gruppo))
            for giorno, gruppo in groupby(elenco, key=lambda a: a.giorno.replace(day=1))
        ]
        return render(
            request,
            "pattuglie/calendario.html",
            {
                "mesi": mesi,
                "organi": organi,
                "scelto": scelto,
                "anno": anno,
                "anni": anni,
                "oggi": timezone.localdate(),
            },
        )


class LinkCalendarioView(AccedeAlModuloMixin, View):
    """Crea o revoca i link personali, uno per calendario. Un link si vede solo nella
    risposta che lo crea."""

    titolo_breadcrumb = "I tuoi link al calendario"

    @method_decorator(never_cache)
    def dispatch(self, request, *args, **kwargs):
        return super().dispatch(request, *args, **kwargs)

    def _pagina(self, request, creato: str = "", link: str = ""):
        attivi = calendario.token_validi(self.utente)
        contesto: dict[str, object] = {
            "schede": [
                {"tipo": tipo, "attivo": attivi.get(tipo), "creato": tipo == creato}
                for tipo in calendario.calendari_visibili(self.utente)
            ]
        }
        if link:
            contesto["link"] = link
            contesto["link_iphone"] = calendario.link_iphone(link)
            contesto["link_google"] = calendario.link_google(link)
        return render(request, "pattuglie/calendario_link.html", contesto)

    def get(self, request):
        return self._pagina(request)

    def post(self, request):
        richiesto = request.POST.get("revoca") or request.POST.get("crea")
        if richiesto not in calendario.calendari_visibili(self.utente):
            raise Http404
        tipo = TipoCalendario(richiesto)
        if "revoca" in request.POST:
            calendario.revoca_token(self.utente, tipo)
            messages.success(request, f"Il link «{tipo.label}» non funziona più.")
            return redirect("pattuglie:calendario_link")
        try:
            link = calendario.crea_link(request, tipo)
        except PermissionDenied:
            messages.error(request, "Il link si crea solo dal proprio account.")
            return redirect("pattuglie:calendario_link")
        return self._pagina(request, tipo, link)


class IcalView(View):
    """Senza login: i calendari non sanno autenticarsi. Un token sconosciuto,
    revocato o di chi non ha più accesso dà lo stesso 404."""

    @method_decorator(never_cache)
    def get(self, request, token):
        trovato = calendario.trova_token(token)
        if trovato is None:
            raise Http404
        tipo = TipoCalendario(trovato.calendario)
        testo = calendario.ical_per(trovato.utente, tipo)
        risposta = HttpResponse(testo, content_type="text/calendar")
        risposta["Content-Disposition"] = f'inline; filename="{slugify(tipo.label)}.ics"'
        risposta["X-Robots-Tag"] = "noindex"
        return risposta


def _intero(valore: str | None) -> int:
    return int(valore) if valore and valore.isdecimal() else 0


class AppuntamentoFormView(AccedeAlModuloMixin, View):
    """Creazione e modifica, di riunioni ed eventi. Se gli orari si sovrappongono
    a un altro appuntamento lo si dice, e serve una seconda conferma."""

    template_name = "pattuglie/appuntamento_form.html"

    def _gestibile(self, organo: Organo) -> Organo:
        if not puo_gestire(self.utente, organo):
            raise PermissionDenied
        return organo

    def _classe(self, tipo: str) -> type[RiunioneForm] | type[EventoForm]:
        return RiunioneForm if tipo == TipoAppuntamento.RIUNIONE else EventoForm

    def _argomenti(self, tipo: str, organo: Organo) -> dict:
        if tipo == TipoAppuntamento.RIUNIONE:
            return {"predefiniti": riunioni.punti_predefiniti(organo)}
        return {}

    def _pagina(self, request, form, appuntamento: Appuntamento, sovrapposti=()):
        visibili = set(organi_visibili(self.utente).values_list("pk", flat=True))
        return render(
            request,
            self.template_name,
            {
                "form": form,
                "appuntamento": appuntamento,
                "organo": appuntamento.organo,
                "sovrapposti": [
                    (
                        f"{a.titolo} — {a.organo.nome}, {a.quando}"
                        if a.organo_id in visibili
                        else f"Un altro appuntamento di Zona, {a.quando}"
                    )
                    for a in sovrapposti
                ],
                "url_annulla": url_organo(appuntamento.organo),
            },
        )

    def _salva(self, request, form: AppuntamentoForm, appuntamento: Appuntamento):
        nuovo = appuntamento.pk is None
        if not form.is_valid():
            return self._pagina(request, form, appuntamento)
        for campo, valore in form.valori().items():
            setattr(appuntamento, campo, valore)
        sovrapposti = riunioni.sovrapposizioni(
            appuntamento.inizio, appuntamento.fine, escluso=appuntamento.pk
        )
        if sovrapposti and "conferma" not in request.POST:
            return self._pagina(request, form, appuntamento, sovrapposti)
        try:
            riunioni.salva(self.utente, appuntamento, form.cleaned_data.get("punti", []))
        except ValidationError as exc:
            form.add_error(None, messaggio_utente(exc))
            return self._pagina(request, form, appuntamento)
        self.dopo_salvataggio(request, appuntamento, nuovo)
        return redirect("pattuglie:appuntamento", pk=appuntamento.pk)

    def dopo_salvataggio(self, request, appuntamento: Appuntamento, nuovo: bool) -> None:
        messages.success(request, "Appuntamento in calendario." if nuovo else "Modifiche salvate.")


class AppuntamentoCreaView(AppuntamentoFormView):
    titolo_breadcrumb = "Nuovo appuntamento"

    def _nuovo(self, pk, tipo) -> Appuntamento:
        organo = self._gestibile(self.organo_visibile(pk=pk))
        return Appuntamento(organo=organo, tipo=tipo.upper())

    def get(self, request, pk, tipo):
        appuntamento = self._nuovo(pk, tipo)
        form = self._classe(appuntamento.tipo)(
            **self._argomenti(appuntamento.tipo, appuntamento.organo)
        )
        return self._pagina(request, form, appuntamento)

    def post(self, request, pk, tipo):
        appuntamento = self._nuovo(pk, tipo)
        form = self._classe(appuntamento.tipo)(
            request.POST, **self._argomenti(appuntamento.tipo, appuntamento.organo)
        )
        return self._salva(request, form, appuntamento)


class AppuntamentoModificaView(AppuntamentoFormView):
    titolo_breadcrumb = "Modifica appuntamento"

    def _esistente(self, pk) -> Appuntamento:
        appuntamento = get_object_or_404(riunioni.appuntamenti_visibili(self.utente), pk=pk)
        self._gestibile(appuntamento.organo)
        return appuntamento

    def get(self, request, pk):
        a = self._esistente(pk)
        classe, argomenti = self._classe(a.tipo), self._argomenti(a.tipo, a.organo)
        iniziali = classe.iniziali(a, argomenti.get("predefiniti", []))
        return self._pagina(request, classe(initial=iniziali, **argomenti), a)

    def post(self, request, pk):
        a = self._esistente(pk)
        form = self._classe(a.tipo)(request.POST, **self._argomenti(a.tipo, a.organo))
        return self._salva(request, form, a)


class SuAppuntamentoMixin(AccedeAlModuloMixin):
    def appuntamento(self, pk) -> Appuntamento:
        return get_object_or_404(riunioni.appuntamenti_visibili(self.utente), pk=pk)

    def esegui(self, request, pk, azione, messaggio: str):
        appuntamento = self.appuntamento(pk)
        try:
            azione(appuntamento)
        except (PermissionDenied, ValidationError) as exc:
            messages.error(request, messaggio_utente(exc))
        else:
            messages.success(request, messaggio)
        return redirect("pattuglie:appuntamento", pk=pk)


class AppuntamentoView(SuAppuntamentoMixin, View):
    titolo_breadcrumb = "Appuntamento"

    def contesto(self, a: Appuntamento) -> dict:
        gestisce = puo_gestire(self.utente, a.organo)
        visibili = presenze.effettive(
            presenze.presenze_visibili(self.utente).filter(appuntamento=a)
        )
        esiti = {e.presenza.capo_id: e for e in visibili}
        verbale = verbale_della(a) if a.e_riunione else None
        if verbale is not None and not puo_vedere_verbale(self.utente, verbale):
            verbale = None
        tutte = presenze.effettive(a.presenze.select_related("capo", "appuntamento__organo"))
        return {
            "a": a,
            "verbale": verbale,
            # I nomi stanno nel verbale di pattuglia, che leggono tutti.
            "nel_verbale": verbale is not None and a.organo.e_pattuglia and bool(tutte),
            "presenti_nel_verbale": [e for e in tutte if e.presente],
            "assenti_nel_verbale": [e for e in tutte if not e.presente],
            "email": avvisi_email.riepilogo(a) if gestisce else [],
            "senza_email": avvisi_email.senza_email(a) if gestisce and a.e_riunione else [],
            "si_convoca": gestisce
            and a.e_riunione
            and a.stato == StatoAppuntamento.CONVOCATA
            and a.inizio > timezone.now(),
            "capigruppo": (
                avvisi_email.capigruppo_interessati(a) if gestisce and verbale is not None else []
            ),
            "ha_convocazione": a.e_riunione and ha_convocazione(a.organo),
            "organo": a.organo,
            "url_organo": url_organo(a.organo),
            "puo_gestire": gestisce,
            "presenze": visibili,
            "quanti_convocati": a.presenze.count(),
            "quanti_presenti": sum(e.presente for e in tutte),
            "da_segnare": (
                [
                    (
                        capo,
                        esiti[capo.pk].presenza.esito if capo.pk in esiti else "",
                        esiti.get(capo.pk),
                    )
                    for capo in presenze.convocati(a)
                ]
                if gestisce
                and a.e_riunione
                and not a.annullata
                and a.giorno <= timezone.localdate()
                else []
            ),
        }

    def get(self, request, pk):
        return render(request, "pattuglie/appuntamento.html", self.contesto(self.appuntamento(pk)))


class PresenzeSegnaView(SuAppuntamentoMixin, View):
    def post(self, request, pk):
        if not self.appuntamento(pk).e_riunione:
            raise Http404
        esiti = {
            nome.removeprefix("esito_"): valore
            for nome, valore in request.POST.items()
            if nome.startswith("esito_")
        }
        return self.esegui(
            request,
            pk,
            lambda a: presenze.segna(self.utente, a, esiti),
            "Presenze registrate.",
        )


class ConvocazioneInviaView(SuAppuntamentoMixin, View):
    def post(self, request, pk):
        return self.esegui(
            request,
            pk,
            lambda a: avvisi_email.invia_convocazione(self.utente, a),
            "Convocazione in partenza: le email arrivano nei prossimi minuti.",
        )


class AppuntamentoAnnullaView(SuAppuntamentoMixin, View):
    def post(self, request, pk):
        return self.esegui(
            request, pk, lambda a: riunioni.annulla(self.utente, a), "Appuntamento annullato."
        )


class AppuntamentoRipristinaView(SuAppuntamentoMixin, View):
    def post(self, request, pk):
        return self.esegui(
            request, pk, lambda a: riunioni.ripristina(self.utente, a), "Appuntamento ripristinato."
        )
