"""Le sezioni della pagina «Impostazioni», una per modulo.

`SEZIONI` è l'unico punto da toccare per aggiungerne una: il form, il partial con i
campi, chi la può usare e il riassunto da mostrare accanto al titolo. Pagina, menu e
permessi si ricavano da lì."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from django import forms
from django.core.exceptions import ValidationError
from django.http import HttpRequest
from django.urls import reverse

from apps.accounts.models import Ruolo, Utente
from apps.accounts.permessi import ruoli_effettivi
from apps.note_spese.forms import ImpostazioniNoteSpeseForm
from apps.note_spese.models import GiornoSettimana, ImpostazioniNoteSpese
from apps.note_spese.permessi import (
    puo_modificare_impostazioni as puo_modificare_impostazioni_note_spese,
)
from apps.note_spese.report_gestori import RUOLI_PER_CAMPO_DESTINATARIO
from apps.pattuglie import mailing_list
from apps.pattuglie import modulo as modulo_pattuglie

from .forms import (
    CAMPI_MAILING_LIST,
    ImpostazioniContributoForm,
    ImpostazioniEmailForm,
    ImpostazioniGeneraliForm,
    ImpostazioniPattuglieForm,
)
from .models import CODICI_PATTUGLIE, ImpostazioniPiattaforma, TemplateEmail

RUOLI_GESTIONE_IMPOSTAZIONI = frozenset({Ruolo.Tipo.ADMIN, Ruolo.Tipo.SEGRETERIA, Ruolo.Tipo.RDZ})


def puo_gestire_piattaforma(utente: Utente) -> bool:
    """Solo con un ruolo diretto, mai per delega (D-11)."""
    return any(
        r.tipo in RUOLI_GESTIONE_IMPOSTAZIONI and not r.is_delega for r in ruoli_effettivi(utente)
    )


def template_email_in_uso():
    """Senza quelli del modulo Pattuglie quando è spento."""
    if modulo_pattuglie.attivo():
        return TemplateEmail.objects.all()
    return TemplateEmail.objects.exclude(codice__in=CODICI_PATTUGLIE)


# --- Riassunti -------------------------------------------------------------


@dataclass(frozen=True)
class Stato:
    """Il riassunto accanto al titolo: mai segreti né indirizzi."""

    testo: str
    colore: str = "secondary"


def _stato_generale(dati: ImpostazioniPiattaforma) -> Stato:
    return Stato(f"Disconnessione dopo {dati.durata_inattivita_minuti} minuti")


def _stato_email(dati: ImpostazioniPiattaforma) -> Stato:
    if dati.email_su_mailpit:
        return Stato("Mailpit acceso", "danger")
    return Stato("Mailpit spento")


def _stato_contributo(dati: ImpostazioniPiattaforma) -> Stato:
    if dati.causale_bonifico_default:
        return Stato("Causale impostata", "success")
    return Stato("Causale standard")


def _stato_nota_spese(dati: ImpostazioniNoteSpese) -> Stato:
    if not dati.report_giorni_settimana or dati.report_orario is None:
        return Stato("Report spento")
    if not any(getattr(dati, campo) for campo in RUOLI_PER_CAMPO_DESTINATARIO):
        return Stato("Report senza destinatari", "warning")
    giorni = [GiornoSettimana(g).label.lower() for g in sorted(dati.report_giorni_settimana)]
    elenco = " e ".join(filter(None, [", ".join(giorni[:-1]), giorni[-1]]))
    return Stato(f"Report {elenco} alle {dati.report_orario:%H:%M}", "success")


def _stato_pattuglie(dati: ImpostazioniPiattaforma) -> Stato:
    return Stato("Attivo", "success") if dati.modulo_pattuglie_attivo else Stato("Spento")


# --- Salvataggio -----------------------------------------------------------


def _salva(request: HttpRequest, form: forms.ModelForm) -> None:
    """Scrive solo i campi della sezione: le altre restano com'erano."""
    form.instance.save(update_fields=list(form.fields))


def _salva_pattuglie(request: HttpRequest, form: forms.ModelForm) -> None:
    prima = ImpostazioniPiattaforma.corrente()
    campi = [c for c in CAMPI_MAILING_LIST if c in form.fields]
    if any(getattr(prima, c) != getattr(form.instance, c) for c in campi):
        mailing_list.verifica_cambio_impostazioni(request)
    if "modulo_pattuglie_attivo" in form.changed_data:
        try:
            modulo_pattuglie.imposta(request, acceso=form.cleaned_data["modulo_pattuglie_attivo"])
        except ValidationError as errore:
            raise ValidationError({"modulo_pattuglie_attivo": errore}) from errore
    _salva(request, form)


# --- Sezioni ---------------------------------------------------------------


@dataclass(frozen=True)
class Sezione:
    """`codice` è il nome nell'indirizzo (`/impostazioni/#email`). `salva` solleva
    `ValidationError`, con i nomi dei campi, se non si può salvare. `contesto` è ciò che
    serve al partial oltre a `form` e `attuali` (i valori salvati)."""

    codice: str
    titolo: str
    template: str
    modello: type[ImpostazioniPiattaforma] | type[ImpostazioniNoteSpese]
    form: type[forms.ModelForm]
    permesso: Callable[[Utente], bool]
    stato: Callable[[Any], Stato]
    salva: Callable[[HttpRequest, forms.ModelForm], None] = _salva
    contesto: Callable[[], dict[str, Any]] = dict


SEZIONI = (
    Sezione(
        codice="generale",
        titolo="Generale",
        template="core/impostazioni/generale.html",
        modello=ImpostazioniPiattaforma,
        form=ImpostazioniGeneraliForm,
        permesso=puo_gestire_piattaforma,
        stato=_stato_generale,
    ),
    Sezione(
        codice="email",
        titolo="Email",
        template="core/impostazioni/email.html",
        modello=ImpostazioniPiattaforma,
        form=ImpostazioniEmailForm,
        permesso=puo_gestire_piattaforma,
        stato=_stato_email,
        contesto=lambda: {"template_email": template_email_in_uso()},
    ),
    Sezione(
        codice="contributo-foca",
        titolo="Contributo Fo.Ca.",
        template="core/impostazioni/contributo_foca.html",
        modello=ImpostazioniPiattaforma,
        form=ImpostazioniContributoForm,
        permesso=puo_gestire_piattaforma,
        stato=_stato_contributo,
    ),
    Sezione(
        codice="nota-spese",
        titolo="Nota Spese",
        template="core/impostazioni/nota_spese.html",
        modello=ImpostazioniNoteSpese,
        form=ImpostazioniNoteSpeseForm,
        permesso=puo_modificare_impostazioni_note_spese,
        stato=_stato_nota_spese,
    ),
    Sezione(
        codice="pattuglie",
        titolo="Pattuglie e Consiglio",
        template="core/impostazioni/pattuglie.html",
        modello=ImpostazioniPiattaforma,
        form=ImpostazioniPattuglieForm,
        permesso=puo_gestire_piattaforma,
        stato=_stato_pattuglie,
        salva=_salva_pattuglie,
        contesto=lambda: {"ruoli_da_nomina": modulo_pattuglie.persone_con_ruolo_da_nomina()},
    ),
)


def sezioni_consentite(utente: Utente) -> list[Sezione]:
    """Quelle che `utente` può vedere e salvare."""
    esiti = {permesso: permesso(utente) for permesso in {s.permesso for s in SEZIONI}}
    return [s for s in SEZIONI if esiti[s.permesso]]


def indirizzo_sezione(codice: str) -> str:
    return f"{reverse('core:impostazioni')}#{codice}"
