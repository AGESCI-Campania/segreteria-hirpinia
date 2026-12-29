"""Nomine nell'organigramma di Zona (D-72). Unico punto per nominare, cessare e
dare l'accesso agli incaricati: `verifica_nomina()` dice che cosa impedisce la
nomina, che cosa va solo segnalato e se serve un motivo."""

from __future__ import annotations

import datetime
import logging
from dataclasses import dataclass, field

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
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

from .models import (
    AreaIncarico,
    ComponenteOrgano,
    IncaricoZona,
    NominaZona,
    OrigineComponente,
    Partecipazione,
    Posto,
)
from .permessi import puo_gestire_organigramma
from .ruoli import accessi_dell_incarico, allinea_ruoli

logger = logging.getLogger(__name__)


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


def fine_predefinita(incarico: IncaricoZona) -> datetime.date:
    return AnnoAssociativo(anno=incarico.anno_scout).data_fine


def inizio_predefinito(incarico: IncaricoZona, posto: str) -> datetime.date:
    """Oggi, o il primo giorno dell'anno se deve ancora iniziare, o il giorno
    dopo l'ultima nomina del posto, se è per una persona sola."""
    inizio = max(timezone.localdate(), AnnoAssociativo(anno=incarico.anno_scout).data_inizio)
    if posto == Posto.VARI:
        return inizio
    fini = incarico.nomine.aperte().filter(posto=posto).values_list("data_fine", flat=True)
    return max([inizio, *(fine + datetime.timedelta(days=1) for fine in fini)])


def _controlla_date(
    incarico: IncaricoZona, data_inizio: datetime.date, data_fine: datetime.date
) -> list[str]:
    oggi = timezone.localdate()
    anno = AnnoAssociativo(anno=incarico.anno_scout)
    blocchi = []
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


def _in_comitato(
    capo: Capo, anno: int, data_inizio: datetime.date, data_fine: datetime.date
) -> bool:
    return (
        NominaZona.objects.aperte()
        .filter(
            capo=capo,
            incarico__anno_scout=anno,
            data_inizio__lte=data_fine,
            data_fine__gte=data_inizio,
        )
        .exclude(incarico__partecipa_comitato=Partecipazione.NO)
        .exists()
    )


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

    sovrapposte = incarico.nomine.aperte().filter(
        data_inizio__lte=data_fine, data_fine__gte=data_inizio
    )
    occupanti = sovrapposte.filter(posto=posto).exclude(posto=Posto.VARI)
    for occupante in occupanti.select_related("capo"):
        esito.blocchi.append(
            f"Il posto è occupato da {occupante.capo.nome} {occupante.capo.cognome} dal "
            f"{occupante.data_inizio:%d/%m/%Y} al {occupante.data_fine:%d/%m/%Y}: cambia le "
            "date, o chiudi prima quell'incarico."
        )
    if sovrapposte.filter(capo=capo).exists():
        esito.blocchi.append("La persona ha già questo incarico in quelle date.")

    _controlla_sesso(capo, posto, esito)
    if incarico.area == AreaIncarico.DELEGHE and not _in_comitato(
        capo, incarico.anno_scout, data_inizio, data_fine
    ):
        esito.avvisi.append(
            "In quelle date la persona non fa parte del Comitato di Zona. Può ricevere la delega "
            "lo stesso, ma la delega non la fa entrare nel Comitato."
        )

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
    # Il blocco sulla riga serializza due nomine contemporanee sullo stesso posto.
    incarico = IncaricoZona.objects.select_for_update().get(pk=incarico.pk)
    esito = verifica_nomina(incarico, capo, posto, data_inizio, data_fine)
    if esito.blocchi:
        raise ValidationError(esito.blocchi)
    motivo = motivo.strip()
    if esito.serve_motivo and not motivo:
        raise ValidationError("Sotto il livello Fo.Ca. minimo serve un motivo.")

    # Una nomina scaduta libera il posto: si chiude alla sua fine prevista.
    for scaduta in incarico.nomine.filter(
        cessata_il__isnull=True, data_fine__lt=timezone.localdate()
    ):
        scaduta.cessata_il = scaduta.data_fine
        scaduta.save(update_fields=["cessata_il"])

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


@vieta_in_impersonificazione("nomina_zona")
@transaction.atomic
def cessa(request, nomina_zona: NominaZona, ultimo_giorno: datetime.date | None = None) -> None:
    """Chiude subito l'incarico, con il suo ruolo e le deleghe che ne discendono
    (D-26), o annulla una nomina non ancora iniziata. Con un `ultimo_giorno`
    futuro anticipa solo la scadenza: il posto si può già affidare dal giorno
    dopo."""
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
    for n in _catena(nomina_zona):
        if n.cessata_il is not None:
            continue
        # Chiusura immediata, o riporto in un anno a cui l'incarico non arriva più.
        if ultimo_giorno == oggi or (
            AnnoAssociativo(anno=n.incarico.anno_scout).data_inizio > ultimo_giorno
        ):
            n.cessata_il = min(oggi, n.data_fine)
        else:
            n.data_fine = min(ultimo_giorno, n.data_fine)
        n.save(update_fields=["cessata_il", "data_fine"])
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
