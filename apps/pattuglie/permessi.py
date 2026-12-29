"""Permessi del modulo Pattuglie e Consiglio di Zona (D-72). Riusa
`apps.accounts.permessi.ruoli_effettivi()`: nessuna query diretta su `Ruolo`.

Molti accessi nascono da una nomina, non da un ruolo: `_nomine_che_contano()` è
l'unico punto che li fa dipendere dal ruolo in uso (D-73)."""

from __future__ import annotations

from django.db.models import Q, QuerySet
from django.utils import timezone

from apps.accounts.models import Ruolo, Utente
from apps.accounts.permessi import (
    con_ruolo_in_uso,
    ruoli_effettivi,
    solo_in_uso,
    tipi_ruolo_effettivi,
    tutti_i_ruoli,
    vale_da_superutente,
)
from apps.accounts.ruoli_derivati import ChiaveRuolo
from apps.anagrafica.models import Capo

from . import modulo
from .models import (
    RISERVATI,
    AreaIncarico,
    NominaZona,
    Organo,
    Partecipazione,
    SegretarioOrgano,
    TipoOrgano,
)

RUOLI_GESTIONE_ORGANIGRAMMA = frozenset({Ruolo.Tipo.ADMIN, Ruolo.Tipo.SEGRETERIA, Ruolo.Tipo.RDZ})
RUOLI_COMITATO = frozenset({Ruolo.Tipo.RDZ, Ruolo.Tipo.AEZ, Ruolo.Tipo.MCZ, Ruolo.Tipo.CGZ})


def puo_gestire_organigramma(utente: Utente) -> bool:
    """Solo ruoli diretti, mai per delega: una nomina assegna un ruolo, quindi
    vale la stessa regola di `accounts.ruoli.crea_ruolo_esplicito()`."""
    if vale_da_superutente(utente):
        return True
    return any(
        r.tipo in RUOLI_GESTIONE_ORGANIGRAMMA for r in ruoli_effettivi(utente) if not r.is_delega
    )


def puo_vedere_organigramma(utente: Utente) -> bool:
    """Chiunque abbia un ruolo in piattaforma e ogni capo con il suo account.
    Livello Fo.Ca. e motivi restano ai gestori."""
    return (
        vale_da_superutente(utente)
        or bool(ruoli_effettivi(utente))
        or Capo.objects.filter(utente=utente, attivo=True).exists()
    )


# --- Pattuglie, Consiglio e Comitato: tabella «Chi vede cosa» di D-72 -------


def capo_collegato(utente: Utente) -> Capo | None:
    return Capo.objects.filter(utente=utente, attivo=True).first()


def _nomine_che_contano(utente: Utente, nomine: QuerySet[NominaZona]) -> list[NominaZona]:
    """Con un ruolo in uso (D-73) una nomina conta se il suo incarico non ha un
    Ruolo in Zona, se quel ruolo è quello in uso, o se l'utente non lo possiede e
    quindi non potrebbe mai sceglierlo. Senza un ruolo in uso contano tutte."""
    elenco = list(nomine.select_related("incarico"))
    if utente.ruolo_in_uso is None or not any(n.incarico.chiave_ruolo for n in elenco):
        return elenco

    def chiavi(ruoli) -> set[ChiaveRuolo]:
        return {ChiaveRuolo(r.tipo, r.branca, r.settore) for r in ruoli}

    posseduti = tutti_i_ruoli(utente)
    con_un_altro_ruolo = chiavi(posseduti) - chiavi(solo_in_uso(utente, posseduti))
    return [n for n in elenco if n.incarico.chiave_ruolo not in con_un_altro_ruolo]


def gestisce_tutto(utente: Utente) -> bool:
    """Segreteria, RdZ e amministratori intervengono su ogni pattuglia."""
    return bool(tipi_ruolo_effettivi(utente) & RUOLI_GESTIONE_ORGANIGRAMMA)


def e_comitato(utente: Utente) -> bool:
    """Chi ha un ruolo di Comitato o una nomina in quell'area."""
    if tipi_ruolo_effettivi(utente) & RUOLI_COMITATO:
        return True
    capo = capo_collegato(utente)
    if capo is None:
        return False
    nomine = NominaZona.objects.alla(timezone.localdate()).filter(capo=capo)
    return bool(_nomine_che_contano(utente, nomine.filter(incarico__area=AreaIncarico.COMITATO)))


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
    if capo is None or not organo.e_pattuglia:
        return False
    nomine = NominaZona.objects.alla(timezone.localdate()).filter(capo=capo)
    return bool(_nomine_che_contano(utente, nomine.filter(incarico__organo=organo)))


def gestisce_foca(utente: Utente) -> bool:
    """Incaricato della Formazione Capi (D-76): vale per la nomina in corso, dal
    giorno di inizio, e solo a modulo acceso. Lo legge `anagrafica.tirocinio`."""
    if not modulo.attivo():
        return False
    capo = capo_collegato(utente)
    if capo is None:
        return False
    nomine = NominaZona.objects.alla(timezone.localdate()).filter(capo=capo)
    return bool(_nomine_che_contano(utente, nomine.filter(incarico__gestisce_foca=True)))


def puo_nominare_segretari(utente: Utente, organo: Organo) -> bool:
    return gestisce_tutto(utente) or e_incaricato(utente, organo)


def puo_gestire(utente: Utente, organo: Organo) -> bool:
    """Riunioni, presenze e verbali: gli incaricati della pattuglia (per Consiglio
    e Comitato gli RdZ), i segretari, e sempre Segreteria e RdZ. Un segretario lo
    è con qualunque ruolo in uso (D-73); in Comitato e Allargato, di cui è per
    forza un componente, solo con un ruolo che glieli fa vedere."""
    if puo_nominare_segretari(utente, organo):
        return True
    from .composizione import segretari_al

    capo = capo_collegato(utente)
    if capo is None or capo.pk not in {
        s.capo_id for s in segretari_al(organo, timezone.localdate())
    }:
        return False
    return organo.tipo not in RISERVATI or organi_visibili(utente).filter(pk=organo.pk).exists()


def _organi_del_capo(utente: Utente, capo: Capo) -> Q:
    from .composizione import e_componente
    from .models import ComponenteOrgano

    oggi = timezone.localdate()
    nomine = NominaZona.objects.alla(oggi).filter(capo=capo)
    incarichi = [n.incarico for n in _nomine_che_contano(utente, nomine)]
    # Di Comitato e Allargato si fa parte solo per nomina: una riga di
    # composizione non deve riaprire ciò che le nomine hanno chiuso.
    righe = ComponenteOrgano.objects.alla(oggi).filter(capo=capo)
    filtro = Q(pk__in=righe.exclude(organo__tipo__in=RISERVATI).values("organo"))
    filtro |= Q(pk__in=[i.organo_id for i in incarichi if i.organo_id is not None])
    if any(i.partecipa_consiglio != Partecipazione.NO for i in incarichi):
        filtro |= Q(tipo=TipoOrgano.CONSIGLIO)
    if any(i.partecipa_comitato != Partecipazione.NO for i in incarichi):
        filtro |= Q(tipo__in=RISERVATI)
    elif any(i.invitato_allargato for i in incarichi):
        filtro |= Q(tipo=TipoOrgano.ALLARGATO)
    if utente.ruolo_in_uso is not None:
        # Il segretario resta tale anche quando ciò che lo rende componente
        # dipende da un altro ruolo (per esempio un IABZ in Consiglio).
        segreterie = (
            SegretarioOrgano.objects.alla(oggi)
            .filter(capo=capo)
            .exclude(organo__tipo__in=RISERVATI)
            .select_related("organo")
        )
        filtro |= Q(pk__in=[s.organo_id for s in segreterie if e_componente(s.organo, capo, oggi)])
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
        filtro |= _organi_del_capo(utente, capo)
    return Organo.objects.filter(filtro)


def organi_di_un_altro_ruolo(utente: Utente) -> QuerySet[Organo]:
    """Organi che l'utente vedrebbe con un altro suo ruolo e non con quello in uso
    (D-73): le sue presenze lì si vedono solo passando a quel ruolo. Una pattuglia
    lasciata non è fra questi, anche se un altro ruolo farebbe vedere tutto: le
    presenze passate restano dell'interessato."""
    if utente.ruolo_in_uso is None:
        return Organo.objects.none()
    con_tutti = con_ruolo_in_uso(utente, None)
    filtro = Q(tipo__in=RISERVATI, pk__in=organi_visibili(con_tutti))
    capo = capo_collegato(utente)
    if capo is not None:
        filtro |= _organi_del_capo(con_tutti, capo)
    return Organo.objects.filter(filtro).exclude(pk__in=organi_visibili(utente))


def accede_al_modulo(utente: Utente) -> bool:
    return puo_vedere_organigramma(utente)
