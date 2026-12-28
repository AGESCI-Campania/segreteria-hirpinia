"""Permessi del modulo Pattuglie e Consiglio di Zona (D-72). Riusa
`apps.accounts.permessi.ruoli_effettivi()`: nessuna query diretta su `Ruolo`."""

from __future__ import annotations

from django.db.models import Q, QuerySet
from django.utils import timezone

from apps.accounts.models import Ruolo, Utente
from apps.accounts.permessi import ruoli_effettivi, tipi_ruolo_effettivi
from apps.anagrafica.models import Capo

from .models import RISERVATI, AreaIncarico, NominaZona, Organo, TipoOrgano

RUOLI_GESTIONE_ORGANIGRAMMA = frozenset({Ruolo.Tipo.ADMIN, Ruolo.Tipo.SEGRETERIA, Ruolo.Tipo.RDZ})
RUOLI_COMITATO = frozenset({Ruolo.Tipo.RDZ, Ruolo.Tipo.AEZ, Ruolo.Tipo.MCZ, Ruolo.Tipo.CGZ})


def puo_gestire_organigramma(utente: Utente) -> bool:
    """Solo ruoli diretti, mai per delega: una nomina assegna un ruolo, quindi
    vale la stessa regola di `accounts.ruoli.crea_ruolo_esplicito()`."""
    if utente.is_superuser:
        return True
    return any(
        r.tipo in RUOLI_GESTIONE_ORGANIGRAMMA for r in ruoli_effettivi(utente) if not r.is_delega
    )


def puo_vedere_organigramma(utente: Utente) -> bool:
    """Chiunque abbia un ruolo in piattaforma e ogni capo con il suo account.
    Livello Fo.Ca. e motivi restano ai gestori."""
    return (
        utente.is_superuser
        or bool(ruoli_effettivi(utente))
        or Capo.objects.filter(utente=utente, attivo=True).exists()
    )


# --- Pattuglie, Consiglio e Comitato: tabella «Chi vede cosa» di D-72 -------


def capo_collegato(utente: Utente) -> Capo | None:
    return Capo.objects.filter(utente=utente, attivo=True).first()


def gestisce_tutto(utente: Utente) -> bool:
    """Segreteria, RdZ e amministratori intervengono su ogni pattuglia."""
    return bool(tipi_ruolo_effettivi(utente) & RUOLI_GESTIONE_ORGANIGRAMMA)


def e_comitato(utente: Utente) -> bool:
    """Chi ha un ruolo di Comitato o una nomina in quell'area."""
    if tipi_ruolo_effettivi(utente) & RUOLI_COMITATO:
        return True
    capo = capo_collegato(utente)
    return (
        capo is not None
        and NominaZona.objects.alla(timezone.localdate())
        .filter(capo=capo, incarico__area=AreaIncarico.COMITATO)
        .exists()
    )


def vede_tutta_la_zona(utente: Utente) -> bool:
    """Presenze e statistiche di tutti."""
    return gestisce_tutto(utente) or e_comitato(utente)


def gruppi_da_capogruppo(utente: Utente) -> set[str]:
    """Gruppi reali di cui l'utente è capogruppo, anche con l'account del gruppo.
    Il ruolo derivato sul Comitato di Zona non conta."""
    return {
        r.gruppo.codice
        for r in ruoli_effettivi(utente)
        if r.tipo == Ruolo.Tipo.CG and r.gruppo is not None and not r.gruppo.is_comitato_zona
    }


def e_incaricato(utente: Utente, organo: Organo) -> bool:
    """Dipende dalla nomina, non dal ruolo: non ogni incarico ne ha uno."""
    capo = capo_collegato(utente)
    return (
        capo is not None
        and organo.e_pattuglia
        and NominaZona.objects.alla(timezone.localdate())
        .filter(capo=capo, incarico__organo=organo)
        .exists()
    )


def puo_nominare_segretari(utente: Utente, organo: Organo) -> bool:
    return gestisce_tutto(utente) or e_incaricato(utente, organo)


def puo_gestire(utente: Utente, organo: Organo) -> bool:
    """Riunioni, presenze e verbali: gli incaricati della pattuglia (per Consiglio
    e Comitato gli RdZ), i segretari, e sempre Segreteria e RdZ."""
    if puo_nominare_segretari(utente, organo):
        return True
    from .composizione import segretari_al

    capo = capo_collegato(utente)
    return capo is not None and capo.pk in {
        s.capo_id for s in segretari_al(organo, timezone.localdate())
    }


def _organi_del_capo(capo: Capo) -> Q:
    from .models import ComponenteOrgano, Partecipazione

    oggi = timezone.localdate()
    nomine = NominaZona.objects.alla(oggi).filter(capo=capo)
    filtro = Q(pk__in=ComponenteOrgano.objects.alla(oggi).filter(capo=capo).values("organo"))
    filtro |= Q(pk__in=nomine.filter(incarico__organo__isnull=False).values("incarico__organo"))
    if nomine.exclude(incarico__partecipa_consiglio=Partecipazione.NO).exists():
        filtro |= Q(tipo=TipoOrgano.CONSIGLIO)
    if nomine.exclude(incarico__partecipa_comitato=Partecipazione.NO).exists():
        filtro |= Q(tipo__in=RISERVATI)
    elif nomine.filter(incarico__invitato_allargato=True).exists():
        filtro |= Q(tipo=TipoOrgano.ALLARGATO)
    return filtro


def organi_visibili(utente: Utente) -> QuerySet[Organo]:
    """Di cui l'utente vede calendario, ordine del giorno e verbali pubblicati.
    Le riunioni di Comitato e Comitato Allargato le vede solo chi ne fa parte o
    gestisce tutto."""
    if vede_tutta_la_zona(utente):
        return Organo.objects.all()
    filtro = Q(pk__in=[])
    if gruppi_da_capogruppo(utente):
        filtro |= ~Q(tipo__in=RISERVATI)
    capo = capo_collegato(utente)
    if capo is not None:
        filtro |= _organi_del_capo(capo)
    return Organo.objects.filter(filtro)


def accede_al_modulo(utente: Utente) -> bool:
    return puo_vedere_organigramma(utente)
