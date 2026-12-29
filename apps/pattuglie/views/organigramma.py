from __future__ import annotations

import datetime

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404, HttpRequest, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views import View

from apps.accounts.models import Utente
from apps.anagrafica.models import Capo
from apps.core.messaggi import messaggio_utente
from apps.core.mixins import BreadcrumbExtraMixin
from apps.organizzazione.models import anno_scout_corrente

from .. import durata, nomine, organigramma
from ..forms import CessaForm, DelegaForm, IncaricoZonaForm, NominaForm, ScadenzaForm
from ..models import AreaIncarico, IncaricoZona, NominaZona, Posto
from ..permessi import puo_gestire_organigramma, puo_vedere_organigramma
from ..ricerca import cerca_capi


class VedeOrganigrammaMixin(LoginRequiredMixin, UserPassesTestMixin):
    request: HttpRequest

    def test_func(self) -> bool:
        assert isinstance(self.request.user, Utente)
        return puo_vedere_organigramma(self.request.user)


class GestisceOrganigrammaMixin(BreadcrumbExtraMixin, LoginRequiredMixin, UserPassesTestMixin):
    request: HttpRequest
    titolo_breadcrumb = "Incarico"

    def test_func(self) -> bool:
        assert isinstance(self.request.user, Utente)
        return puo_gestire_organigramma(self.request.user)

    @classmethod
    def breadcrumb_extra(cls, request):
        return [
            {"label": "Moduli"},
            {"label": "Pattuglie e Consiglio", "url": reverse("pattuglie:panoramica")},
            {"label": "Organigramma", "url": reverse("pattuglie:organigramma")},
            {"label": cls.titolo_breadcrumb},
        ]


def _url_organigramma(anno: int) -> str:
    return f"{reverse('pattuglie:organigramma')}?anno={anno}"


def _anno_richiesto(valore: str | None) -> int:
    """Anni con un organigramma, più il corrente e il prossimo da preparare."""
    corrente = anno_scout_corrente()
    try:
        anno = int(valore) if valore else corrente
    except ValueError:
        return corrente
    return anno if anno in _anni_disponibili() else corrente


def _anni_disponibili() -> list[int]:
    corrente = anno_scout_corrente()
    esistenti = set(IncaricoZona.objects.order_by().values_list("anno_scout", flat=True).distinct())
    return sorted(esistenti | {corrente, corrente + 1}, reverse=True)


# Nel modulo i due campi del modello sono una domanda sola.
CAMPI_RINOMINATI = {"diarchia": "quante_persone", "piu_persone": "quante_persone"}


def _errori_nel_form(form, exc: ValidationError) -> None:
    if hasattr(exc, "error_dict"):
        for campo, errori in exc.message_dict.items():
            campo = CAMPI_RINOMINATI.get(campo, campo)
            form.add_error(campo if campo in form.fields else None, errori)
    else:
        form.add_error(None, exc.messages)


class OrganigrammaView(VedeOrganigrammaMixin, View):
    def get(self, request):
        anno = _anno_richiesto(request.GET.get("anno"))
        puo_gestire = puo_gestire_organigramma(request.user)
        organigramma.assicura_incarichi_fissi(anno)
        return render(
            request,
            "pattuglie/organigramma.html",
            {
                "anno": anno,
                "anni": [(a, f"{a - 1}/{a}") for a in _anni_disponibili()],
                "etichetta_anno": f"{anno - 1}/{anno}",
                "aree": organigramma.organigramma(anno, anche_future=puo_gestire),
                "puo_gestire": puo_gestire,
                "anno_da_copiare": organigramma.anno_da_copiare(anno) if puo_gestire else None,
            },
        )


class IncaricoCreaView(GestisceOrganigrammaMixin, View):
    titolo_breadcrumb = "Nuovo incarico"
    template_name = "pattuglie/incarico_form.html"
    form_class: type[IncaricoZonaForm | DelegaForm] = IncaricoZonaForm

    def _nuovo(self, anno) -> IncaricoZona:
        return IncaricoZona(anno_scout=anno)

    def _creato(self, request, incarico):
        messages.success(request, "Incarico creato. Ora puoi nominare gli incaricati.")
        return redirect("pattuglie:incarico", pk=incarico.pk)

    def _contesto(self, form, anno):
        return {"form": form, "anno": anno, "url_annulla": _url_organigramma(anno)}

    def get(self, request):
        anno = _anno_richiesto(request.GET.get("anno"))
        form = self.form_class(instance=self._nuovo(anno))
        return render(request, self.template_name, self._contesto(form, anno))

    def post(self, request):
        anno = _anno_richiesto(request.GET.get("anno"))
        form = self.form_class(request.POST, instance=self._nuovo(anno))
        if form.is_valid():
            try:
                incarico = organigramma.salva_incarico(request, form.instance)
            except ValidationError as exc:
                _errori_nel_form(form, exc)
            except PermissionDenied as exc:
                form.add_error(None, messaggio_utente(exc))
            else:
                return self._creato(request, incarico)
        return render(request, self.template_name, self._contesto(form, anno))


class DelegaCreaView(IncaricoCreaView):
    titolo_breadcrumb = "Nuova delega"
    template_name = "pattuglie/delega_form.html"
    form_class = DelegaForm

    def _nuovo(self, anno) -> IncaricoZona:
        return IncaricoZona(anno_scout=anno, area=AreaIncarico.DELEGHE, diarchia=False)

    def _creato(self, request, incarico):
        if len(incarico.posti) > 1:
            messages.success(request, "Delega creata. Ora puoi scegliere a chi affidarla.")
            return redirect("pattuglie:incarico", pk=incarico.pk)
        messages.success(request, "Delega creata. Ora scegli a chi affidarla.")
        return redirect("pattuglie:nomina", pk=incarico.pk, posto=incarico.posti[0].value)


class IncaricoDettaglioView(GestisceOrganigrammaMixin, View):
    titolo_breadcrumb = "Incarico"

    def get(self, request, pk):
        incarico = get_object_or_404(
            IncaricoZona.objects.prefetch_related("nomine__capo__utente"), pk=pk
        )
        casella = organigramma.casella(incarico)
        nomine_aperte = [n for p in casella.posti for n in [*p.in_carica, *p.prossime]]
        for n in nomine_aperte:
            n.si_chiudono = nomine.si_chiudono_con(n)
        correnti = {n.pk for n in nomine_aperte}
        return render(
            request,
            "pattuglie/incarico.html",
            {
                "incarico": incarico,
                "casella": casella,
                "oggi": timezone.localdate(),
                "anno_finito": nomine.fine_anno(incarico) < timezone.localdate(),
                "precedenti": [n for n in incarico.nomine.all() if n.pk not in correnti],
                "eliminabile": not incarico.fisso and not incarico.nomine.all(),
                "url_organigramma": _url_organigramma(incarico.anno_scout),
            },
        )


class IncaricoModificaView(GestisceOrganigrammaMixin, View):
    titolo_breadcrumb = "Modifica incarico"

    def _pagina(self, request, incarico, dati=None):
        """Il modulo e la pagina giusti: una delega ha i suoi."""
        if incarico.area == AreaIncarico.DELEGHE:
            return DelegaForm(dati, instance=incarico), "pattuglie/delega_form.html"
        return IncaricoZonaForm(dati, instance=incarico), "pattuglie/incarico_form.html"

    def _contesto(self, form, incarico):
        return {
            "form": form,
            "incarico": incarico,
            "anno": incarico.anno_scout,
            "url_annulla": reverse("pattuglie:incarico", args=[incarico.pk]),
        }

    def get(self, request, pk):
        incarico = get_object_or_404(IncaricoZona, pk=pk)
        form, pagina = self._pagina(request, incarico)
        return render(request, pagina, self._contesto(form, incarico))

    def post(self, request, pk):
        incarico = get_object_or_404(IncaricoZona, pk=pk)
        form, pagina = self._pagina(request, incarico, request.POST)
        if form.is_valid():
            try:
                organigramma.salva_incarico(request, form.instance)
            except ValidationError as exc:
                _errori_nel_form(form, exc)
            except PermissionDenied as exc:
                form.add_error(None, messaggio_utente(exc))
            else:
                delega = incarico.area == AreaIncarico.DELEGHE
                messages.success(
                    request, "Delega aggiornata." if delega else "Incarico aggiornato."
                )
                return redirect("pattuglie:incarico", pk=pk)
        return render(request, pagina, self._contesto(form, incarico))


class IncaricoEliminaView(GestisceOrganigrammaMixin, View):
    def post(self, request, pk):
        incarico = get_object_or_404(IncaricoZona, pk=pk)
        anno = incarico.anno_scout
        try:
            organigramma.elimina_incarico(request, incarico)
        except (PermissionDenied, ValidationError) as exc:
            messages.error(request, messaggio_utente(exc))
            return redirect("pattuglie:incarico", pk=pk)
        messages.success(request, "Incarico eliminato.")
        return redirect(_url_organigramma(anno))


class AnnoDuplicaView(GestisceOrganigrammaMixin, View):
    def post(self, request):
        anno = _anno_richiesto(request.POST.get("anno"))
        try:
            quanti = organigramma.duplica_anno(request, anno)
        except (PermissionDenied, ValidationError) as exc:
            messages.error(request, messaggio_utente(exc))
        else:
            messages.success(
                request, f"Incarichi copiati: {quanti}. Restano da nominare gli incaricati."
            )
        return redirect(_url_organigramma(anno))


class NominaView(GestisceOrganigrammaMixin, View):
    """Due passi nella stessa pagina: la scelta della persona, poi il controllo
    con blocchi, avvisi e accessi. Si scrive solo alla conferma."""

    titolo_breadcrumb = "Nomina"

    def _incarico(self, pk, posto) -> IncaricoZona:
        incarico = get_object_or_404(IncaricoZona, pk=pk)
        if posto not in incarico.posti:
            raise Http404
        return incarico

    def _pagina(self, request, incarico, posto, form, esito=None, capo=None):
        return render(
            request,
            "pattuglie/nomina.html",
            {
                "incarico": incarico,
                "posto": Posto(posto),
                "form": form,
                "esito": esito,
                "capo": capo,
                "in_comitato": incarico.area == AreaIncarico.COMITATO,
                "torna": request.POST.get("torna") or request.GET.get("torna", ""),
                "membri": (
                    nomine.membri_da_scegliere(incarico, posto)
                    if incarico.preferenza_comitato and esito is None
                    else []
                ),
            },
        )

    def get(self, request, pk, posto):
        incarico = self._incarico(pk, posto)
        if "codice_socio" in request.GET:
            # Dalla scheda della persona: chi e quando sono già scelti.
            return self._verifica(request, incarico, posto, NominaForm(request.GET))
        inizio = nomine.inizio_predefinito(incarico, posto)
        # Posto occupato per tutto l'anno: la data la sceglie chi nomina.
        date = {}
        if inizio <= nomine.fine_anno(incarico):
            date = {
                "data_inizio": inizio,
                "data_fine": durata.proposta(incarico, None, inizio).fine,
            }
        return self._pagina(request, incarico, posto, NominaForm(initial=date))

    def _verifica(self, request, incarico, posto, form):
        if not form.is_valid():
            return self._pagina(request, incarico, posto, form)
        capo = form.cleaned_data["codice_socio"]
        date = {k: form.cleaned_data[k] for k in ("data_inizio", "data_fine")}
        esito = nomine.verifica_nomina(incarico, capo, posto, **date)
        return self._pagina(request, incarico, posto, form, esito, capo)

    def post(self, request, pk, posto):
        incarico = self._incarico(pk, posto)
        form = NominaForm(request.POST)
        if not form.is_valid() or "cambia" in request.POST:
            return self._pagina(request, incarico, posto, form)
        capo = form.cleaned_data["codice_socio"]
        date = {k: form.cleaned_data[k] for k in ("data_inizio", "data_fine")}
        esito = nomine.verifica_nomina(incarico, capo, posto, **date)
        if "conferma" not in request.POST or esito.blocchi:
            return self._pagina(request, incarico, posto, form, esito, capo)
        try:
            nomine.nomina(
                request,
                incarico=incarico,
                capo=capo,
                posto=posto,
                motivo=form.cleaned_data["motivo"],
                **date,
            )
        except (PermissionDenied, ValidationError) as exc:
            form.add_error(None, messaggio_utente(exc))
            return self._pagina(request, incarico, posto, form, esito, capo)
        messages.success(request, f"Nomina registrata: {capo.nome} {capo.cognome}.")
        if request.POST.get("torna") == "persona":
            return redirect("pattuglie:persona", pk=capo.pk)
        return redirect("pattuglie:incarico", pk=pk)


class DurataView(GestisceOrganigrammaMixin, View):
    """La fine da proporre per la persona e l'inizio scelti (`durata.proposta()`)."""

    def get(self, request, pk):
        incarico = get_object_or_404(IncaricoZona, pk=pk)
        try:
            inizio = datetime.date.fromisoformat(request.GET.get("dal", ""))
            capo = Capo.objects.filter(pk=request.GET.get("capo", "")).first()
            proposta = durata.proposta(incarico, capo, inizio)
        except ValueError, OverflowError:
            return JsonResponse({"fine": None, "nota": "", "scelte": []})
        return JsonResponse(
            {
                "fine": proposta.fine,
                "nota": proposta.nota,
                "scelte": [
                    {"etichetta": f"{motivo}: {fine:%d/%m/%Y}", "fine": fine}
                    for motivo, fine in proposta.scelte
                ],
            }
        )


class ScadenzaView(GestisceOrganigrammaMixin, View):
    """Prolunga una nomina: prima la data, poi gli avvisi e la conferma."""

    titolo_breadcrumb = "Cambia la scadenza"

    def _pagina(self, request, nomina, form, blocchi=(), avvisi=(), conferma=False):
        contesto = {
            "nomina": nomina,
            "form": form,
            "blocchi": blocchi,
            "avvisi": avvisi,
            "conferma": conferma,
            "minimo": nomina.data_fine + durata.UN_GIORNO,
            "in_comitato": nomina.incarico.area == AreaIncarico.COMITATO,
        }
        return render(request, "pattuglie/scadenza.html", contesto)

    def _nomina(self, pk) -> NominaZona:
        return get_object_or_404(NominaZona.objects.select_related("incarico", "capo"), pk=pk)

    def get(self, request, pk):
        return self._pagina(request, self._nomina(pk), ScadenzaForm())

    def post(self, request, pk):
        nomina = self._nomina(pk)
        form = ScadenzaForm(request.POST)
        if not form.is_valid() or "cambia" in request.POST:
            return self._pagina(request, nomina, form)
        nuova_fine = form.cleaned_data["nuova_fine"]
        blocchi, avvisi = nomine.verifica_scadenza(nomina, nuova_fine)
        if "conferma" not in request.POST or blocchi:
            return self._pagina(request, nomina, form, blocchi, avvisi, not blocchi)
        try:
            nomine.cambia_scadenza(request, nomina, nuova_fine)
        except (PermissionDenied, ValidationError) as exc:
            form.add_error(None, messaggio_utente(exc))
            return self._pagina(request, nomina, form)
        messages.success(request, f"L'incarico finirà il {nuova_fine:%d/%m/%Y}.")
        return redirect("pattuglie:incarico", pk=nomina.incarico_id)


class NominaCessaView(GestisceOrganigrammaMixin, View):
    def post(self, request, pk):
        nomina = get_object_or_404(NominaZona.objects.select_related("capo__utente"), pk=pk)
        futura = nomina.futura
        form = CessaForm(request.POST)
        if not form.is_valid():
            messages.error(request, next(iter(form.errors.values()))[0])
            return redirect("pattuglie:incarico", pk=nomina.incarico_id)
        try:
            nomine.cessa(
                request,
                nomina,
                form.cleaned_data["ultimo_giorno"],
                deleghe_da_tenere=form.deleghe_da_tenere(),
            )
        except (PermissionDenied, ValidationError) as exc:
            messages.error(request, messaggio_utente(exc))
        else:
            nomina.refresh_from_db()
            if nomina.cessata_il is None:
                testo = f"L'incarico finirà il {nomina.data_fine:%d/%m/%Y}."
            else:
                testo = "Nomina annullata." if futura else "Incarico cessato."
            messages.success(request, testo)
        return redirect("pattuglie:incarico", pk=nomina.incarico_id)


class NominaAccessoView(GestisceOrganigrammaMixin, View):
    def post(self, request, pk):
        nomina = get_object_or_404(NominaZona.objects.select_related("capo__utente"), pk=pk)
        try:
            invitato = nomine.dai_accesso(request, nomina)
        except (PermissionDenied, ValidationError) as exc:
            messages.error(request, messaggio_utente(exc))
        except nomine.InvitoNonInviato:
            messages.warning(
                request, "L'account è pronto, ma l'invito non è partito: riprova più tardi."
            )
        else:
            messages.success(
                request, "Invito inviato." if invitato else "Account collegato alla persona."
            )
        return redirect("pattuglie:incarico", pk=nomina.incarico_id)


class CapiAutocompleteView(GestisceOrganigrammaMixin, View):
    def get(self, request, pk):
        incarico = get_object_or_404(IncaricoZona, pk=pk)
        return JsonResponse(
            {"risultati": cerca_capi(request.GET.get("q", ""), incarico.anno_scout)}
        )
