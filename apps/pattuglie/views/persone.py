"""Scheda di una persona nell'organigramma e revisione annuale di deleghe e
tutoraggi. Le regole stanno in `apps/pattuglie/persone.py`."""

from __future__ import annotations

from urllib.parse import urlencode

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views import View

from apps.anagrafica.models import Capo
from apps.core.messaggi import messaggio_utente
from apps.organizzazione.models import Gruppo

from .. import durata, nomine, persone
from ..forms import DelegaPersonaForm, MandatoPassatoForm, PassaggioForm, TutorForm
from ..models import AreaIncarico, IncaricoZona, NominaZona
from .organigramma import GestisceOrganigrammaMixin

ERRORI = (PermissionDenied, ValidationError)


def _primo_errore(form) -> ValidationError:
    campo, errori = next(iter(form.errors.items()))
    etichetta = form.fields[campo].label if campo in form.fields else ""
    return ValidationError(f"{etichetta}: {errori[0]}" if etichetta else errori[0])


def _id(request) -> int:
    try:
        return int(request.POST.get("id", ""))
    except ValueError as errore:
        raise Http404 from errore


class AzioniView(GestisceOrganigrammaMixin, View):
    """Una pagina con più moduli: `azione` dice quale. Ogni azione restituisce il
    messaggio da mostrare, o una pagina a cui andare."""

    azioni: dict[str, str] = {}

    def url_pagina(self) -> str:
        raise NotImplementedError

    def post(self, request, *args, **kwargs):
        metodo = self.azioni.get(request.POST.get("azione", ""))
        if metodo is None:
            return redirect(self.url_pagina())
        try:
            # Tutto o niente: più gruppi si assegnano insieme.
            with transaction.atomic():
                esito = getattr(self, metodo)(request)
        except ERRORI as errore:
            messages.error(request, messaggio_utente(errore))
        else:
            if not isinstance(esito, str):
                return esito
            messages.success(request, esito)
        return redirect(self.url_pagina())


class PersonaView(AzioniView):
    titolo_breadcrumb = "Scheda della persona"
    azioni = {
        "delega": "_delega",
        "tutor": "_tutor",
        "tutor_chiudi": "_tutor_chiudi",
        "mandato": "_mandato",
        "mandato_togli": "_mandato_togli",
    }

    def setup(self, request, *args, **kwargs):
        super().setup(request, *args, **kwargs)
        self.codice = kwargs["pk"]

    @property
    def capo(self) -> Capo:
        return get_object_or_404(Capo, pk=self.codice)

    def url_pagina(self) -> str:
        return reverse("pattuglie:persona", args=[self.codice])

    def get(self, request, pk):
        capo = self.capo
        scheda = persone.scheda(capo)
        gia_seguiti = {t.gruppo_id for t in scheda.tutoraggi}
        gruppi = [g for g in persone.gruppi_seguibili() if g.pk not in gia_seguiti]
        for n in scheda.mandati:
            n.gia_fatto = durata.gia_fatto(capo, n.incarico, n.data_inizio)
        return render(
            request,
            "pattuglie/persona.html",
            {
                "scheda": scheda,
                "capo": capo,
                "form_delega": DelegaPersonaForm(libere=persone.deleghe_libere(capo)),
                "form_tutor": TutorForm(gruppi=gruppi, initial={"dal": timezone.localdate()}),
                "form_mandato": MandatoPassatoForm(auto_id="mandato_%s"),
            },
        )

    def _delega(self, request):
        """Porta alla verifica della nomina, con persona e date già scelte."""
        capo = self.capo
        form = DelegaPersonaForm(request.POST, libere=persone.deleghe_libere(capo))
        if not form.is_valid():
            raise _primo_errore(form)
        pk, posto = form.cleaned_data["delega"].split(":")
        incarico = get_object_or_404(IncaricoZona, pk=pk, area=AreaIncarico.DELEGHE)
        inizio = nomine.inizio_predefinito(incarico, posto)
        fine = durata.proposta(incarico, capo, inizio).fine
        dati = {
            "codice_socio": capo.pk,
            "data_inizio": inizio.isoformat(),
            "data_fine": fine.isoformat() if fine else "",
            "torna": "persona",
        }
        url = reverse("pattuglie:nomina", args=[incarico.pk, posto])
        return redirect(f"{url}?{urlencode(dati)}")

    def _tutor(self, request) -> str:
        form = TutorForm(request.POST, gruppi=persone.gruppi_seguibili())
        if not form.is_valid():
            raise _primo_errore(form)
        dati = form.cleaned_data
        for gruppo in dati["gruppi"]:
            persone.assegna_tutor(request, self.capo, gruppo, dati["dal"], dati["al"])
        return "Gruppi in tutoraggio aggiunti."

    def _tutor_chiudi(self, request) -> str:
        t = get_object_or_404(self.capo.tutoraggi, pk=_id(request))
        persone.chiudi_tutor(request, t)
        return f"Non è più tutor di {t.gruppo.nome}."

    def _mandato(self, request) -> str:
        form = MandatoPassatoForm(request.POST)
        if not form.is_valid():
            raise _primo_errore(form)
        persone.aggiungi_mandato(request, self.capo, **form.cleaned_data)
        return "Mandato passato aggiunto: ora conta negli anni in continuità."

    def _mandato_togli(self, request) -> str:
        mandato = get_object_or_404(self.capo.mandati_passati, pk=_id(request))
        persone.togli_mandato(request, mandato)
        return "Mandato passato tolto."


class RevisioneView(AzioniView):
    """Deleghe e tutoraggi di tutto il Comitato, da rivedere insieme ogni anno. Ciò
    che non si cambia resta com'è."""

    titolo_breadcrumb = "Deleghe e tutoraggi"

    azioni = {
        "passa": "_passa",
        "chiudi": "_chiudi",
        "tutor": "_tutor",
        "tutor_chiudi": "_tutor_chiudi",
    }

    def url_pagina(self) -> str:
        return reverse("pattuglie:revisione")

    def get(self, request):
        membri = persone.comitato()
        return render(
            request,
            "pattuglie/revisione.html",
            {
                "membri": membri,
                "altre_deleghe": persone.deleghe_di_altri(membri),
                "gruppi": persone.tutor_dei_gruppi(),
                "oggi": timezone.localdate(),
            },
        )

    def _passaggio(self, request) -> tuple[Capo, dict]:
        form = PassaggioForm(request.POST, membri=persone.comitato())
        if not form.is_valid():
            raise _primo_errore(form)
        return Capo.objects.get(pk=form.cleaned_data["persona"]), form.cleaned_data

    def _nomina(self, request) -> NominaZona:
        return get_object_or_404(
            NominaZona.objects.select_related("incarico", "capo__utente"),
            pk=_id(request),
            incarico__area=AreaIncarico.DELEGHE,
        )

    def _passa(self, request) -> str:
        nomina = self._nomina(request)
        capo, dati = self._passaggio(request)
        nuova = persone.passa_delega(request, nomina, capo, dati["dal"])
        return (
            f"«{nomina.incarico.nome}» passa a {capo.nome} {capo.cognome} dal "
            f"{nuova.data_inizio:%d/%m/%Y} al {nuova.data_fine:%d/%m/%Y}."
        )

    def _chiudi(self, request) -> str:
        nomina = self._nomina(request)
        nomine.cessa(request, nomina)
        return f"Delega chiusa: {nomina.incarico.nome}, {nomina.capo.nome} {nomina.capo.cognome}."

    def _tutor(self, request) -> str:
        gruppo = get_object_or_404(Gruppo, pk=request.POST.get("id", ""))
        capo, dati = self._passaggio(request)
        persone.assegna_tutor(
            request,
            capo,
            gruppo,
            dati["dal"],
            al_posto_di_altri=request.POST.get("al_posto") == "1",
        )
        return f"{capo.nome} {capo.cognome} segue {gruppo.nome} dal {dati['dal']:%d/%m/%Y}."

    def _tutor_chiudi(self, request) -> str:
        tutoraggio = get_object_or_404(
            persone.Tutoraggio.objects.select_related("gruppo"), pk=_id(request)
        )
        persone.chiudi_tutor(request, tutoraggio)
        return f"Tutoraggio chiuso: {tutoraggio.gruppo.nome}."
