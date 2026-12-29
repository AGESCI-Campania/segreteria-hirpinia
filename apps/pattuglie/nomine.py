"""Nomine nell'organigramma di Zona (D-72). Unico punto per nominare, cessare e
dare l'accesso agli incaricati: `verifica_nomina()` dice che cosa impedisce la
nomina, che cosa va solo segnalato e se serve un motivo."""

from __future__ import annotations

import datetime
import logging
from collections.abc import Iterable
from dataclasses import dataclass, field

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import F, Q, QuerySet
from django.utils import timezone

from apps.accounts.audit import vieta_in_impersonificazione
from apps.accounts.inviti import crea_invito, verifica_template_invito
from apps.accounts.models import StatoUtente, TipoUtente, Utente
from apps.anagrafica.censimenti import ultimo_censimento
from apps.anagrafica.collegamento import account_del_capo, collega_capo
from apps.anagrafica.foca import etichetta_livello, livello_noto
from apps.anagrafica.models import Capo, CensimentoCapo
from apps.anagrafica.sesso import sesso_da_capo
from apps.organizzazione.models import AnnoAssociativo

from . import durata
from .models import (
    AreaIncarico,
    ComponenteOrgano,
    IncaricoZona,
    NominaZona,
    OrigineComponente,
    Partecipazione,
    Posto,
    Tutoraggio,
)
from .permessi import puo_gestire_organigramma
from .ruoli import accessi_dell_incarico, allinea_ruoli

logger = logging.getLogger(__name__)

# Oltre è di sicuro una data sbagliata.
ANNI_AL_MASSIMO = 20


class InvitoNonInviato(Exception):
    """L'account è pronto e collegato, ma l'email di invito non è partita."""


@dataclass
class EsitoVerifica:
    censimento: CensimentoCapo | None
    livello: int | None
    account: Utente | None
    accessi: list[str]
    blocchi: list[str] = field(default_factory=list)
    avvisi: list[str] = field(default_factory=list)
    serve_motivo: bool = False

    @property
    def livello_esteso(self) -> str:
        return etichetta_livello(self.livello)


def verifica_gestore(utente: Utente) -> None:
    if not puo_gestire_organigramma(utente):
        raise PermissionDenied("Solo Segreteria, RdZ e amministratori modificano l'organigramma.")


def fine_anno(incarico: IncaricoZona) -> datetime.date:
    """La chiusura del suo anno associativo. La fine di una nomina la propone
    `durata.proposta()`."""
    return AnnoAssociativo(anno=incarico.anno_scout).data_fine


def inizio_predefinito(incarico: IncaricoZona, posto: str) -> datetime.date:
    """Oggi, o il primo giorno dell'anno se deve ancora iniziare, o il giorno
    dopo l'ultima nomina del posto, se è per una persona sola."""
    inizio = max(timezone.localdate(), AnnoAssociativo(anno=incarico.anno_scout).data_inizio)
    if posto == Posto.VARI:
        return inizio
    aperte = NominaZona.objects.aperte().filter(incarico__in=incarico.in_ogni_anno(), posto=posto)
    fini = aperte.values_list("data_fine", flat=True)
    return max([inizio, *(fine + datetime.timedelta(days=1) for fine in fini)])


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


def manca_la_copia(anno: int) -> str:
    """Il messaggio se l'organigramma di `anno` va prima copiato: iniziandolo da
    capo, i mandati che continuano non si potrebbero più riportare."""
    precedente = anno_da_copiare(anno)
    if precedente is None:
        return ""
    inizio = AnnoAssociativo(anno=anno).data_inizio
    continuano = NominaZona.objects.filter(
        incarico__anno_scout=precedente, cessata_il__isnull=True, data_fine__gte=inizio
    )
    if not continuano.exists():
        return ""
    return (
        "Ci sono mandati che continuano in questo anno: prima copia l'organigramma dell'anno "
        "precedente, dalla pagina dell'organigramma."
    )


def _troppo_lunga(data_inizio: datetime.date, data_fine: datetime.date) -> list[str]:
    da = max(timezone.localdate(), data_inizio)
    if data_fine > durata.sposta(da, 12 * ANNI_AL_MASSIMO):
        return [f"L'incarico non può durare più di {ANNI_AL_MASSIMO} anni."]
    return []


def _controlla_date(
    incarico: IncaricoZona, data_inizio: datetime.date, data_fine: datetime.date
) -> list[str]:
    oggi = timezone.localdate()
    anno = AnnoAssociativo(anno=incarico.anno_scout)
    blocchi = _troppo_lunga(data_inizio, data_fine)
    if data_fine < data_inizio:
        blocchi.append("La fine dell'incarico viene prima dell'inizio.")
    elif data_fine < oggi:
        blocchi.append("La fine dell'incarico è già passata.")
    if data_inizio > anno.data_fine:
        blocchi.append(
            f"L'incarico è di un anno associativo che finisce il {anno.data_fine:%d/%m/%Y}: "
            "nomina la persona nell'organigramma dell'anno successivo."
        )
    if data_inizio < anno.data_inizio and anno.data_inizio > oggi:
        blocchi.append(
            f"L'anno associativo dell'incarico inizia il {anno.data_inizio:%d/%m/%Y}: "
            "la nomina non può partire prima."
        )
    return blocchi


def controlla_livello(incarico: IncaricoZona, livello: int | None) -> tuple[str, bool]:
    """Messaggio (vuoto se va tutto bene) e se è un blocco. Un livello non noto
    vale come sotto soglia."""
    if not incarico.controlla_foca:
        return "", False
    if livello_noto(livello) and livello is not None and livello >= incarico.livello_foca_minimo:
        return "", False
    minimo = etichetta_livello(incarico.livello_foca_minimo)
    if livello_noto(livello):
        messaggio = f"Livello Fo.Ca. {etichetta_livello(livello)}, sotto il minimo {minimo}."
    else:
        messaggio = f"Livello Fo.Ca. non noto in anagrafica: il minimo è {minimo}."
    return messaggio, incarico.area == AreaIncarico.COMITATO


def _controlla_sesso(capo: Capo, posto: str, esito: EsitoVerifica) -> None:
    if posto in (Posto.UNICO, Posto.VARI):
        return
    sesso = sesso_da_capo(capo)
    if not sesso:
        esito.avvisi.append(
            "Il sesso non risulta in anagrafica: controlla che sia la persona giusta per il "
            f"{Posto(posto).label.lower()}."
        )
    elif sesso != posto:
        esito.blocchi.append(
            f"Il {Posto(posto).label.lower()} non si può assegnare a questa persona: con la "
            "diarchia servono un uomo e una donna."
        )


def _nel_comitato(data_inizio: datetime.date, data_fine: datetime.date) -> QuerySet[NominaZona]:
    return (
        NominaZona.objects.aperte()
        .filter(data_inizio__lte=data_fine, data_fine__gte=data_inizio)
        .exclude(incarico__partecipa_comitato=Partecipazione.NO)
    )


def membri_da_scegliere(incarico: IncaricoZona, posto: str) -> list[Capo]:
    """Chi è in Comitato oggi, o all'inizio dell'anno se deve ancora iniziare: si
    propongono per una delega che va di preferenza a loro."""
    giorno = max(timezone.localdate(), AnnoAssociativo(anno=incarico.anno_scout).data_inizio)
    capi = Capo.objects.filter(
        attivo=True, pk__in=_nel_comitato(giorno, giorno).values("capo")
    ).order_by("cognome", "nome")
    if posto not in (Posto.MASCHILE, Posto.FEMMINILE):
        return list(capi)
    return [c for c in capi if sesso_da_capo(c) in ("", posto)]


def _deleghe_piu_lunghe(
    capo: Capo, data_inizio: datetime.date, data_fine: datetime.date
) -> list[str]:
    """Deleghe ricevute prima di entrare in Comitato: finirebbero dopo il mandato."""
    deleghe = NominaZona.objects.aperte().filter(
        capo=capo,
        incarico__area=AreaIncarico.DELEGHE,
        data_inizio__lte=data_fine,
        data_fine__gt=max(data_fine, durata.fine_mandato(capo, data_inizio) or data_fine),
    )
    nomi = dict.fromkeys(deleghe.values_list("incarico__nome", flat=True))
    return [
        f"La delega «{nome}» finisce dopo questo mandato. Può restare così: se invece deve finire "
        "insieme, anticipa il suo ultimo giorno."
        for nome in nomi
    ]


def _oltre_il_mandato(capo: Capo, giorno: datetime.date, data_fine: datetime.date) -> list[str]:
    """Una delega può finire dopo il mandato in Comitato: si segnala soltanto."""
    mandato = durata.fine_mandato(capo, giorno)
    if mandato is None or data_fine <= mandato:
        return []
    return [
        f"Il suo mandato in Comitato finisce il {mandato:%d/%m/%Y}: la delega continua anche dopo."
    ]


def _occupato(
    incarichi: QuerySet[IncaricoZona],
    capo: Capo,
    posto: str,
    data_inizio: datetime.date,
    data_fine: datetime.date,
    *,
    escluse: Iterable[int] = (),
) -> list[str]:
    """Perché in quelle date il posto, o la persona, non è libero. `incarichi` è lo
    stesso incarico negli organigrammi di ogni anno: un mandato ne attraversa più
    d'uno. `escluse` è la nomina che si sta prolungando."""
    sovrapposte = (
        NominaZona.objects.aperte()
        .filter(incarico__in=incarichi, data_inizio__lte=data_fine, data_fine__gte=data_inizio)
        .exclude(pk__in=list(escluse))
    )
    occupanti = sovrapposte.filter(posto=posto).exclude(posto=Posto.VARI)
    # La stessa nomina riportata nell'anno dopo dà lo stesso messaggio.
    blocchi = list(
        dict.fromkeys(
            f"Il posto è occupato da {occupante.capo.nome} {occupante.capo.cognome} dal "
            f"{occupante.data_inizio:%d/%m/%Y} al {occupante.data_fine:%d/%m/%Y}: cambia le "
            "date, o chiudi prima quell'incarico."
            for occupante in occupanti.select_related("capo")
        )
    )
    if sovrapposte.filter(capo=capo).exists():
        blocchi.append("La persona ha già questo incarico in quelle date.")
    return blocchi


def verifica_nomina(
    incarico: IncaricoZona,
    capo: Capo,
    posto: str,
    data_inizio: datetime.date,
    data_fine: datetime.date,
) -> EsitoVerifica:
    censimento = ultimo_censimento(capo, incarico.anno_scout)
    a_mano = censimento is not None and censimento.livello_foca_manuale
    # Un livello indicato a mano, anche da un capogruppo, non apre il Comitato: vale
    # come non noto, e così resta scritto nella nomina (D-76).
    non_vale = a_mano and incarico.area == AreaIncarico.COMITATO
    esito = EsitoVerifica(
        censimento=censimento,
        livello=censimento.livello_foca if censimento and not non_vale else None,
        account=account_del_capo(capo),
        accessi=accessi_dell_incarico(incarico),
    )

    if posto not in incarico.posti:
        esito.blocchi.append("Questo posto non è previsto dall'incarico.")
        return esito
    if not capo.attivo or censimento is None:
        esito.blocchi.append("La persona non risulta fra i capi censiti in Zona.")
    esito.blocchi += _controlla_date(incarico, data_inizio, data_fine)
    if da_copiare := manca_la_copia(incarico.anno_scout):
        esito.blocchi.append(da_copiare)

    esito.blocchi += _occupato(incarico.in_ogni_anno(), capo, posto, data_inizio, data_fine)

    _controlla_sesso(capo, posto, esito)
    if incarico.area == AreaIncarico.DELEGHE:
        if not _nel_comitato(data_inizio, data_fine).filter(capo=capo).exists():
            preferenza = "Questa delega va di preferenza a chi è in Comitato. "
            esito.avvisi.append(
                f"{preferenza if incarico.preferenza_comitato else ''}In quelle date la persona "
                "non fa parte del Comitato di Zona. Può ricevere la delega lo stesso, ma la "
                "delega non la fa entrare nel Comitato."
            )
        esito.avvisi += _oltre_il_mandato(capo, data_inizio, data_fine)
    elif incarico.area == AreaIncarico.COMITATO:
        esito.avvisi += _deleghe_piu_lunghe(capo, data_inizio, data_fine)
    esito.avvisi += durata.avvisi(incarico, capo, data_inizio, data_fine)

    if censimento is not None:
        messaggio, blocca = controlla_livello(incarico, esito.livello)
        if messaggio and non_vale:
            messaggio = (
                "Il livello Fo.Ca. è stato indicato a mano e per il Comitato non vale: serve "
                "quello della ricerca soci."
            )
        elif a_mano and incarico.controlla_foca:
            esito.avvisi.append(
                "Il livello Fo.Ca. è stato indicato a mano: la ricerca soci non lo ha ancora "
                "confermato."
            )
        if messaggio and blocca:
            esito.blocchi.append(messaggio)
        elif messaggio:
            esito.avvisi.append(messaggio)
            esito.serve_motivo = True
        if censimento.anno_scout != incarico.anno_scout:
            anno = censimento.anno_scout
            esito.avvisi.append(
                f"Non risulta ancora censito in questo anno: i dati sono del {anno - 1}/{anno}."
            )
    return esito


def _libera_scadute(incarico: IncaricoZona) -> None:
    """Una nomina scaduta libera il posto: si chiude alla sua fine prevista."""
    for scaduta in incarico.nomine.filter(
        cessata_il__isnull=True, data_fine__lt=timezone.localdate()
    ):
        scaduta.cessata_il = scaduta.data_fine
        scaduta.save(update_fields=["cessata_il"])


def riporta(nomina_zona: NominaZona, incarico: IncaricoZona, chi: Utente | None) -> NominaZona:
    """La stessa nomina nell'organigramma di un anno dopo."""
    return NominaZona.objects.create(
        incarico=incarico,
        capo_id=nomina_zona.capo_id,
        posto=nomina_zona.posto,
        data_inizio=nomina_zona.data_inizio,
        data_fine=nomina_zona.data_fine,
        livello_foca_alla_nomina=nomina_zona.livello_foca_alla_nomina,
        motivo_deroga=nomina_zona.motivo_deroga,
        nominato_da=chi,
        riportata_da=nomina_zona,
    )


def _riporta(nuova: NominaZona, anni_dopo: list[IncaricoZona], chi: Utente) -> None:
    """Negli organigrammi già preparati: in quelli ancora vuoti la porta la copia
    dell'anno (`organigramma.duplica_anno()`)."""
    ultima = nuova
    for incarico in anni_dopo:
        inizio = AnnoAssociativo(anno=incarico.anno_scout).data_inizio
        if nuova.data_fine < inizio or anno_da_copiare(incarico.anno_scout) is not None:
            return
        if nuova.posto in incarico.posti:
            _libera_scadute(incarico)
            ultima = riporta(ultima, incarico, chi)


@vieta_in_impersonificazione("nomina_zona")
@transaction.atomic
def nomina(
    request,
    *,
    incarico: IncaricoZona,
    capo: Capo,
    posto: str,
    data_inizio: datetime.date,
    data_fine: datetime.date,
    motivo: str = "",
) -> NominaZona:
    """Registra la nomina, anche per una data futura, e apre il Ruolo in Zona da
    quel giorno, se il capo ha un account."""
    verifica_gestore(request.user)
    # Il blocco serializza due nomine contemporanee sullo stesso posto, anche da
    # organigrammi di anni diversi.
    ogni_anno = {
        i.pk: i for i in incarico.in_ogni_anno().select_for_update().order_by("anno_scout", "pk")
    }
    incarico = ogni_anno[incarico.pk]
    esito = verifica_nomina(incarico, capo, posto, data_inizio, data_fine)
    if esito.blocchi:
        raise ValidationError(esito.blocchi)
    motivo = motivo.strip()
    if esito.serve_motivo and not motivo:
        raise ValidationError("Sotto il livello Fo.Ca. minimo serve un motivo.")

    _libera_scadute(incarico)
    nuova = NominaZona(
        incarico=incarico,
        capo=capo,
        posto=posto,
        data_inizio=data_inizio,
        data_fine=data_fine,
        livello_foca_alla_nomina=esito.livello,
        motivo_deroga=motivo if esito.serve_motivo else "",
        nominato_da=request.user,
    )
    nuova.full_clean()
    nuova.save()
    anni_dopo = [i for i in ogni_anno.values() if i.anno_scout > incarico.anno_scout]
    _riporta(nuova, anni_dopo, request.user)

    if capo.utente_id is None and esito.account is not None:
        collega_capo(capo, esito.account, assegnato_da=request.user)  # allinea anche i ruoli
    else:
        allinea_ruoli(capo, assegnato_da=request.user)
    return nuova


def _catena(nomina_zona: NominaZona) -> list[NominaZona]:
    """La nomina e i suoi riporti negli anni prima e dopo: è un solo incarico."""
    catena = [nomina_zona]
    precedente = nomina_zona.riportata_da
    while precedente is not None:
        catena.append(precedente)
        precedente = precedente.riportata_da
    successiva = NominaZona.objects.filter(riportata_da=nomina_zona).first()
    while successiva is not None:
        catena.append(successiva)
        successiva = NominaZona.objects.filter(riportata_da=successiva).first()
    return catena


def _incarichi_della_catena(catena: Iterable[NominaZona]) -> QuerySet[IncaricoZona]:
    """L'incarico in ogni anno, anche se in uno ha cambiato nome."""
    ogni_anno = {i.pk for n in catena for i in n.incarico.in_ogni_anno()}
    return IncaricoZona.objects.filter(pk__in=ogni_anno)


def _arriva_al_suo_anno(nomina_zona: NominaZona, data_fine: datetime.date) -> bool:
    return data_fine >= AnnoAssociativo(anno=nomina_zona.incarico.anno_scout).data_inizio


def verifica_scadenza(
    nomina_zona: NominaZona, nuova_fine: datetime.date
) -> tuple[list[str], list[str]]:
    """Che cosa impedisce di prolungare la nomina e che cosa va solo segnalato. Il
    livello Fo.Ca. non si chiede di nuovo: vale quello della nomina."""
    oggi = timezone.localdate()
    capo, incarico, inizio = nomina_zona.capo, nomina_zona.incarico, nomina_zona.data_inizio
    if nomina_zona.cessata_il is not None or nomina_zona.data_fine < oggi:
        return ["L'incarico è già finito: serve una nuova nomina."], []
    if nuova_fine <= nomina_zona.data_fine:
        return [
            f"L'incarico finisce già il {nomina_zona.data_fine:%d/%m/%Y}: qui si sceglie solo una "
            "data più lontana. Per finire prima usa la cessazione."
        ], []
    catena = _catena(nomina_zona)
    blocchi = _troppo_lunga(inizio, nuova_fine)
    if not capo.attivo:
        blocchi.append("La persona non risulta fra i capi censiti in Zona.")
    blocchi += _occupato(
        _incarichi_della_catena(catena),
        capo,
        nomina_zona.posto,
        inizio,
        nuova_fine,
        escluse=[n.pk for n in catena],
    )
    for n in catena:
        # Chiusa quando la fine era stata anticipata: qui andrebbe riaperta.
        riaperta = n.cessata_il is not None and _arriva_al_suo_anno(n, nuova_fine)
        if riaperta and n.posto not in n.incarico.posti:
            anno = n.incarico.anno_scout
            blocchi.append(
                f"Nell'organigramma {anno - 1}/{anno} questo incarico non ha più lo stesso posto."
            )
    # La nomina e i suoi riporti partono da `inizio`: fra gli anni già fatti prima
    # di quel giorno non ci sono, quindi non si contano due volte.
    avvisi = durata.avvisi(incarico, capo, inizio, nuova_fine)
    if incarico.area == AreaIncarico.DELEGHE:
        avvisi += _oltre_il_mandato(capo, max(oggi, inizio), nuova_fine)
    return blocchi, avvisi


@vieta_in_impersonificazione("nomina_zona")
@transaction.atomic
def cambia_scadenza(request, nomina_zona: NominaZona, nuova_fine: datetime.date) -> None:
    """Prolunga una nomina in corso o futura, con il suo ruolo, negli organigrammi in
    cui c'è e in quelli già preparati a cui ora arriva. Per anticipare c'è
    `cessa()`."""
    verifica_gestore(request.user)
    # Come in `nomina()`: nel frattempo nessun altro può prendere il posto.
    ogni_anno = list(
        _incarichi_della_catena(_catena(nomina_zona))
        .select_for_update()
        .order_by("anno_scout", "pk")
    )
    # Riletta con il blocco: qualcuno può averla appena chiusa.
    nomina_zona = (
        NominaZona.objects.select_for_update(of=("self",))
        .select_related("incarico", "capo__utente")
        .get(pk=nomina_zona.pk)
    )
    blocchi, _ = verifica_scadenza(nomina_zona, nuova_fine)
    if blocchi:
        raise ValidationError(blocchi)
    catena = sorted(_catena(nomina_zona), key=lambda n: n.incarico.anno_scout)
    for n in catena:
        if not _arriva_al_suo_anno(n, nuova_fine):
            continue
        if n.cessata_il is not None:
            _libera_scadute(n.incarico)
            n.cessata_il = None
        n.data_fine = nuova_fine
        n.save(update_fields=["cessata_il", "data_fine"])
    ultima = catena[-1]
    if ultima.cessata_il is None:
        anni_dopo = [i for i in ogni_anno if i.anno_scout > ultima.incarico.anno_scout]
        _riporta(ultima, anni_dopo, request.user)
    allinea_ruoli(nomina_zona.capo, assegnato_da=request.user)


def _chiudi_catena(nomina_zona: NominaZona, ultimo_giorno: datetime.date) -> None:
    oggi = timezone.localdate()
    for n in _catena(nomina_zona):
        if n.cessata_il is not None:
            continue
        # Chiusura immediata, nomina che partirebbe dopo, o riporto in un anno a
        # cui l'incarico non arriva più.
        if (
            ultimo_giorno <= oggi
            or n.data_inizio > ultimo_giorno
            or AnnoAssociativo(anno=n.incarico.anno_scout).data_inizio > ultimo_giorno
        ):
            n.cessata_il = min(oggi, n.data_fine)
        else:
            n.data_fine = min(ultimo_giorno, n.data_fine)
        n.save(update_fields=["cessata_il", "data_fine"])


@dataclass
class _Legato:
    """Una delega o un gruppo in tutoraggio che dipende dal mandato in Comitato."""

    cosa: NominaZona | Tutoraggio
    giorno: datetime.date  # da quando conta: oggi, o l'inizio se è futuro
    fine: datetime.date
    mandato: datetime.date  # fin dove lo copre il Comitato adesso


def _legati_al_mandato(capo: Capo) -> list[_Legato]:
    """Ciò che la persona ha come membro del Comitato, in corso o futuro. Una
    delega avuta senza esserne membro non dipende da nessun mandato."""
    oggi = timezone.localdate()
    deleghe = (
        NominaZona.objects.aperte()
        .filter(capo=capo, incarico__area=AreaIncarico.DELEGHE)
        .select_related("incarico")
    )
    tutoraggi = Tutoraggio.objects.filter(
        Q(al__gte=F("dal")), capo=capo, al__gte=oggi
    ).select_related("gruppo")
    legati = []
    righe: list[tuple[NominaZona | Tutoraggio, datetime.date, datetime.date]] = [
        *((n, n.data_inizio, n.data_fine) for n in deleghe),
        *((t, t.dal, t.al) for t in tutoraggi),
    ]
    for cosa, inizio, fine in righe:
        giorno = max(oggi, inizio)
        mandato = durata.fine_mandato(capo, giorno)
        if mandato is not None:
            legati.append(_Legato(cosa, giorno, fine, mandato))
    return legati


def _chiudi_con_il_mandato(capo: Capo, legati: list[_Legato], ultimo_giorno: datetime.date) -> None:
    """Un altro mandato in corso, o che segue senza interruzioni, tiene aperti
    deleghe e gruppi in tutoraggio."""
    oggi = timezone.localdate()
    for legato in legati:
        coperto = durata.fine_mandato(capo, legato.giorno)
        if coperto == legato.mandato:
            continue
        # Un mandato chiuso oggi non copre più nemmeno oggi.
        limite = coperto or (ultimo_giorno if ultimo_giorno > oggi else oggi - durata.UN_GIORNO)
        if legato.fine <= limite:
            continue
        if isinstance(legato.cosa, Tutoraggio):
            legato.cosa.al = limite
            legato.cosa.save(update_fields=["al"])
        else:
            legato.cosa.refresh_from_db()  # può averla già chiusa la sua catena
            _chiudi_catena(legato.cosa, limite)


@dataclass
class SiChiudono:
    """Le deleghe le sceglie chi chiude il mandato, i gruppi si chiudono comunque."""

    deleghe: list[NominaZona] = field(default_factory=list)
    tutoraggi: list[Tutoraggio] = field(default_factory=list)


def si_chiudono_con(nomina_zona: NominaZona) -> SiChiudono:
    """Che cosa finirebbe insieme a questo mandato, da mostrare prima di cessarlo.
    Una delega riportata in più anni compare una volta sola."""
    esito = SiChiudono()
    if nomina_zona.incarico.area != AreaIncarico.COMITATO:
        return esito
    catena = [n.pk for n in _catena(nomina_zona)]
    viste: set[int] = set()
    for legato in _legati_al_mandato(nomina_zona.capo):
        coperto = durata.fine_mandato(nomina_zona.capo, legato.giorno, escluse=catena)
        if coperto == legato.mandato or (coperto is not None and legato.fine <= coperto):
            continue
        if isinstance(legato.cosa, Tutoraggio):
            esito.tutoraggi.append(legato.cosa)
        elif legato.cosa.pk not in viste:
            viste |= {n.pk for n in _catena(legato.cosa)}
            esito.deleghe.append(legato.cosa)
    return esito


@vieta_in_impersonificazione("nomina_zona")
@transaction.atomic
def cessa(
    request,
    nomina_zona: NominaZona,
    ultimo_giorno: datetime.date | None = None,
    *,
    deleghe_da_tenere: Iterable[NominaZona] = (),
) -> None:
    """Chiude subito l'incarico, con il suo ruolo e le deleghe che ne discendono
    (D-26), o annulla una nomina non ancora iniziata. Con un `ultimo_giorno`
    futuro anticipa solo la scadenza: il posto si può già affidare dal giorno
    dopo. Con un mandato in Comitato finisce anche ciò che elenca
    `si_chiudono_con()`, tranne `deleghe_da_tenere`, che restano fino alla loro
    data."""
    verifica_gestore(request.user)
    if nomina_zona.cessata_il is not None:
        raise ValidationError("L'incarico è già cessato.")
    oggi = timezone.localdate()
    if ultimo_giorno is None:
        ultimo_giorno = oggi
    elif ultimo_giorno < max(oggi, nomina_zona.data_inizio):
        raise ValidationError("L'ultimo giorno non può essere già passato né prima dell'inizio.")
    elif ultimo_giorno > nomina_zona.data_fine:
        raise ValidationError(
            f"L'incarico finisce già il {nomina_zona.data_fine:%d/%m/%Y}: si può solo anticipare."
        )
    legati = (
        _legati_al_mandato(nomina_zona.capo)
        if nomina_zona.incarico.area == AreaIncarico.COMITATO
        else []
    )
    tenute = {n.pk for delega in deleghe_da_tenere for n in _catena(delega)}
    legati = [x for x in legati if isinstance(x.cosa, Tutoraggio) or x.cosa.pk not in tenute]
    _chiudi_catena(nomina_zona, ultimo_giorno)
    _chiudi_con_il_mandato(nomina_zona.capo, legati, ultimo_giorno)
    allinea_ruoli(nomina_zona.capo, assegnato_da=request.user)


@transaction.atomic
def chiudi_per_uscita(capo: Capo) -> None:
    """Il capo non è più nella Zona (D-75): si chiudono le nomine in corso e future
    e le pattuglie di incarico in cui è stato messo a mano. Non chiede permessi:
    lo chiama solo la ricerca soci, e vale anche a modulo spento. I ruoli da
    nomina li chiude chi chiama, con tutti gli altri."""
    oggi = timezone.localdate()
    for nomina_zona in NominaZona.objects.aperte().filter(capo=capo):
        nomina_zona.cessata_il = min(oggi, nomina_zona.data_fine)
        nomina_zona.save(update_fields=["cessata_il"])
    for riga in ComponenteOrgano.objects.filter(
        capo=capo, al__isnull=True, origine=OrigineComponente.MANUALE
    ):
        riga.al = max(oggi, riga.dal)
        riga.save(update_fields=["al"])
    for tutoraggio in Tutoraggio.objects.filter(capo=capo, al__gte=oggi):
        tutoraggio.al = oggi - durata.UN_GIORNO
        tutoraggio.save(update_fields=["al"])


def _crea_account(capo: Capo) -> Utente:
    if not capo.email:
        raise ValidationError("In anagrafica manca l'email: senza non si può creare l'account.")
    esistente = Utente.objects.filter(email__iexact=capo.email).first()
    if esistente is not None:
        if esistente.stato != StatoUtente.ATTIVO:
            raise ValidationError(
                "C'è già un account con questa email, ma non è attivo: va prima approvato."
            )
        raise ValidationError(
            "L'email è già usata da un altro account e non identifica con certezza questa persona."
        )
    if Utente.objects.filter(codice_socio=capo.codice_socio).exists():
        raise ValidationError(
            "C'è già un account con questo codice socio, ma non è attivo o è di un altro capo."
        )
    utente = Utente(
        email=capo.email,
        username=capo.email,
        first_name=capo.nome,
        last_name=capo.cognome,
        codice_socio=capo.codice_socio,
        tipo=TipoUtente.PERSONA,
        stato=StatoUtente.ATTIVO,
    )
    # Nessuna password finché la persona non la imposta con l'invito (D-20).
    utente.set_unusable_password()
    utente.full_clean(exclude=["password"])
    utente.save()
    return utente


@vieta_in_impersonificazione("nomina_zona")
def dai_accesso(request, nomina_zona: NominaZona) -> bool:
    """Collega l'incaricato al suo account, creandolo se manca, e gli manda
    l'invito se non ha ancora una password. Restituisce se l'invito è partito.
    L'email parte fuori dalla transazione: se fallisce, si può rimandare."""
    verifica_gestore(request.user)
    capo = nomina_zona.capo
    verifica_template_invito()
    with transaction.atomic():
        utente = account_del_capo(capo) or _crea_account(capo)
        collega_capo(capo, utente, assegnato_da=request.user)
    if utente.has_usable_password():
        return False
    try:
        crea_invito(email=utente.email, creato_da=request.user)
    except Exception:
        logger.exception("Invio dell'invito a un incaricato non riuscito (1 destinatario)")
        raise InvitoNonInviato from None
    return True
