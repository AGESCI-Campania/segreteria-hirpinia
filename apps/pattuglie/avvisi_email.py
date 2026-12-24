"""Email del modulo (D-72): convocazione, promemoria e verbale, tutte facoltative.

Un messaggio per persona, messo in coda (`AvvisoEmail`) e inviato in un thread
subito dopo la risposta: cinquanta invii uno dopo l'altro supererebbero il tempo
massimo di una richiesta. Quello che non parte lo riprende ogni ora il comando
`pattuglie_periodico` (niente Celery, D-17)."""

from __future__ import annotations

import datetime
import logging
import threading
from collections.abc import Iterable
from functools import partial

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import close_old_connections, transaction
from django.db.models import Count
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html, format_html_join

from apps.accounts.models import StatoUtente, Utente
from apps.accounts.registrazione_capo import puo_registrarsi
from apps.anagrafica.models import Capo
from apps.core.invio_email import invia_email_template, verifica_template
from apps.core.models import CodiceTemplateEmail

from . import documenti
from .composizione import componenti_al
from .models import (
    Appuntamento,
    AvvisoEmail,
    StatoAppuntamento,
    StatoAvviso,
    TipoAppuntamento,
    TipoAvviso,
    Verbale,
)
from .presenze import capigruppo
from .riunioni import verifica_gestore
from .verbali import puo_vedere_verbale

logger = logging.getLogger(__name__)

TENTATIVI_MASSIMI = 5
ORE_PROMEMORIA = range(8, 21)

_TEMPLATE = {
    TipoAvviso.CONVOCAZIONE: CodiceTemplateEmail.PATTUGLIE_CONVOCAZIONE,
    TipoAvviso.PROMEMORIA: CodiceTemplateEmail.PATTUGLIE_PROMEMORIA,
    TipoAvviso.VERBALE: CodiceTemplateEmail.PATTUGLIE_VERBALE,
}


# --- Chi avvisare ----------------------------------------------------------


def _componenti(riunione: Appuntamento) -> list[Capo]:
    return [c.capo for c in componenti_al(riunione.organo, riunione.giorno)]


def capigruppo_interessati(riunione: Appuntamento) -> list[Capo]:
    """Capigruppo dei gruppi con almeno un capo in pattuglia, che non ne fanno
    già parte: a loro il verbale arriva come capigruppo."""
    if not riunione.organo.e_pattuglia:
        return []
    componenti = componenti_al(riunione.organo, riunione.giorno)
    gruppi = {g.codice for c in componenti for g in c.gruppi}
    gia = {c.capo.pk for c in componenti}
    return list(Capo.objects.filter(pk__in=capigruppo(gruppi) - gia).order_by("cognome", "nome"))


def _account(capo: Capo) -> Utente | None:
    utente = capo.utente
    return utente if utente is not None and utente.stato == StatoUtente.ATTIVO else None


def indirizzo(capo: Capo) -> str:
    utente = _account(capo)
    return capo.email or (utente.email if utente is not None else "")


# --- Contenuto -------------------------------------------------------------


def _contesto(avviso: AvvisoEmail) -> tuple[dict[str, str], bool]:
    """Il contesto dell'email e se il verbale va allegato: a chi non lo può
    aprire con un proprio account si manda il documento."""
    capo, a = avviso.capo, avviso.appuntamento
    utente = _account(capo)
    link = f"{settings.SITE_URL}{reverse('pattuglie:appuntamento', args=[a.pk])}"
    punti = [p.titolo for p in a.punti.all()]
    contesto = {
        "nome": capo.nome,
        "organo": a.organo.nome,
        "titolo": a.titolo,
        "quando": a.quando,
        "luogo": " · ".join(parte for parte in (a.luogo, a.link) if parte) or "da definire",
        "ordine_del_giorno": "\n".join(f"{n}. {p}" for n, p in enumerate(punti, start=1)),
        "ordine_del_giorno_html": format_html(
            "<ol>{}</ol>", format_html_join("", "<li>{}</li>", ((p,) for p in punti))
        ),
        "link": link if utente is not None else "",
        "invito_registrazione": "",
    }
    if utente is None and puo_registrarsi(capo):
        contesto["invito_registrazione"] = (
            "Per vedere calendario e verbali registrati con questo indirizzo e il tuo\n"
            f"codice socio: {settings.SITE_URL}{reverse('accounts:registrazione_capo')}"
        )
    allega = False
    if avviso.tipo == TipoAvviso.VERBALE:
        allega = utente is None or not puo_vedere_verbale(utente, a.verbale)
        contesto["accesso_verbale"] = (
            "Lo trovi in allegato." if allega else f"Lo leggi qui:\n{link}"
        )
    return contesto, allega


def _documento(verbale: Verbale) -> tuple[str, bytes, str]:
    """Il PDF; il Word se il PDF non si può preparare."""
    word = documenti.verbale_word(verbale)
    nome = documenti.nome_file(verbale.appuntamento, "verbale")
    try:
        return f"{nome}.pdf", documenti.in_pdf(word), documenti.TIPO_PDF
    except documenti.PdfNonDisponibile:
        return f"{nome}.docx", word, documenti.TIPO_WORD


# --- Coda ------------------------------------------------------------------


def _metti_in_coda(tipo: str, appuntamento: Appuntamento, capi: Iterable[Capo]) -> int:
    avvisi = AvvisoEmail.objects.bulk_create(
        AvvisoEmail(
            tipo=tipo,
            appuntamento=appuntamento,
            capo=capo,
            stato=StatoAvviso.DA_INVIARE if indirizzo(capo) else StatoAvviso.SENZA_EMAIL,
        )
        for capo in capi
    )
    transaction.on_commit(partial(_avvia, [a.pk for a in avvisi]))
    return sum(a.stato == StatoAvviso.DA_INVIARE for a in avvisi)


def _avvia(avvisi: list[int]) -> None:
    if settings.EMAIL_IN_THREAD:
        threading.Thread(target=_invia_in_thread, args=(avvisi,), daemon=True).start()
    else:
        invia_in_coda(avvisi)


def _invia_in_thread(avvisi: list[int]) -> None:
    close_old_connections()
    try:
        invia_in_coda(avvisi)
    except Exception:
        logger.exception("Invio degli avvisi interrotto")
    finally:
        close_old_connections()


def _ancora_valido(avviso: AvvisoEmail) -> bool:
    a = avviso.appuntamento
    if avviso.tipo == TipoAvviso.VERBALE:
        return a.verbale.pubblicato
    return a.stato == StatoAppuntamento.CONVOCATA and a.inizio > timezone.now()


def invia_in_coda(solo: Iterable[int] | None = None) -> int:
    """Invia gli avvisi in attesa (tutti, o quelli in `solo`). Ogni riga resta
    bloccata durante il suo invio: thread e comando orario non la mandano due
    volte."""
    da_inviare = AvvisoEmail.objects.filter(stato=StatoAvviso.DA_INVIARE)
    if solo is not None:
        da_inviare = da_inviare.filter(pk__in=list(solo))
    allegati: dict[int, tuple[str, bytes, str]] = {}
    inviati = 0
    for pk in list(da_inviare.values_list("pk", flat=True)):
        with transaction.atomic():
            avviso = (
                AvvisoEmail.objects.select_for_update(of=("self",), skip_locked=True)
                .filter(pk=pk, stato=StatoAvviso.DA_INVIARE)
                .select_related("capo__utente", "appuntamento__organo")
                .first()
            )
            if avviso is None:
                continue
            inviati += _invia(avviso, allegati)
            avviso.save(update_fields=["stato", "tentativi", "inviato_il"])
    return inviati


def _invia(avviso: AvvisoEmail, allegati: dict[int, tuple[str, bytes, str]]) -> bool:
    destinatario = indirizzo(avviso.capo)
    if not destinatario or not _ancora_valido(avviso):
        avviso.stato = StatoAvviso.NON_INVIATO if destinatario else StatoAvviso.SENZA_EMAIL
        return False
    avviso.tentativi += 1
    try:
        contesto, allega = _contesto(avviso)
        a = avviso.appuntamento
        if allega and a.pk not in allegati:
            allegati[a.pk] = _documento(a.verbale)
        invia_email_template(
            codice_template=_TEMPLATE[TipoAvviso(avviso.tipo)],
            destinatari=[destinatario],
            contesto=contesto,
            allegati=[allegati[a.pk]] if allega else [],
            fail_silently=False,
        )
    except Exception:
        # Mai indirizzo o testo nei log.
        logger.exception("Avviso %s non inviato (tentativo %s)", avviso.pk, avviso.tentativi)
        if avviso.tentativi >= TENTATIVI_MASSIMI:
            avviso.stato = StatoAvviso.NON_INVIATO
        return False
    avviso.stato = StatoAvviso.INVIATO
    avviso.inviato_il = timezone.now()
    return True


# Le etichette di `StatoAvviso` riferite alle email: singolare e plurale.
_STATI_EMAIL = {
    StatoAvviso.DA_INVIARE: ("da inviare", "da inviare"),
    StatoAvviso.INVIATO: ("inviata", "inviate"),
    StatoAvviso.SENZA_EMAIL: ("senza indirizzo", "senza indirizzo"),
    StatoAvviso.NON_INVIATO: ("non inviata", "non inviate"),
}


def riepilogo(appuntamento: Appuntamento) -> list[dict]:
    """Quante email per tipo e stato, da mostrare a chi gestisce."""
    conteggi = (
        AvvisoEmail.objects.filter(appuntamento=appuntamento)
        .order_by()
        .values("tipo", "stato")
        .annotate(quanti=Count("pk"))
    )
    per_tipo: dict[str, dict] = {}
    for riga in conteggi:
        voce = per_tipo.setdefault(
            riga["tipo"], {"tipo": TipoAvviso(riga["tipo"]).label, "stati": []}
        )
        quanti = riga["quanti"]
        voce["stati"].append((_STATI_EMAIL[StatoAvviso(riga["stato"])][quanti != 1], quanti))
    return list(per_tipo.values())


def senza_email(appuntamento: Appuntamento) -> list[Capo]:
    return [c for c in _componenti(appuntamento) if not indirizzo(c)]


# --- Le tre email ----------------------------------------------------------


@transaction.atomic
def invia_convocazione(utente: Utente, riunione: Appuntamento) -> int:
    verifica_gestore(utente, riunione.organo)
    verifica_template(
        CodiceTemplateEmail.PATTUGLIE_CONVOCAZIONE, cosa="Non si può inviare la convocazione"
    )
    if not riunione.e_riunione or riunione.stato != StatoAppuntamento.CONVOCATA:
        raise ValidationError("Si convoca solo una riunione in programma.")
    if riunione.inizio <= timezone.now():
        raise ValidationError("La riunione è già iniziata.")
    return _metti_in_coda(TipoAvviso.CONVOCAZIONE, riunione, _componenti(riunione))


def verifica_invio_verbale() -> None:
    """Da chiamare prima di pubblicare avvisando per email."""
    verifica_template(
        CodiceTemplateEmail.PATTUGLIE_VERBALE,
        cosa="Non si può avvisare per email della pubblicazione",
    )


@transaction.atomic
def invia_verbale(
    utente: Utente, verbale: Verbale, *, ai_componenti: bool, ai_capigruppo: bool
) -> int:
    riunione = verbale.appuntamento
    verifica_gestore(utente, riunione.organo)
    verifica_invio_verbale()
    capi: dict[str, Capo] = {}
    if ai_componenti:
        # I convocati di quel giorno, presenti o no.
        capi |= {p.capo_id: p.capo for p in riunione.presenze.select_related("capo__utente")}
    if ai_capigruppo:
        capi |= {c.pk: c for c in capigruppo_interessati(riunione)}
    return _metti_in_coda(TipoAvviso.VERBALE, riunione, capi.values())


def invia_promemoria(adesso: datetime.datetime | None = None) -> int:
    """Promemoria delle riunioni vicine, una volta sola per ciascuna e mai di
    notte. Chi ha convocato quando il promemoria era già dovuto non ne riceve
    un altro: la convocazione basta."""
    adesso = timezone.localtime(adesso)
    if adesso.hour not in ORE_PROMEMORIA:
        return 0
    quante = 0
    candidate = Appuntamento.objects.filter(
        tipo=TipoAppuntamento.RIUNIONE,
        stato=StatoAppuntamento.CONVOCATA,
        promemoria_giorni__isnull=False,
        promemoria_inviato_il__isnull=True,
        inizio__gt=adesso,
    )
    for pk in list(candidate.values_list("pk", flat=True)):
        with transaction.atomic():
            riunione = candidate.select_for_update(skip_locked=True).filter(pk=pk).first()
            if riunione is None:
                continue
            assert riunione.promemoria_giorni is not None
            dal = riunione.giorno - datetime.timedelta(days=riunione.promemoria_giorni)
            if adesso.date() < dal:
                continue
            riunione.promemoria_inviato_il = adesso
            riunione.save(update_fields=["promemoria_inviato_il"])
            appena_convocata = riunione.avvisi.filter(
                tipo=TipoAvviso.CONVOCAZIONE, creato_il__date__gte=dal
            ).exists()
            if not appena_convocata:
                quante += _metti_in_coda(TipoAvviso.PROMEMORIA, riunione, _componenti(riunione))
    return quante
