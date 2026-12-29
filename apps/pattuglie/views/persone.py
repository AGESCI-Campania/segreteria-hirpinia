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
from apps.organizzazione.models import AnnoAssociativo, anno_scout_corrente

from .. import durata, nomine, persone
from ..forms import (
    DelegaPersonaForm,
    MandatoPassatoForm,
    PassaggioForm,
    RigaTutorForm,
    TutorForm,
)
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
                "form_tutor": TutorForm(
                    gruppi=gruppi,
                    tutor=persone.tutor_attuali(),
                    initial={"dal": timezone.localdate()},
                ),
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
            persone.assegna_tutor(request, self.capo, gruppo, dati["dal"])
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

    azioni = {"passa": "_passa", "chiudi": "_chiudi", "tutor_salva": "_tutor_salva"}

    def _anno(self) -> int:
        """L'anno della tabella dei tutor: quello in corso o il prossimo."""
        corrente = anno_scout_corrente()
        return corrente + 1 if self.request.GET.get("anno") == str(corrente + 1) else corrente

    def url_pagina(self) -> str:
        return f"{reverse('pattuglie:revisione')}?anno={self._anno()}"

    def get(self, request):
        return self._pagina(request)

    def _pagina(self, request, inviati=None, errori=None):
        """Con `inviati` ridisegna la tabella senza perdere ciò che si è scritto."""
        anno = self._anno()
        membri = persone.comitato()
        righe = persone.tabella_tutor(anno)
        candidati = persone.candidati_tutor(anno, righe)
        for riga in righe:
            codice = riga.gruppo.pk
            riga.errore = (errori or {}).get(codice, "")
            iniziali = {
                "tutor": riga.capo.pk if riga.capo else "",
                "dal": riga.dal,
                "visto": riga.visto,
            }
            riga.form = RigaTutorForm(prefix=codice, candidati=candidati, initial=iniziali)
            if inviati is None:
                continue
            scritto = RigaTutorForm(inviati, prefix=codice, candidati=candidati)
            valori = [scritto[campo].value() or "" for campo in ("tutor", "dal")]
            visto = scritto["visto"].value() or ""
            # Le righe non toccate mostrano ciò che c'è adesso.
            if visto:
                toccata = visto.split(":")[1:] != valori
            else:
                toccata = bool(valori[0]) or riga.tutoraggio is None
            if not toccata:
                continue
            dati = inviati.copy()
            # Solo una riga segnalata prende per visto ciò che c'è adesso: le altre,
            # al prossimo salvataggio, vanno ancora confrontate con ciò che si vide.
            if riga.errore:
                dati[scritto.add_prefix("visto")] = riga.visto
            riga.form = RigaTutorForm(dati, prefix=codice, candidati=candidati)
        corrente = anno_scout_corrente()
        return render(
            request,
            "pattuglie/revisione.html",
            {
                "membri": membri,
                "altre_deleghe": persone.deleghe_di_altri(membri),
                "righe": righe,
                "anno": anno,
                "anni": [(a, str(AnnoAssociativo(anno=a))) for a in (corrente, corrente + 1)],
                "data_comune": persone.data_proposta(anno),
                "inizio_anno": AnnoAssociativo(anno=anno).data_inizio,
                "fine_anno": AnnoAssociativo(anno=anno).data_fine,
                "oggi": timezone.localdate(),
            },
        )

    def _tutor_salva(self, request):
        anno = self._anno()
        righe = persone.tabella_tutor(anno)
        candidati = persone.candidati_tutor(anno, righe)
        capi = {c.pk: c for c in candidati}
        scelte, errori = [], {}
        for riga in righe:
            codice = riga.gruppo.pk
            form = RigaTutorForm(request.POST, prefix=codice, candidati=candidati)
            # Un gruppo comparso dopo l'apertura della pagina non è stato inviato.
            if form.add_prefix("tutor") not in request.POST:
                continue
            if not form.is_valid():
                errori[codice] = messaggio_utente(_primo_errore(form))
                continue
            dati = form.cleaned_data
            capo = capi.get(dati["tutor"])
            scelte.append(persone.SceltaTutor(riga.gruppo, capo, dati["dal"], dati["visto"]))
        if not errori:
            try:
                cambiate = persone.salva_tutor(request, anno, scelte)
            except persone.ErroriTutor as errore:
                errori = {c: messaggio_utente(e) for c, e in errore.per_gruppo.items()}
            else:
                if not cambiate:
                    return "Nessun tutor da cambiare."
                return f"Tutor salvati. Righe cambiate: {cambiate}."
        messages.error(request, "Non è stato salvato nulla: controlla le righe segnalate.")
        return self._pagina(request, request.POST, errori)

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
