"""Collegamento fra un capo e il suo account personale (D-30, D-72). Unico punto
che scrive `Capo.utente`: subito dopo allinea i ruoli che dipendono dalla
persona, cioè il CG da incarico e quelli da nomina nell'organigramma."""

from __future__ import annotations

from django.core.exceptions import ValidationError
from django.db import transaction

from apps.accounts.models import StatoUtente, TipoUtente, Utente
from apps.accounts.ruoli_derivati import sincronizza_ruoli_cg
from apps.organizzazione.models import anno_scout_corrente

from .models import Capo, FunzioneIncarico, IncaricoUnita


def _capi_con_email(email: str) -> list[Capo]:
    if not email:
        return []
    return list(Capo.objects.filter(email__iexact=email, attivo=True)[:2])


def account_del_capo(capo: Capo) -> Utente | None:
    """Account personale attivo del capo: quello collegato, poi quello con il suo
    codice socio, infine quello con la sua email. L'email vale solo se nessun
    altro capo attivo la usa: un indirizzo di famiglia non identifica una
    persona. Gli account in attesa o sospesi non contano: un account registrato
    da solo non deve ricevere ruoli prima dell'approvazione (D-06)."""
    if capo.utente_id:
        return capo.utente
    attivi = Utente.objects.filter(
        tipo=TipoUtente.PERSONA, stato=StatoUtente.ATTIVO, capo__isnull=True
    )
    per_codice = attivi.filter(codice_socio=capo.codice_socio).first()
    if per_codice is not None:
        return per_codice
    if [c.pk for c in _capi_con_email(capo.email)] != [capo.pk]:
        return None
    return attivi.filter(email__iexact=capo.email, codice_socio__isnull=True).first()


@transaction.atomic
def collega_capo(capo: Capo, utente: Utente, *, assegnato_da: Utente | None = None) -> None:
    if utente.tipo != TipoUtente.PERSONA:
        raise ValidationError("Un account di gruppo non si collega a una persona.")
    if utente.codice_socio and utente.codice_socio != capo.codice_socio:
        raise ValidationError("L'account ha il codice socio di un altro capo.")
    if capo.utente_id and capo.utente_id != utente.pk:
        raise ValidationError("Il capo è già collegato a un altro account.")
    if Capo.objects.filter(utente=utente).exclude(pk=capo.pk).exists():
        raise ValidationError("L'account è già collegato a un altro capo.")

    if capo.utente_id is None:
        capo.utente = utente
        capo.save(update_fields=["utente"])

    sincronizza_ruoli_cg(
        utente=utente,
        gruppi_capogruppo=frozenset(
            IncaricoUnita.objects.filter(
                capo=capo,
                anno_scout=anno_scout_corrente(),
                funzione=FunzioneIncarico.CAPO_GRUPPO,
                cessato_il__isnull=True,
            ).values_list("gruppo_servizio_id", flat=True)
        ),
        assegnato_da=assegnato_da,
    )
    # Import locale: `pattuglie` dipende da `anagrafica`, non il contrario.
    from apps.pattuglie.ruoli import allinea_ruoli

    allinea_ruoli(capo, assegnato_da=assegnato_da)


def collega_da_account(utente: Utente) -> Capo | None:
    """All'attivazione di un account personale (D-30): lo collega al suo capo, se
    si riconosce senza dubbi. Non solleva mai: un dubbio lascia l'account
    attivo e non collegato."""
    if utente.tipo != TipoUtente.PERSONA or Capo.objects.filter(utente=utente).exists():
        return None
    if utente.codice_socio:
        capo = Capo.objects.filter(pk=utente.codice_socio, attivo=True).first()
    else:
        con_email = _capi_con_email(utente.email)
        capo = con_email[0] if len(con_email) == 1 else None
    if capo is None or capo.utente_id:
        return None
    collega_capo(capo, utente)
    return capo
