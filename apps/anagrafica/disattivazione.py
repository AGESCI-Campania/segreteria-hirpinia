"""Uscita e rientro di un capo (D-22, D-75). Decide solo la ricerca soci chi esce;
qui vive ciò che ne consegue: account sospeso, ruoli, deleghe e nomine chiusi. Al
rientro si riapre l'account; ruoli e nomine si ridanno a mano, tranne il
capogruppo, che segue l'incarico (D-30)."""

from __future__ import annotations

from collections.abc import Collection

from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from apps.accounts.models import Delega, Ruolo, StatoUtente, TipoUtente, Utente
from apps.accounts.ruoli_derivati import chiudi_tutti_i_ruoli, sincronizza_ruoli_cg

from .models import Capo, ImportazioneCSV
from .presenza import gruppi_da_capogruppo


def anni_di_uscita(codici: Collection[str]) -> dict[str, int]:
    """Anno della ricerca soci più recente che ha disattivato ciascun capo: un
    file di un anno precedente non lo può far rientrare."""
    return dict(
        ImportazioneCSV.objects.filter(capi_disattivati__in=codici)
        .order_by()
        .values_list("capi_disattivati")
        .annotate(ultimo=Max("anno_scout"))
    )


def account_personale(capo: Capo) -> Utente | None:
    if capo.utente_id:
        return capo.utente
    return Utente.objects.filter(tipo=TipoUtente.PERSONA, codice_socio=capo.codice_socio).first()


def cosa_si_chiude(capo: Capo) -> list[str]:
    """Per l'anteprima: ciò che la persona perde uscendo."""
    from apps.pattuglie.models import NominaZona

    voci = []
    utente = account_personale(capo)
    if utente is not None:
        voci.append("account")
        voci += [
            f"ruolo {r.get_tipo_display()}"
            for r in Ruolo.objects.filter(utente=utente, attivo=True).order_by("tipo")
        ]
        if Delega.objects.filter(delegato=utente, attiva=True).exists():
            voci.append("deleghe ricevute")
    voci += [
        f"nomina {n.incarico}"
        for n in NominaZona.objects.aperte().filter(capo=capo).select_related("incarico")
    ]
    return voci


@transaction.atomic
def disattiva(capo: Capo, *, eseguita_da: Utente | None) -> bool:
    """Restituisce False se l'account è di chi sta importando: il capo esce, ma
    account e ruoli restano, o resterebbe fuori a metà dell'operazione."""
    from apps.pattuglie.nomine import chiudi_per_uscita

    capo.attivo = False
    capo.data_disattivazione = timezone.localdate()
    utente = account_personale(capo)
    e_se_stesso = utente is not None and eseguita_da is not None and utente.pk == eseguita_da.pk
    if utente is not None and not e_se_stesso and utente.stato == StatoUtente.ATTIVO:
        utente.stato = StatoUtente.SOSPESO
        utente.save(update_fields=["stato"])
        capo.account_sospeso_da_uscita = True
    capo.save(update_fields=["attivo", "data_disattivazione", "account_sospeso_da_uscita"])
    if e_se_stesso:
        return False
    chiudi_per_uscita(capo)
    if utente is not None:
        chiudi_tutti_i_ruoli(utente)
    return True


@transaction.atomic
def riattiva(capo: Capo, *, eseguita_da: Utente | None) -> None:
    """Riapre solo l'account sospeso dall'uscita: uno sospeso a mano resta tale."""
    utente = account_personale(capo)
    if utente is not None and capo.account_sospeso_da_uscita:
        utente.stato = StatoUtente.ATTIVO
        utente.save(update_fields=["stato"])
    capo.attivo = True
    capo.data_disattivazione = None
    capo.account_sospeso_da_uscita = False
    capo.save(update_fields=["attivo", "data_disattivazione", "account_sospeso_da_uscita"])
    sincronizza_ruoli_cg(
        utente=capo.utente,
        gruppi_capogruppo=gruppi_da_capogruppo(capo.pk),
        assegnato_da=eseguita_da,
    )
