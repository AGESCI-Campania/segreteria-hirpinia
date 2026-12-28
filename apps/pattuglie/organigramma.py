"""Incarichi dell'organigramma di Zona (D-72): creazione, modifica, copia da un
anno all'altro e lettura per la pagina."""

from __future__ import annotations

import datetime
from collections.abc import Iterable
from dataclasses import dataclass, field

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from apps.accounts.audit import vieta_in_impersonificazione
from apps.anagrafica.foca import BREVETTO
from apps.core.models import ImpostazioniPiattaforma
from apps.organizzazione.models import AnnoAssociativo, Gruppo, anno_scout_corrente

from . import modulo
from .models import (
    CAMPI_BLOCCATI_FISSI,
    INCARICHI_FISSI,
    AreaIncarico,
    IncaricoFisso,
    IncaricoZona,
    NominaZona,
    Organo,
    Partecipazione,
    PattugliaIncarico,
    Posto,
    TipoOrgano,
)
from .nomine import controlla_livello, verifica_gestore
from .ruoli import allinea_ruoli

# Di un incarico fisso, ciò che si può modificare e quindi passa all'anno dopo.
CAMPI_COPIATI_FISSI = (
    "nome",
    "ordine",
    "partecipa_consiglio",
    "delega_tematica",
    "pattuglia",
    "nome_pattuglia",
    "organo",
)


@dataclass
class PostoOrganigramma:
    posto: Posto
    in_carica: list[NominaZona] = field(default_factory=list)
    prossime: list[NominaZona] = field(default_factory=list)
    # Capo → nomi delle sue deleghe in corso: solo nell'area Comitato.
    deleghe: dict[str, list[str]] = field(default_factory=dict)

    @property
    def persone(self) -> list[tuple[NominaZona, list[str]]]:
        """Chi è in carica, con le sue deleghe."""
        return [(n, self.deleghe.get(n.capo_id, [])) for n in self.in_carica]

    @property
    def piu_persone(self) -> bool:
        return self.posto == Posto.VARI


@dataclass
class CasellaOrganigramma:
    incarico: IncaricoZona
    posti: list[PostoOrganigramma]


@dataclass
class AreaOrganigramma:
    area: AreaIncarico
    caselle: list[CasellaOrganigramma]


def _giorno_da_mostrare(incarico: IncaricoZona) -> datetime.date:
    """Oggi, riportato dentro l'anno dell'incarico: la chiusura per un anno
    finito, il primo giorno per uno che deve iniziare."""
    anno = AnnoAssociativo(anno=incarico.anno_scout)
    return min(max(timezone.localdate(), anno.data_inizio), anno.data_fine)


def casella(incarico: IncaricoZona, *, anche_future: bool = True) -> CasellaOrganigramma:
    """Chi ricopre ogni posto nel giorno da mostrare e, con `anche_future`, chi è
    già stato nominato per dopo. Dove stanno più persone ci sono tutte, in ordine
    di cognome."""
    giorno = _giorno_da_mostrare(incarico)
    finito = giorno == AnnoAssociativo(anno=incarico.anno_scout).data_fine
    posti = {p: PostoOrganigramma(p) for p in incarico.posti}
    for n in sorted(incarico.nomine.all(), key=lambda n: n.data_inizio):
        posto = posti.get(Posto(n.posto))
        if posto is None or n.data_fine < giorno or (n.futura and not anche_future):
            continue
        if n.data_inizio > giorno:
            if n.cessata_il is None:
                posto.prossime.append(n)
        elif n.cessata_il is None or (finito and n.cessata_il >= giorno):
            posto.in_carica = [*posto.in_carica, n] if posto.piu_persone else [n]
    for posto in posti.values():
        if posto.piu_persone:
            for elenco in (posto.in_carica, posto.prossime):
                elenco.sort(key=lambda n: (n.capo.cognome.lower(), n.capo.nome.lower()))
    return CasellaOrganigramma(incarico, list(posti.values()))


def organigramma(anno: int, *, anche_future: bool = False) -> list[AreaOrganigramma]:
    """Le nomine preparate e non ancora iniziate solo con `anche_future`: le
    vede chi gestisce l'organigramma. Accanto a chi è in Comitato ci sono le sue
    deleghe in corso."""
    incarichi = list(
        IncaricoZona.objects.filter(anno_scout=anno)
        .prefetch_related("gruppi_tutoraggio", "nomine__capo")
        .order_by("ordine", "nome")
    )
    aree = [
        AreaOrganigramma(
            area,
            [casella(i, anche_future=anche_future) for i in incarichi if i.area == area],
        )
        for area in AreaIncarico
    ]
    caselle = {a.area: a.caselle for a in aree}
    deleghe: dict[str, list[str]] = {}
    for delega in caselle[AreaIncarico.DELEGHE]:
        for n in (n for p in delega.posti for n in p.in_carica):
            deleghe.setdefault(n.capo_id, []).append(delega.incarico.nome)
    for posto in (p for c in caselle[AreaIncarico.COMITATO] for p in c.posti):
        posto.deleghe = deleghe
    return aree


def _pattuglia_dell_incarico(incarico: IncaricoZona, attuale: Organo | None) -> Organo | None:
    """La pattuglia che spetta all'incarico. Quella di branca è una sola e
    permanente; quella di incarico nasce qui e si riconosce dal nome, così chi
    ricrea l'incarico in un altro anno ritrova la stessa, con le sue riunioni."""
    if incarico.pattuglia == PattugliaIncarico.AUTORIZZAZIONI:
        return Organo.objects.get(tipo=TipoOrgano.BRANCA, branca=incarico.ruolo_branca)
    if incarico.pattuglia == PattugliaIncarico.NESSUNA:
        return None
    nome = incarico.nome_pattuglia
    omonima = Organo.objects.filter(tipo=TipoOrgano.INCARICO, nome=nome).first()
    if attuale is None or attuale.tipo != TipoOrgano.INCARICO or attuale == omonima:
        return omonima or Organo.objects.create(tipo=TipoOrgano.INCARICO, nome=nome)
    if omonima is not None:
        raise ValidationError({"nome_pattuglia": "C'è già una pattuglia con questo nome."})
    attuale.nome = nome
    attuale.save(update_fields=["nome"])
    return attuale


def _normalizza_invito(incarico: IncaricoZona) -> None:
    """Comitato Allargato: chi è in Comitato ne fa parte di diritto, gli
    incaricati di Branche e Settori sono sempre invitati. Per gli altri vale la
    scelta di chi crea l'incarico."""
    if incarico.area == AreaIncarico.COMITATO or incarico.partecipa_comitato != Partecipazione.NO:
        incarico.invitato_allargato = False
    elif incarico.area in (AreaIncarico.BRANCHE, AreaIncarico.SETTORI):
        incarico.invitato_allargato = True


def _nome_libero(nome: str, occupati: set[str]) -> str:
    """Il nome iniziale di un fisso, con un numero se un altro incarico dello
    stesso anno si chiama già così."""
    libero, n = nome, 1
    while libero in occupati:
        n += 1
        libero = f"{nome} ({n})"
    return libero


@transaction.atomic
def assicura_incarichi_fissi(anno: int) -> int:
    """Crea gli incarichi fissi che mancano in `anno` e restituisce quanti. Solo
    per l'anno in corso e il prossimo, e solo a modulo acceso. Quelli esistenti
    non si toccano mai."""
    corrente = anno_scout_corrente()
    if anno not in (corrente, corrente + 1) or not modulo.attivo():
        return 0
    dell_anno = IncaricoZona.objects.filter(anno_scout=anno)
    if dell_anno.exclude(fisso="").count() == len(INCARICHI_FISSI):
        return 0
    # Serializza due richieste contemporanee: la seconda li trova già creati.
    ImpostazioniPiattaforma.objects.select_for_update().get(pk=1)
    righe = list(dell_anno.values_list("fisso", "nome"))
    esistenti = {fisso for fisso, _ in righe}
    nomi = {nome for _, nome in righe}
    creati = 0
    for ordine, (fisso, definizione) in enumerate(INCARICHI_FISSI.items(), start=1):
        if fisso in esistenti:
            continue
        incarico = IncaricoZona(
            anno_scout=anno,
            fisso=fisso,
            nome=_nome_libero(IncaricoFisso(fisso).label, nomi),
            ordine=ordine,
            **vars(definizione),
        )
        if incarico.area == AreaIncarico.COMITATO:
            incarico.livello_foca_minimo = BREVETTO
        _normalizza_invito(incarico)
        incarico.organo = _pattuglia_dell_incarico(incarico, None)
        incarico.full_clean()
        incarico.save()
        nomi.add(incarico.nome)
        creati += 1
    return creati


@transaction.atomic
def assicura_incarichi_fissi_in_corso() -> int:
    corrente = anno_scout_corrente()
    return sum(assicura_incarichi_fissi(anno) for anno in (corrente, corrente + 1))


def _controlla_struttura(incarico: IncaricoZona, precedente: IncaricoZona | None) -> None:
    """Il Comitato ha solo incarichi fissi, più quelli che c'erano già, e di un
    incarico fisso non si cambia ciò che lo definisce."""
    if incarico.area == AreaIncarico.COMITATO and (
        precedente is None or precedente.area != AreaIncarico.COMITATO
    ):
        errore = "Nel Comitato ci sono solo gli incarichi previsti ogni anno: scegli un'altra area."
        raise ValidationError({"area": errore})
    if precedente is None:
        return
    if incarico.anno_scout != precedente.anno_scout:
        raise ValidationError("L'anno di un incarico non si cambia.")
    if incarico.fisso != precedente.fisso or (
        precedente.fisso
        and any(getattr(incarico, c) != getattr(precedente, c) for c in CAMPI_BLOCCATI_FISSI)
    ):
        raise ValidationError(
            "Questo incarico c'è ogni anno: area, posti, ruolo, livello Fo.Ca. e partecipazione "
            "al Comitato non si cambiano."
        )


def _aggiorna_pattuglie_attive() -> None:
    """Una pattuglia di incarico senza più incarichi resta consultabile, ma non
    si propone più fra quelle in attività."""
    pattuglie = Organo.objects.filter(tipo=TipoOrgano.INCARICO)
    pattuglie.filter(incarichi__isnull=False).update(attivo=True)
    pattuglie.filter(incarichi__isnull=True).update(attivo=False)


@vieta_in_impersonificazione("nomina_zona")
@transaction.atomic
def salva_incarico(
    request, incarico: IncaricoZona, gruppi_tutoraggio: Iterable[Gruppo]
) -> IncaricoZona:
    """Crea o modifica un incarico. Con qualcuno in carica le regole valgono
    anche per lui: i posti non cambiano e nel Comitato serve il livello 5."""
    verifica_gestore(request.user)
    if incarico.area == AreaIncarico.COMITATO:
        incarico.livello_foca_minimo = BREVETTO
    _normalizza_invito(incarico)
    if incarico.pattuglia != PattugliaIncarico.MANUALE:
        incarico.nome_pattuglia = ""
    elif not incarico.nome_pattuglia:
        incarico.nome_pattuglia = f"Pattuglia {incarico.nome}"[:120]
    precedente = (
        IncaricoZona.objects.select_for_update().get(pk=incarico.pk) if incarico.pk else None
    )
    _controlla_struttura(incarico, precedente)
    incarico.full_clean()

    attuale: Organo | None = None
    in_carica: list[NominaZona] = []
    if precedente is not None:
        attuale = precedente.organo
        in_carica = list(
            incarico.nomine.filter(cessata_il__isnull=True).select_related("capo__utente")
        )
        if in_carica and incarico.posti != precedente.posti:
            campo = "diarchia" if incarico.diarchia != precedente.diarchia else "piu_persone"
            raise ValidationError(
                {campo: "Per cambiare i posti, cessa prima l'incarico di chi lo ricopre."}
            )
        for n in in_carica:
            messaggio, blocca = controlla_livello(incarico, n.livello_foca_alla_nomina)
            if blocca:
                raise ValidationError(f"{n.capo.nome} {n.capo.cognome}: {messaggio}")

    incarico.organo = _pattuglia_dell_incarico(incarico, attuale)
    incarico.save()
    _aggiorna_pattuglie_attive()
    incarico.gruppi_tutoraggio.set(gruppi_tutoraggio)
    for n in in_carica:
        allinea_ruoli(n.capo, assegnato_da=request.user)
    return incarico


@vieta_in_impersonificazione("cancellazione")
@transaction.atomic
def elimina_incarico(request, incarico: IncaricoZona) -> None:
    """Solo un incarico inserito per errore, mai ricoperto da nessuno: le nomine
    sono storia e non si cancellano."""
    verifica_gestore(request.user)
    if incarico.fisso:
        raise ValidationError("Questo incarico c'è ogni anno: non si può eliminare.")
    if incarico.nomine.exists():
        raise ValidationError("L'incarico ha già avuto una nomina: non si può eliminare.")
    incarico.delete()
    _aggiorna_pattuglie_attive()


def anno_da_copiare(anno: int) -> int | None:
    """Ultimo anno con un organigramma, se quello di `anno` è ancora vuoto. Soli
    incarichi fissi mai ricoperti valgono come vuoto."""
    usati = IncaricoZona.objects.filter(Q(fisso="") | Q(nomine__isnull=False))
    if usati.filter(anno_scout=anno).exists():
        return None
    return (
        usati.filter(anno_scout__lt=anno)
        .order_by("-anno_scout")
        .values_list("anno_scout", flat=True)
        .first()
    )


def _libera_i_nomi(fissi: dict[str, IncaricoZona], origini: list[IncaricoZona]) -> None:
    """Prima della copia: i nomi in arrivo possono scambiarsi fra loro o essere
    già di un fisso che l'origine non ha."""
    in_arrivo = {o.nome for o in origini}
    dell_anno = IncaricoZona.objects.filter(pk__in=[f.pk for f in fissi.values()])
    dell_anno.update(nome=F("fisso"))
    for codice in fissi.keys() - {o.fisso for o in origini}:
        nome = _nome_libero(fissi[codice].nome, in_arrivo)
        in_arrivo.add(nome)
        dell_anno.filter(fisso=codice).update(nome=nome)


@vieta_in_impersonificazione("nomina_zona")
@transaction.atomic
def duplica_anno(request, anno: int) -> int:
    """Copia gli incarichi dell'ultimo organigramma in `anno`, ancora vuoto: i
    fissi si aggiornano, gli altri si creano. Le persone non si copiano, tranne
    chi ha un mandato che continua nel nuovo anno: la sua nomina prosegue con la
    stessa scadenza e il ruolo non si interrompe. Restituisce il numero di
    incarichi copiati."""
    verifica_gestore(request.user)
    assicura_incarichi_fissi(anno)
    da_copiare = anno_da_copiare(anno)
    if da_copiare is None:
        raise ValidationError(
            "L'organigramma di questo anno non è vuoto, o non c'è da dove copiare."
        )
    inizio = AnnoAssociativo(anno=anno).data_inizio
    origini = list(IncaricoZona.objects.filter(anno_scout=da_copiare))
    fissi = {i.fisso: i for i in IncaricoZona.objects.filter(anno_scout=anno)}
    _libera_i_nomi(fissi, origini)
    for origine in origini:
        proseguono = list(origine.nomine.filter(cessata_il__isnull=True, data_fine__gte=inizio))
        if origine.fisso in fissi:
            incarico = fissi[origine.fisso]
            for campo in CAMPI_COPIATI_FISSI:
                setattr(incarico, campo, getattr(origine, campo))
            if not {n.posto for n in proseguono} <= set(incarico.posti):
                # Un mandato che continua tiene il suo posto.
                incarico.diarchia, incarico.piu_persone = origine.diarchia, origine.piu_persone
        else:
            incarico = IncaricoZona.objects.get(pk=origine.pk)
            incarico.pk = None
            incarico._state.adding = True
            incarico.anno_scout = anno
        incarico.save()
        incarico.gruppi_tutoraggio.set(origine.gruppi_tutoraggio.all())
        for n in proseguono:
            NominaZona.objects.create(
                incarico=incarico,
                capo_id=n.capo_id,
                posto=n.posto,
                data_inizio=n.data_inizio,
                data_fine=n.data_fine,
                livello_foca_alla_nomina=n.livello_foca_alla_nomina,
                motivo_deroga=n.motivo_deroga,
                nominato_da=request.user,
                riportata_da=n,
            )
    return len(origini)
