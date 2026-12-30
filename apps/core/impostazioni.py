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
from apps.note_spese.models import GiornoSettimana, ImpostazioniNoteSpese, NotaSpese, StatoNota
from apps.note_spese.permessi import (
    puo_modificare_impostazioni as puo_modificare_impostazioni_note_spese,
)
from apps.note_spese.report_gestori import RUOLI_PER_CAMPO_DESTINATARIO
from apps.pattuglie import mailing_list
from apps.pattuglie import modulo as modulo_pattuglie

from . import moduli
from .forms import (
    CAMPI_MAILING_LIST,
    ImpostazioniAssembleeForm,
    ImpostazioniContributoForm,
    ImpostazioniEmailForm,
    ImpostazioniGeneraliForm,
    ImpostazioniNotaSpeseForm,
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
    """Senza quelli dei moduli spenti."""
    testi = TemplateEmail.objects.all()
    if not modulo_pattuglie.attivo():
        testi = testi.exclude(codice__in=CODICI_PATTUGLIE)
    for modulo in moduli.MODULI:
        if not modulo.attivo():
            for inizio in modulo.email:
                testi = testi.exclude(codice__startswith=inizio)
    return testi


# --- Riassunti -------------------------------------------------------------


@dataclass(frozen=True)
class Stato:
    """Il riassunto accanto al titolo: mai segreti né indirizzi."""

    testo: str
    colore: str = "secondary"


def _stato_generale(dati: ImpostazioniPiattaforma) -> Stato:
    return Stato(f"Inattività: {dati.durata_inattivita_minuti} minuti")


def _stato_email(dati: ImpostazioniPiattaforma) -> Stato:
    if dati.email_su_mailpit:
        return Stato("Mailpit acceso", "danger")
    return Stato("Mailpit spento")


def _stato_assemblee(dati: ImpostazioniPiattaforma) -> Stato:
    return Stato("Attivo", "success") if dati.modulo_assemblee_attivo else Stato("Spento")


def _stato_contributo(dati: ImpostazioniPiattaforma) -> Stato:
    if not dati.modulo_contributo_attivo:
        return Stato("Spento")
    if dati.causale_bonifico_default:
        return Stato("Causale impostata", "success")
    return Stato("Causale standard")


def _stato_nota_spese(dati: ImpostazioniNoteSpese) -> Stato:
    if not moduli.NOTE_SPESE.attivo():
        return Stato("Spento")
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


def _salva_modulo(modulo: moduli.Modulo) -> Callable[[HttpRequest, forms.ModelForm], None]:
    """Come `_salva`, ma l'interruttore passa da `moduli.imposta()`."""

    def salva(request: HttpRequest, form: forms.ModelForm) -> None:
        if modulo.campo in form.changed_data:
            try:
                moduli.imposta(request, modulo, acceso=form.cleaned_data[modulo.campo])
            except ValidationError as errore:
                raise ValidationError({modulo.campo: errore}) from errore
        # L'interruttore è già salvato, e quello di Nota Spese non è in questo modello.
        if altri := [campo for campo in form.fields if campo != modulo.campo]:
            form.instance.save(update_fields=altri)

    return salva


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
    prepara: Callable[[forms.ModelForm, Utente], None] = lambda form, utente: None

    def crea_form(self, utente: Utente, *args: Any, **kwargs: Any) -> forms.ModelForm:
        """`prepara` toglie i campi che `utente` non può cambiare."""
        form = self.form(*args, **kwargs)
        self.prepara(form, utente)
        return form


def _contesto_modulo(modulo: moduli.Modulo) -> Callable[[], dict[str, Any]]:
    """Che cosa impedisce di spegnerlo, detto prima di provarci."""

    def contesto() -> dict[str, Any]:
        motivi = modulo.in_sospeso() if modulo.attivo() else []
        return {
            "modulo_acceso": modulo.attivo(),
            "in_sospeso": moduli.frase_in_sospeso(motivi) if motivi else "",
        }

    return contesto


def _contesto_nota_spese() -> dict[str, Any]:
    bozze = NotaSpese.objects.filter(stato=StatoNota.BOZZA, eliminata_il__isnull=True).count()
    return {**_contesto_modulo(moduli.NOTE_SPESE)(), "bozze": bozze}


def _contesto_pattuglie() -> dict[str, Any]:
    liste = mailing_list.liste() if modulo_pattuglie.attivo() else []
    return {
        "ruoli_da_nomina": modulo_pattuglie.persone_con_ruolo_da_nomina(),
        "liste_accese": sum(1 for lista in liste if lista.accesa),
        "liste_con_problemi": sum(1 for lista in liste if lista.problema),
    }


def _vede_nota_spese(utente: Utente) -> bool:
    return puo_gestire_piattaforma(utente) or puo_modificare_impostazioni_note_spese(utente)


def _campi_nota_spese(form: forms.ModelForm, utente: Utente) -> None:
    """La Segreteria accende e spegne il modulo; il resto è di RdZ e amministratori,
    anche per delega, che però non toccano l'interruttore."""
    interruttore = moduli.NOTE_SPESE.campo
    if not puo_gestire_piattaforma(utente):
        del form.fields[interruttore]
    if not puo_modificare_impostazioni_note_spese(utente):
        for campo in [c for c in form.fields if c != interruttore]:
            del form.fields[campo]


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
        salva=_salva_modulo(moduli.CONTRIBUTO),
        contesto=_contesto_modulo(moduli.CONTRIBUTO),
    ),
    Sezione(
        codice="nota-spese",
        titolo="Nota Spese",
        template="core/impostazioni/nota_spese.html",
        modello=ImpostazioniNoteSpese,
        form=ImpostazioniNotaSpeseForm,
        permesso=_vede_nota_spese,
        stato=_stato_nota_spese,
        salva=_salva_modulo(moduli.NOTE_SPESE),
        contesto=_contesto_nota_spese,
        prepara=_campi_nota_spese,
    ),
    Sezione(
        codice="assemblee",
        titolo="Assemblee",
        template="core/impostazioni/assemblee.html",
        modello=ImpostazioniPiattaforma,
        form=ImpostazioniAssembleeForm,
        permesso=puo_gestire_piattaforma,
        stato=_stato_assemblee,
        salva=_salva_modulo(moduli.ASSEMBLEE),
        contesto=_contesto_modulo(moduli.ASSEMBLEE),
    ),
    Sezione(
        codice="organi-di-zona",
        titolo="Organi di Zona",
        template="core/impostazioni/pattuglie.html",
        modello=ImpostazioniPiattaforma,
        form=ImpostazioniPattuglieForm,
        permesso=puo_gestire_piattaforma,
        stato=_stato_pattuglie,
        salva=_salva_pattuglie,
        contesto=_contesto_pattuglie,
    ),
)


def sezioni_consentite(utente: Utente) -> list[Sezione]:
    """Quelle che `utente` può vedere e salvare."""
    esiti = {permesso: permesso(utente) for permesso in {s.permesso for s in SEZIONI}}
    return [s for s in SEZIONI if esiti[s.permesso]]


def indirizzo_sezione(codice: str) -> str:
    return f"{reverse('core:impostazioni')}#{codice}"
