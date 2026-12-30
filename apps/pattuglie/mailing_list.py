"""Mailing list di pattuglie, Consiglio, Comitato e capigruppo (D-74): unico punto
che decide chi ne fa parte e che scrive sui gruppi Google.

Decide la piattaforma: Google non la modifica mai. Chi ne fa parte viene da
`composizione.componenti_al()`, qualunque sia il ruolo in uso di chi guarda (D-73).
Un aggiornamento confronta gli iscritti attesi con quelli su Google e scrive solo
le differenze, le uscite per ultime; se svuoterebbe la lista si ferma e chiede una
conferma.

Mai indirizzi, token o risposte di Google nei log, negli esiti e nei problemi: di
un errore si registrano il numero della lista e il tipo, senza la traccia."""

from __future__ import annotations

import datetime
import json
import logging
import re
import threading
import time
import uuid
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import partial

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.validators import validate_email
from django.db import close_old_connections, transaction
from django.db.models import Q, QuerySet, prefetch_related_objects
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.utils.text import slugify

from apps.accounts.audit import vieta_in_impersonificazione
from apps.accounts.models import Ruolo, Utente
from apps.accounts.permessi import utenti_con_ruoli
from apps.anagrafica.models import Capo
from apps.core.invio_email import invia_email_template
from apps.core.models import CodiceTemplateEmail, ImpostazioniPiattaforma, elenco_indirizzi

from . import google_gruppi, modulo
from .avvisi_email import indirizzo as indirizzo_del_capo
from .composizione import componenti_al, e_componente
from .google_gruppi import (
    ATTESE_BREVI,
    CONSEGNA_NESSUNA,
    CONSEGNA_TUTTO,
    ErroreGoogle,
    GiaMembro,
    Gruppo,
    GruppoSparito,
    IndirizzoOccupato,
    IndirizzoRifiutato,
    Membro,
)
from .models import (
    AssistenteInLista,
    EsclusoDaLista,
    EsitoLista,
    IscrittoLista,
    MailingList,
    NominaZona,
    Organo,
    RuoloInZona,
    RuoloLista,
    TipoLista,
    TipoOrgano,
    TurnoAggiornamento,
)
from .permessi import capo_collegato, puo_gestire_organigramma, puo_nominare_segretari

logger = logging.getLogger(__name__)

# I booleani di Google Groups Settings sono stringhe.
IMPOSTAZIONI_GRUPPO = {
    "whoCanJoin": "INVITED_CAN_JOIN",
    "allowExternalMembers": "true",
    "whoCanLeaveGroup": "NONE_CAN_LEAVE",
    "whoCanModerateMembers": "OWNERS_ONLY",
    "whoCanModerateContent": "OWNERS_AND_MANAGERS",
    "whoCanDiscoverGroup": "ALL_MEMBERS_CAN_DISCOVER",
    "whoCanViewGroup": "ALL_MEMBERS_CAN_VIEW",
    "whoCanViewMembership": "ALL_MANAGERS_CAN_VIEW",
    "whoCanPostMessage": "ANYONE_CAN_POST",
    "messageModerationLevel": "MODERATE_NON_MEMBERS",
    "replyTo": "REPLY_TO_LIST",
}
CASELLA_DELLA_ZONA = "Casella della Zona"
ORA_CONTROLLO = 3
DURATA_TURNO = datetime.timedelta(minutes=30)
ESITI_MOSTRATI = 20
# Chi è appena entrato può non comparire subito nell'elenco di Google.
ATTESE_RILETTURA = (0, 2, 5)

_PESO = {RuoloLista.MEMBER: 0, RuoloLista.MANAGER: 1, RuoloLista.OWNER: 2}
_NOME_VALIDO = re.compile(r"[a-z0-9]+(?:[.-][a-z0-9]+)*")
_NOME_MASSIMO = 60
# Riservati da Google o usati per la gestione della posta di un dominio.
_NOMI_RISERVATI = frozenset(
    {
        "abuse",
        "admin",
        "administrator",
        "hostmaster",
        "mailer-daemon",
        "majordomo",
        "no-reply",
        "noreply",
        "postmaster",
        "root",
        "ssl-admin",
        "webmaster",
    }
)
_NOMI_ISTITUZIONALI = {
    TipoOrgano.COMITATO: "comitato",
    TipoOrgano.ALLARGATO: "comitato.allargato",
    TipoOrgano.CONSIGLIO: "consiglio",
}


def _verifica_gestore(utente: Utente) -> None:
    if not puo_gestire_organigramma(utente):
        raise PermissionDenied("Le mailing list le gestiscono Segreteria, RdZ e amministratori.")


# --- Impostazioni ----------------------------------------------------------


def _impostazioni() -> ImpostazioniPiattaforma:
    """Senza `corrente()`, che scriverebbe la riga."""
    return ImpostazioniPiattaforma.objects.filter(pk=1).first() or ImpostazioniPiattaforma()


def mancanze() -> list[str]:
    """Che cosa impedisce di accendere una lista. Vuoto se è tutto pronto."""
    problemi = []
    if not google_gruppi.configurato():
        problemi.append(
            "La piattaforma non è collegata a Google: sul server manca la chiave "
            "dell'account di servizio."
        )
    if not _impostazioni().mailing_list_proprietario:
        problemi.append("In Impostazioni manca il proprietario delle mailing list.")
    return problemi


def _verifica_caselle(nuove: ImpostazioniPiattaforma) -> None:
    viste: set[str] = set()
    for campo in ("mailing_list_caselle", "mailing_list_caselle_solo_invio"):
        for casella in elenco_indirizzi(getattr(nuove, campo)):
            problema = ""
            try:
                validate_email(casella)
            except ValidationError:
                problema = "non è un indirizzo email valido"
            if casella in viste:
                problema = "è già fra le caselle che ricevono: scegli un solo elenco"
            elif casella == nuove.mailing_list_proprietario:
                problema = "è il proprietario delle liste, che può già scrivere"
            elif MailingList.objects.filter(indirizzo=casella).exists():
                problema = "è l'indirizzo di una mailing list: serve una casella"
            if problema:
                raise ValidationError({campo: f"«{casella}» {problema}."})
            viste.add(casella)


def verifica_impostazioni(nuove: ImpostazioniPiattaforma) -> None:
    """Dominio, proprietario e caselle della Zona, prima di salvarli."""
    _verifica_caselle(nuove)
    attuali = _impostazioni()
    accese = MailingList.objects.filter(accesa=True).exists()
    proprietario = nuove.mailing_list_proprietario
    if accese and nuove.mailing_list_dominio != attuali.mailing_list_dominio:
        raise ValidationError(
            {"mailing_list_dominio": "Il dominio non si cambia finché c'è una lista accesa."}
        )
    if not proprietario:
        if accese:
            raise ValidationError(
                {"mailing_list_proprietario": "Con una lista accesa serve un proprietario."}
            )
        return
    if not proprietario.endswith(f"@{nuove.mailing_list_dominio}"):
        raise ValidationError(
            {
                "mailing_list_proprietario": "Deve essere una casella del dominio "
                f"{nuove.mailing_list_dominio}."
            }
        )
    if MailingList.objects.filter(indirizzo=proprietario).exists():
        raise ValidationError(
            {"mailing_list_proprietario": "È l'indirizzo di una mailing list: serve una casella."}
        )


@vieta_in_impersonificazione("mailing_list")
def verifica_cambio_impostazioni(request) -> None:
    """Il proprietario può tutto sulle liste e le caselle leggono anche il Comitato:
    non si cambiano impersonando qualcuno."""


# --- Le liste e i loro indirizzi -------------------------------------------


def assicura_liste() -> None:
    """Crea, spente, le righe che mancano: capigruppo e un organo per ciascuna."""
    MailingList.objects.get_or_create(tipo=TipoLista.CAPIGRUPPO)
    for organo in Organo.objects.filter(attivo=True, mailing_list__isnull=True):
        MailingList.objects.get_or_create(organo=organo, defaults={"tipo": TipoLista.ORGANO})


def liste() -> list[MailingList]:
    """Comitato, Consiglio e capigruppo, poi le pattuglie. Di una pattuglia non
    più in attività si vede solo la lista già creata su Google."""
    tutte = MailingList.objects.select_related("organo").exclude(organo__attivo=False, gruppo_id="")
    return sorted(tutte, key=lambda lista: (lista.e_pattuglia, lista.pk))


def indirizzo_proposto(lista: MailingList) -> str:
    """La parte prima della chiocciola."""
    organo = lista.organo
    if organo is None:
        return "capigruppo"
    if organo.tipo == TipoOrgano.BRANCA:
        return f"pattuglia.{organo.branca.lower()}"
    if organo.tipo == TipoOrgano.INCARICO:
        nome = re.sub(r"^pattuglia\b", "", organo.nome.strip(), flags=re.IGNORECASE)
        nome = slugify(nome).replace("_", "-") or str(organo.pk)
        return re.sub(r"-{2,}", "-", f"pattuglia.{nome}"[:_NOME_MASSIMO]).strip(".-")
    return _NOMI_ISTITUZIONALI[TipoOrgano(organo.tipo)]


def indirizzo_di(lista: MailingList) -> str:
    """Quello del gruppo, o quello che avrebbe: finché il gruppo non esiste segue
    il dominio delle Impostazioni."""
    if lista.gruppo_id or lista.accesa:
        return lista.indirizzo
    nome = lista.indirizzo.split("@")[0] or indirizzo_proposto(lista)
    return f"{nome}@{_impostazioni().mailing_list_dominio}"


def _controlla_indirizzo(lista: MailingList, indirizzo: str) -> None:
    nome = indirizzo.split("@")[0]
    if len(nome) > _NOME_MASSIMO or not _NOME_VALIDO.fullmatch(nome):
        raise ValidationError(
            "Nell'indirizzo si usano solo lettere minuscole senza accenti, cifre, punti e "
            f"trattini, fino a {_NOME_MASSIMO} caratteri."
        )
    if nome in _NOMI_RISERVATI:
        raise ValidationError("Questo indirizzo è riservato: scegline un altro.")
    if indirizzo == _impostazioni().mailing_list_proprietario:
        raise ValidationError("È l'indirizzo del proprietario delle liste: scegline un altro.")
    if indirizzo in _caselle(_impostazioni()):
        raise ValidationError("È una delle caselle della Zona: scegline un altro.")
    altre = MailingList.objects.exclude(pk=lista.pk).select_related("organo")
    if any(indirizzo == indirizzo_di(altra) for altra in altre):
        raise ValidationError("L'indirizzo è già di un'altra mailing list: scegline un altro.")


def imposta_indirizzo(request, lista: MailingList, nome: str) -> None:
    _verifica_gestore(request.user)
    if lista.accesa or lista.gruppo_id:
        raise ValidationError("L'indirizzo si sceglie solo prima di accendere la lista.")
    indirizzo = f"{nome.strip().lower()}@{_impostazioni().mailing_list_dominio}"
    _controlla_indirizzo(lista, indirizzo)
    lista.indirizzo = indirizzo
    lista.problema = ""
    lista.save(update_fields=["indirizzo", "problema"])


# --- Chi ne fa parte -------------------------------------------------------


def _caselle(impostazioni: ImpostazioniPiattaforma) -> dict[str, bool]:
    """Le caselle della Zona, iscritte a tutte le liste, e se scrivono soltanto."""
    solo_invio = elenco_indirizzi(impostazioni.mailing_list_caselle_solo_invio)
    ricevono = elenco_indirizzi(impostazioni.mailing_list_caselle)
    return dict.fromkeys(solo_invio, True) | dict.fromkeys(ricevono, False)


@dataclass
class Atteso:
    indirizzo: str
    ruolo: RuoloLista
    capi: list[Capo] = field(default_factory=list)
    # Può scrivere ma non riceve: solo per le caselle della Zona.
    solo_invio: bool = False

    @property
    def consegna(self) -> str:
        return _consegna(self.ruolo, solo_invio=self.solo_invio)

    @property
    def persone(self) -> str:
        if self.ruolo == RuoloLista.OWNER:
            return "Segreteria"
        if not self.capi:
            return CASELLA_DELLA_ZONA
        return ", ".join(f"{c.nome} {c.cognome}" for c in self.capi)


@dataclass
class Attesi:
    membri: list[Atteso]
    proprietario: Atteso | None
    senza_email: list[Capo]

    @property
    def tutti(self) -> list[Atteso]:
        return [self.proprietario, *self.membri] if self.proprietario else self.membri

    @property
    def gestori(self) -> list[Atteso]:
        return [a for a in self.membri if a.ruolo == RuoloLista.MANAGER]


def _consegna(ruolo: str, *, solo_invio: bool) -> str:
    return CONSEGNA_NESSUNA if solo_invio or ruolo == RuoloLista.OWNER else CONSEGNA_TUTTO


def _piu_alto(*ruoli: str) -> RuoloLista:
    return max((RuoloLista(r) for r in ruoli), key=_PESO.__getitem__)


def _consiglio() -> Organo:
    return Organo.objects.get(tipo=TipoOrgano.CONSIGLIO)


def _persone(lista: MailingList) -> dict[str, tuple[Capo, RuoloLista]]:
    """Capo → ruolo nella lista. Approvano i messaggi degli esterni gli incaricati
    per una pattuglia e gli RdZ per le altre liste, di cui quindi sono membri."""
    oggi = timezone.localdate()
    componenti = componenti_al(lista.organo or _consiglio(), oggi)
    if lista.tipo == TipoLista.CAPIGRUPPO:
        componenti = [c for c in componenti if c.capogruppo_di]
    elif lista.organo is not None and lista.organo.tipo == TipoOrgano.CONSIGLIO:
        aggiunti = _assistenti_aggiunti()
        componenti = [c for c in componenti if not c.solo_ae_gruppo or c.capo.pk in aggiunti]
    persone = {
        c.capo.pk: (c.capo, RuoloLista.MANAGER if c.incaricato else RuoloLista.MEMBER)
        for c in componenti
    }
    if not lista.e_pattuglia:
        rdz = NominaZona.objects.alla(oggi).filter(incarico__ruolo_tipo=RuoloInZona.RDZ)
        persone |= {n.capo_id: (n.capo, RuoloLista.MANAGER) for n in rdz.select_related("capo")}
    esclusi = set(lista.esclusi.filter(riammesso_il__isnull=True).values_list("capo_id", flat=True))
    return {codice: persona for codice, persona in persone.items() if codice not in esclusi}


def membri_attesi(lista: MailingList) -> Attesi:
    """Un membro per indirizzo, con il ruolo più alto fra le persone che lo usano.
    Se è quello del proprietario, vince il proprietario. Una casella della Zona usata
    anche da una persona della lista vale come quella persona, quindi riceve."""
    persone = _persone(lista)
    prefetch_related_objects([capo for capo, _ in persone.values()], "utente")
    impostazioni = _impostazioni()
    casella = impostazioni.mailing_list_proprietario
    membri: dict[str, Atteso] = {}
    senza_email = []
    for capo, ruolo in persone.values():
        indirizzo = indirizzo_del_capo(capo).strip().lower()
        if not indirizzo:
            senza_email.append(capo)
        elif indirizzo != casella:
            atteso = membri.setdefault(indirizzo, Atteso(indirizzo, ruolo))
            atteso.ruolo = _piu_alto(atteso.ruolo, ruolo)
            atteso.capi.append(capo)
    for indirizzo, solo_invio in _caselle(impostazioni).items():
        if indirizzo != casella:
            nuovo = Atteso(indirizzo, RuoloLista.MEMBER, solo_invio=solo_invio)
            membri.setdefault(indirizzo, nuovo)
    return Attesi(
        membri=list(membri.values()),
        proprietario=Atteso(casella, RuoloLista.OWNER) if casella else None,
        senza_email=senza_email,
    )


# --- Assistenti di gruppo nella lista del Consiglio -------------------------


def _assistenti_aggiunti() -> set[str]:
    return set(
        AssistenteInLista.objects.filter(tolto_il__isnull=True).values_list("capo_id", flat=True)
    )


def assistenti_di_gruppo() -> list[tuple[Capo, bool]]:
    """Chi è in Consiglio solo come Assistente di gruppo, e se è nella lista."""
    aggiunti = _assistenti_aggiunti()
    return [
        (c.capo, c.capo.pk in aggiunti)
        for c in componenti_al(_consiglio(), timezone.localdate())
        if c.solo_ae_gruppo
    ]


@vieta_in_impersonificazione("mailing_list")
@transaction.atomic
def aggiungi_assistente(request, codice_socio: str) -> Capo:
    _verifica_gestore(request.user)
    for capo, aggiunto in assistenti_di_gruppo():
        if capo.pk == codice_socio:
            if EsclusoDaLista.objects.filter(
                lista__organo=_consiglio(), capo=capo, riammesso_il__isnull=True
            ).exists():
                raise ValidationError("Ha chiesto di uscire dalla lista: prima va riammesso.")
            if not aggiunto:
                AssistenteInLista.objects.create(capo=capo, aggiunto_da=request.user)
                segnala()
            return capo
    raise ValidationError("Si sceglie fra gli Assistenti di gruppo in carica in Consiglio.")


@vieta_in_impersonificazione("mailing_list")
@transaction.atomic
def togli_assistente(request, codice_socio: str) -> Capo:
    _verifica_gestore(request.user)
    riga = AssistenteInLista.objects.filter(capo_id=codice_socio, tolto_il__isnull=True).first()
    if riga is None:
        raise ValidationError("L'Assistente non è nella lista.")
    riga.tolto_da = request.user
    riga.tolto_il = timezone.now()
    riga.save(update_fields=["tolto_da", "tolto_il"])
    segnala()
    return riga.capo


# --- Chi ha chiesto di uscire -----------------------------------------------


def esclusi(lista: MailingList) -> list[EsclusoDaLista]:
    return list(lista.esclusi.filter(riammesso_il__isnull=True).select_related("capo"))


@vieta_in_impersonificazione("mailing_list")
@transaction.atomic
def escludi(request, lista: MailingList, codice_socio: str) -> Capo:
    """Resta fuori finché non viene riammesso, anche se il suo servizio continua. Se
    un'altra persona della lista usa lo stesso indirizzo, l'indirizzo resta."""
    _verifica_gestore(request.user)
    lista = MailingList.objects.select_for_update(of=("self",)).get(pk=lista.pk)
    persona = _persone(lista).get(codice_socio)
    if persona is None:
        raise ValidationError("La persona non fa parte della lista.")
    EsclusoDaLista.objects.create(lista=lista, capo=persona[0], escluso_da=request.user)
    segnala()
    return persona[0]


@vieta_in_impersonificazione("mailing_list")
@transaction.atomic
def riammetti(request, lista: MailingList, codice_socio: str) -> Capo:
    _verifica_gestore(request.user)
    riga = lista.esclusi.filter(capo_id=codice_socio, riammesso_il__isnull=True).first()
    if riga is None:
        raise ValidationError("La persona non è fra gli esclusi.")
    riga.riammesso_da = request.user
    riga.riammesso_il = timezone.now()
    riga.save(update_fields=["riammesso_da", "riammesso_il"])
    segnala()
    return riga.capo


# --- Confronto con Google --------------------------------------------------


def _troppi(quanti: int, totale: int) -> bool:
    """Tutti, oppure almeno due e più della metà."""
    return quanti > 0 and (quanti == totale or (quanti >= 2 and quanti * 2 > totale))


class Confronto:
    """Iscritti attesi, ciò che la piattaforma ha messo (lo specchio) e ciò che c'è
    su Google. Un membro si riconosce dall'indirizzo o dall'id: di un Gmail Google
    può restituire un'altra grafia."""

    def __init__(
        self, attesi: Attesi, specchio: Iterable[IscrittoLista], membri: Iterable[Membro]
    ) -> None:
        self.specchio = {riga.indirizzo: riga for riga in specchio}
        self.membri = list(membri)
        per_id = {m.id: m for m in self.membri}
        per_indirizzo = {m.indirizzo: m for m in self.membri}

        self.trovati: dict[str, Membro] = {}
        for atteso in attesi.tutti:
            riga = self.specchio.get(atteso.indirizzo)
            membro = per_indirizzo.get(atteso.indirizzo)
            if membro is None and riga is not None:
                membro = per_id.get(riga.google_id)
            if membro is not None:
                self.trovati[atteso.indirizzo] = membro
        restano = {m.id for m in self.trovati.values()}
        self.entrano = [a for a in attesi.tutti if a.indirizzo not in self.trovati]
        self.escono = [m for m in self.membri if m.id not in restano]

        # Per le protezioni contano solo le persone messe dalla piattaforma: chi è
        # stato aggiunto a mano esce senza che la lista si svuoti.
        self.messi = {
            riga.google_id: riga
            for riga in self.specchio.values()
            if riga.google_id and riga.capo_id is not None
        }
        self.spariti = {
            google_id
            for google_id, riga in self.messi.items()
            if google_id not in per_id and riga.indirizzo not in per_indirizzo
        }
        self.presenti = self.messi.keys() & per_id.keys()
        self.usciti = {m.id for m in self.escono} & self.messi.keys()

    def motivo_per_fermarsi(self, conferma: dict | None) -> str:
        """Vuoto se si può procedere. La conferma vale solo per chi si è visto."""
        conferma = conferma or {}
        if _troppi(len(self.usciti), len(self.presenti)) and not (
            self.usciti <= set(conferma.get("uscite", []))
        ):
            if len(self.presenti) == 1:
                return "L'aggiornamento toglierebbe l'unico iscritto."
            return (
                f"L'aggiornamento toglierebbe {len(self.usciti)} iscritti "
                f"su {len(self.presenti)}."
            )
        if _troppi(len(self.spariti), len(self.messi)) and not (
            self.spariti <= set(conferma.get("rientri", []))
        ):
            return (
                f"Su Google mancano {len(self.spariti)} iscritti su {len(self.messi)}: può "
                "essere un guasto, quindi non vengono rimessi da soli."
            )
        return ""


# --- Anteprima, accensione e spegnimento ------------------------------------

LIBERO, INCERTO, OCCUPATO, ESISTE, SPARITO = "LIBERO", "INCERTO", "OCCUPATO", "ESISTE", "SPARITO"


@dataclass
class Anteprima:
    """Che cosa succederebbe confermando. Letta da Google, senza scrivere nulla."""

    indirizzo: str
    stato: str
    attesi: Attesi
    confronto: Confronto
    gruppo: Gruppo | None
    firma: str = ""

    @property
    def confermabile(self) -> bool:
        return self.stato != OCCUPATO

    @property
    def entrano(self) -> list[Atteso]:
        return [a for a in self.confronto.entrano if a.ruolo != RuoloLista.OWNER]

    @property
    def escono(self) -> list[tuple[str, str]]:
        """Chi è, se lo aveva messo la piattaforma, e il suo indirizzo."""
        righe = {r.google_id: r for r in self.confronto.specchio.values() if r.google_id}
        elenco = []
        for membro in self.confronto.escono:
            riga = righe.get(membro.id)
            if riga is None:
                chi = "Aggiunto a mano su Google"
            elif riga.capo is None:
                e_proprietario = riga.ruolo == RuoloLista.OWNER
                chi = "Proprietario precedente" if e_proprietario else CASELLA_DELLA_ZONA
            else:
                chi = f"{riga.capo.nome} {riga.capo.cognome}"
            elenco.append((chi, membro.indirizzo))
        return elenco

    @property
    def conferma(self) -> dict[str, list[str]]:
        return {
            "uscite": sorted(self.confronto.usciti),
            "rientri": sorted(self.confronto.spariti),
        }


def _e_nostro(lista: MailingList, gruppo: Gruppo) -> bool:
    return bool(lista.segno) and lista.segno in gruppo.descrizione


def anteprima(lista: MailingList) -> Anteprima:
    problemi = mancanze()
    if lista.pattuglia_ferma:
        problemi.append("La pattuglia non è più in attività.")
    if problemi:
        raise ValidationError(problemi)
    indirizzo = indirizzo_di(lista)
    _controlla_indirizzo(lista, indirizzo)
    google = google_gruppi.ClientGruppi(_impostazioni().mailing_list_dominio, ATTESE_BREVI)
    gruppo, stato = None, ""
    if lista.gruppo_id:
        gruppo = google.cerca(lista.gruppo_id)[0]
        stato = ESISTE if gruppo is not None else SPARITO
    if gruppo is None:
        trovato, certo = google.cerca(indirizzo)
        if trovato is None:
            stato = stato or (LIBERO if certo else INCERTO)
        elif _e_nostro(lista, trovato):
            gruppo, stato = trovato, ESISTE
        else:
            stato = OCCUPATO
    attesi = membri_attesi(lista)
    confronto = Confronto(
        attesi,
        lista.iscritti.select_related("capo") if gruppo is not None else [],
        google.membri(gruppo.id) if gruppo is not None else [],
    )
    vista = Anteprima(indirizzo, stato, attesi, confronto, gruppo)
    contenuto = [
        indirizzo,
        stato,
        gruppo.id if gruppo is not None else "",
        sorted((a.indirizzo, a.ruolo, a.solo_invio) for a in attesi.tutti),
        sorted(m.id for m in confronto.escono),
        sorted(confronto.spariti),
    ]
    vista.firma = salted_hmac(
        "pattuglie.mailing_list", json.dumps(contenuto), algorithm="sha256"
    ).hexdigest()
    return vista


@vieta_in_impersonificazione("mailing_list")
def accendi(request, lista: MailingList, firma: str) -> None:
    """Accende la lista, la riaccende o conferma un aggiornamento fermo. La
    conferma vale per l'elenco che si è visto: se nel frattempo è cambiato, va
    ricontrollato. Il gruppo si crea dopo, fuori dalla richiesta."""
    _verifica_gestore(request.user)
    vista = anteprima(lista)
    if not constant_time_compare(vista.firma, firma):
        raise ValidationError(
            "Nel frattempo l'elenco è cambiato: ricontrollalo e conferma di nuovo."
        )
    if vista.stato == OCCUPATO:
        raise ValidationError(str(IndirizzoOccupato()))
    with transaction.atomic():
        lista = MailingList.objects.select_for_update().get(pk=lista.pk)
        if lista.accesa and not lista.da_riconfermare:
            raise ValidationError("La lista è già accesa.")
        if vista.gruppo is not None:
            lista.gruppo_id = vista.gruppo.id
        else:
            lista.gruppo_id = ""
            lista.impostazioni_applicate_il = None
            lista.iscritti.all().delete()
        if not lista.accesa:
            lista.accesa, lista.accesa_da, lista.accesa_il = True, request.user, timezone.now()
        lista.indirizzo = vista.indirizzo
        lista.conferma = vista.conferma
        lista.da_riconfermare = False
        lista.problema = ""
        lista.avvisata_il = lista.controllata_il = None
        lista.in_attesa_dal = timezone.now()
        lista.save()
        segnala()


@vieta_in_impersonificazione("mailing_list")
@transaction.atomic
def spegni(request, lista: MailingList) -> None:
    """Ferma gli aggiornamenti. Il gruppo resta su Google, con i suoi iscritti: la
    piattaforma non elimina mai un gruppo."""
    _verifica_gestore(request.user)
    lista = MailingList.objects.select_for_update().get(pk=lista.pk)
    if not lista.accesa:
        raise ValidationError("La lista è già spenta.")
    lista.accesa = lista.da_riconfermare = False
    lista.problema = ""
    lista.conferma = lista.in_attesa_dal = lista.avvisata_il = None
    lista.save()


@transaction.atomic
def aggiorna_adesso(request, lista: MailingList) -> None:
    """Controllo completo, impostazioni comprese."""
    _verifica_gestore(request.user)
    if mancanze():
        raise ValidationError(mancanze())
    if not lista.accesa or lista.pattuglia_ferma:
        raise ValidationError("La lista non si aggiorna: è spenta o la pattuglia è ferma.")
    MailingList.objects.filter(pk=lista.pk, accesa=True).update(
        in_attesa_dal=timezone.now(), controllata_il=None
    )
    segnala()


def controlla_collegamento(request) -> list[str]:
    """Che cosa manca per parlare con Google, in sola lettura."""
    _verifica_gestore(request.user)
    if not google_gruppi.configurato():
        return mancanze()[:1]
    dominio = _impostazioni().mailing_list_dominio
    try:
        return google_gruppi.ClientGruppi(dominio, ATTESE_BREVI).controlla()
    except Exception as errore:
        logger.error("Verifica dei gruppi Google non riuscita (%s)", type(errore).__name__)
        return ["La verifica non è riuscita per un errore imprevisto."]


# --- Aggiornamento ---------------------------------------------------------


class _Fermata(Exception):
    """Serve una conferma: il messaggio è per l'utente."""


class _Interrotto(Exception):
    """Lista o modulo spenti nel frattempo, o turno passato ad altri."""


class _Aggiornamento:
    """Una lista, dall'inizio alla fine. Ogni riga si scrive subito, senza una
    transazione unica: ciò che è già su Google non si può annullare."""

    def __init__(self, lista: MailingList, turno: str, *, completo: bool) -> None:
        self.lista = lista
        self.turno = turno
        self.completo = completo
        self.google = google_gruppi.ClientGruppi(_impostazioni().mailing_list_dominio)
        self.esito = EsitoLista(lista=lista)
        # Per id di Google: com'è adesso e il ruolo che deve avere. Due indirizzi
        # possono essere la stessa casella: vale il ruolo più alto.
        self.attuali: dict[str, Membro] = {}
        self.voluti: dict[str, RuoloLista] = {}
        # Chi riceve i messaggi, e di chi va riscritto se li riceve: nell'elenco dei
        # membri Google non lo dice.
        self.ricevono: set[str] = set()
        self.consegna_da_scrivere: set[str] = set()
        self.ruoli_rifiutati: set[str] = set()
        self.non_riconosciuti = 0
        self.da_rileggere: list[Atteso] = []
        self.appena_creato = False

    def esegui(self) -> str:
        """Restituisce un avviso da mostrare, vuoto se è tutto a posto."""
        attesi = membri_attesi(self.lista)
        if attesi.proprietario is None:
            raise ErroreGoogle("In Impostazioni manca il proprietario delle mailing list.")
        confronto = Confronto(attesi, self.lista.iscritti.all(), self._leggi_membri())
        motivo = confronto.motivo_per_fermarsi(self.lista.conferma)
        if motivo:
            raise _Fermata(motivo)
        self._impostazioni_del_gruppo()
        for atteso in attesi.tutti:
            membro = confronto.trovati.get(atteso.indirizzo)
            if membro is not None:
                self._riconosci(atteso, self._con_consegna(atteso, membro, confronto))
        self._proprietario(attesi.proprietario, confronto)
        for atteso in confronto.entrano:
            if atteso is not attesi.proprietario:
                self._entra(atteso)
        self._rileggi()
        self._ruoli(attesi, confronto)
        if self.non_riconosciuti:
            return (
                "Di qualche iscritto Google usa un indirizzo che la piattaforma non riconosce: "
                "per prudenza non è stato tolto nessuno."
            )
        self._uscite(attesi, confronto)
        return ""

    def _passo(self) -> None:
        """Prima di ogni scrittura su Google: tiene il turno e si ferma se qualcuno
        ha spento la lista o il modulo."""
        if (
            not _rinnova_turno(self.turno)
            or not modulo.attivo()
            or not MailingList.objects.filter(pk=self.lista.pk, accesa=True).exists()
        ):
            raise _Interrotto

    def _salva(self, **campi) -> None:
        MailingList.objects.filter(pk=self.lista.pk).update(**campi)
        for nome, valore in campi.items():
            setattr(self.lista, nome, valore)

    @property
    def _nuovo(self) -> bool:
        """Appena creato: Google può non vederlo ancora ovunque."""
        return self.lista.impostazioni_applicate_il is None

    # --- Gruppo ---

    def _leggi_membri(self) -> list[Membro]:
        if not self.lista.gruppo_id:
            self._crea_gruppo()
            return []
        gruppo = self.google.cerca(self.lista.gruppo_id, nuovo=self._nuovo)[0]
        if gruppo is None:
            if self._nuovo:
                raise ErroreGoogle(
                    "Google non mostra ancora il gruppo appena creato: la piattaforma "
                    "riproverà da sola."
                )
            raise GruppoSparito
        if gruppo.indirizzo != self.lista.indirizzo:
            raise ErroreGoogle(
                "Su Google l'indirizzo del gruppo è stato cambiato: va rimesso com'era."
            )
        return self.google.membri(gruppo.id)

    def _crea_gruppo(self) -> None:
        if not self.lista.segno:
            self._salva(segno=uuid.uuid4().hex)
        self._passo()
        try:
            gruppo = self.google.crea(
                self.lista.indirizzo,
                self.lista.nome[:70],
                f"Mailing list gestita da Segreteria Hirpinia ({self.lista.segno}). "
                "Gli iscritti si aggiornano da soli.",
            )
        except IndirizzoOccupato:
            # Un tentativo precedente può averlo creato senza che la risposta arrivasse.
            trovato = self.google.cerca(self.lista.indirizzo)[0]
            if trovato is None or not _e_nostro(self.lista, trovato):
                raise
            gruppo = trovato
        self._salva(gruppo_id=gruppo.id)

    def _impostazioni_del_gruppo(self) -> None:
        """Prima di qualsiasi membro: un gruppo appena creato è aperto a chiunque."""
        indirizzo = self.lista.indirizzo
        if self._nuovo:
            self._passo()
            self.google.imposta(indirizzo, IMPOSTAZIONI_GRUPPO, nuovo=True)
            self.appena_creato = True
            self._salva(impostazioni_applicate_il=timezone.now())
        elif self.completo:
            attuali = self.google.impostazioni(indirizzo)
            diverse = {
                campo: valore
                for campo, valore in IMPOSTAZIONI_GRUPPO.items()
                if str(attuali.get(campo, "")).lower() != valore.lower()
            }
            if diverse:
                self._passo()
                self.google.imposta(indirizzo, diverse)

    # --- Membri ---

    def _con_consegna(self, atteso: Atteso, membro: Membro, confronto: Confronto) -> Membro:
        """Segna chi ha cambiato modo di ricevere; di chi scrive soltanto lo ricontrolla
        una volta per notte."""
        riga = confronto.specchio.get(atteso.indirizzo)
        if atteso.solo_invio != (riga is not None and riga.solo_invio):
            self.consegna_da_scrivere.add(membro.id)
        elif atteso.solo_invio and self.completo:
            try:
                return self.google.membro(self.lista.gruppo_id, membro.id)
            except IndirizzoRifiutato:
                pass
        return membro

    def _riconosci(self, atteso: Atteso, membro: Membro) -> None:
        if atteso.consegna == CONSEGNA_TUTTO:
            self.ricevono.add(membro.id)
        self.attuali.setdefault(membro.id, membro)
        self.voluti[membro.id] = _piu_alto(
            atteso.ruolo, self.voluti.get(membro.id, RuoloLista.MEMBER)
        )

    def _scrivi_riga(self, atteso: Atteso, google_id: str, *, rifiutato: bool = False) -> None:
        IscrittoLista.objects.update_or_create(
            lista=self.lista,
            indirizzo=atteso.indirizzo,
            defaults={
                "capo": atteso.capi[0] if atteso.capi else None,
                "ruolo": atteso.ruolo,
                "google_id": google_id,
                "rifiutato": rifiutato,
                "solo_invio": atteso.solo_invio,
            },
        )

    def _entra(self, atteso: Atteso) -> Membro | None:
        """`None` se Google non accetta l'indirizzo o non dice di chi è."""
        self._passo()
        gruppo_id = self.lista.gruppo_id
        try:
            membro = self.google.aggiungi(
                gruppo_id,
                atteso.indirizzo,
                atteso.ruolo,
                atteso.consegna,
                nuovo=self.appena_creato,
            )
            self.esito.entrati += 1
        except IndirizzoRifiutato:
            self.esito.rifiutati += 1
            self._scrivi_riga(atteso, "", rifiutato=True)
            return None
        except GiaMembro:
            # C'è già con un'altra grafia: serve il suo id, o fra le uscite si
            # toglierebbe proprio questa persona.
            try:
                membro = self.google.membro(gruppo_id, atteso.indirizzo)
            except IndirizzoRifiutato:
                self.non_riconosciuti += 1
                return None
        if not membro.id:
            self.da_rileggere.append(atteso)
            return None
        self._riconosci(atteso, membro)
        self._scrivi_riga(atteso, membro.id)
        return membro

    def _rileggi(self) -> None:
        """Gli id di chi è appena entrato: senza, fra le uscite si toglierebbe
        proprio lui. Chi non si trova resta da riconoscere al prossimo giro."""
        for attesa in ATTESE_RILETTURA:
            if not self.da_rileggere:
                return
            time.sleep(attesa)
            membri = {m.indirizzo: m for m in self.google.membri(self.lista.gruppo_id)}
            restano = []
            for atteso in self.da_rileggere:
                membro = membri.get(atteso.indirizzo)
                if membro is None:
                    restano.append(atteso)
                    continue
                self._riconosci(atteso, membro)
                self._scrivi_riga(atteso, membro.id)
            self.da_rileggere = restano
        for atteso in self.da_rileggere:
            # Google può averlo messo con un'altra grafia: la riconosce per indirizzo.
            try:
                membro = self.google.membro(self.lista.gruppo_id, atteso.indirizzo)
            except IndirizzoRifiutato:
                self.non_riconosciuti += 1
                continue
            if not membro.id:
                self.non_riconosciuti += 1
                continue
            self._riconosci(atteso, membro)
            self._scrivi_riga(atteso, membro.id)

    def _allinea_ruolo(self, google_id: str) -> None:
        membro, voluto = self.attuali[google_id], self.voluti[google_id]
        consegna = _consegna(voluto, solo_invio=google_id not in self.ricevono)
        riceve_copia = consegna == CONSEGNA_NESSUNA and membro.consegna not in ("", consegna)
        if membro.ruolo != voluto or riceve_copia or google_id in self.consegna_da_scrivere:
            self._passo()
            try:
                self.attuali[google_id] = self.google.modifica(
                    self.lista.gruppo_id, membro, voluto, consegna
                )
                self.consegna_da_scrivere.discard(google_id)
            except IndirizzoRifiutato:
                # Resta con il ruolo che ha: gli altri proseguono.
                self.esito.rifiutati += 1
                self.ruoli_rifiutati.add(google_id)

    def _proprietario(self, atteso: Atteso, confronto: Confronto) -> None:
        membro = confronto.trovati.get(atteso.indirizzo) or self._entra(atteso)
        if self.da_rileggere:
            raise ErroreGoogle(
                "Google non mostra ancora la casella del proprietario: la piattaforma riproverà "
                "da sola."
            )
        if membro is not None:
            self._allinea_ruolo(membro.id)
        if membro is None or membro.id in self.ruoli_rifiutati:
            raise ErroreGoogle(
                "Google non accetta la casella del proprietario: controllala in Impostazioni."
            )
        self._scrivi_riga(atteso, membro.id)

    def _ruoli(self, attesi: Attesi, confronto: Confronto) -> None:
        for google_id in self.voluti:
            self._allinea_ruolo(google_id)
        for atteso in attesi.membri:
            membro = confronto.trovati.get(atteso.indirizzo)
            if membro is not None:
                rifiutato = membro.id in self.ruoli_rifiutati
                self._scrivi_riga(atteso, membro.id, rifiutato=rifiutato)

    def _uscite(self, attesi: Attesi, confronto: Confronto) -> None:
        """Mai chi è stato appena aggiunto o riconosciuto, qualunque grafia abbia."""
        indirizzi = [a.indirizzo for a in attesi.tutti]
        superflue = self.lista.iscritti.exclude(indirizzo__in=indirizzi)
        for membro in confronto.membri:
            if membro.id not in self.voluti:
                self._passo()
                self.google.togli(self.lista.gruppo_id, membro.id)
                self.esito.usciti += 1
                superflue.filter(google_id=membro.id).delete()
        superflue.delete()


def _controllo_dovuto(lista: MailingList) -> bool:
    """Una volta per notte, dopo le 3; e quando lo si chiede."""
    adesso = timezone.localtime()
    return lista.controllata_il is None or (
        lista.controllata_il < adesso.date() and adesso.hour >= ORA_CONTROLLO
    )


def _registra(esito: EsitoLista) -> None:
    """Un blocco che si ripete identico a ogni ora resta una riga sola."""

    def contenuto(e: EsitoLista) -> tuple:
        return (e.riuscito, e.messaggio, e.entrati, e.usciti, e.rifiutati)

    # Per ordine di scrittura: l'orologio del server può tornare indietro.
    ultimo = esito.lista.esiti.order_by("-pk").first()
    if ultimo is not None and not esito.riuscito and contenuto(ultimo) == contenuto(esito):
        EsitoLista.objects.filter(pk=ultimo.pk).update(quando=esito.quando)
    else:
        esito.save()


def _aggiorna(lista: MailingList, turno: str) -> bool:
    """Aggiorna una lista e ne registra l'esito. Falso se resta da rifare."""
    completo = _controllo_dovuto(lista)
    in_attesa_dal = lista.in_attesa_dal
    lavoro = _Aggiornamento(lista, turno, completo=completo)
    campi: dict = {}
    fatto = False
    avvisa = False
    try:
        campi["problema"] = lavoro.esegui()
    except _Interrotto:
        if not (lavoro.esito.entrati or lavoro.esito.usciti or lavoro.esito.rifiutati):
            return False
        campi["problema"] = "Aggiornamento interrotto prima della fine."
    except _Fermata as errore:
        campi |= {"problema": str(errore), "da_riconfermare": True}
        fatto = avvisa = True
    except GruppoSparito as errore:
        campi["problema"] = str(errore)
        fatto = avvisa = True
    except IndirizzoOccupato as errore:
        # Il gruppo non è nato: si torna a scegliere l'indirizzo.
        lista.accesa = False
        lista.save(update_fields=["accesa"])
        campi |= {"problema": str(errore), "conferma": None}
        fatto = True
    except ErroreGoogle as errore:
        campi["problema"] = str(errore)
    except Exception as errore:
        # Senza traccia: il testo di un'eccezione può contenere un indirizzo.
        logger.error("Mailing list %s: errore imprevisto (%s)", lista.pk, type(errore).__name__)
        campi["problema"] = "Aggiornamento interrotto da un errore imprevisto."
    else:
        fatto = True
        lavoro.esito.riuscito = not campi["problema"]
        campi |= {
            "aggiornata_il": timezone.now(),
            "da_riconfermare": False,
            "conferma": None,
            "avvisata_il": None,
        }
    if not campi.get("aggiornata_il"):
        lavoro.esito.riuscito = False
        logger.warning("Mailing list %s: aggiornamento non completato", lista.pk)
    lavoro.esito.messaggio = campi["problema"]
    _registra(lavoro.esito)
    if fatto and completo:
        campi["controllata_il"] = timezone.localdate()
    # Se nel frattempo qualcuno l'ha spenta, non c'è più nulla da segnalare.
    MailingList.objects.filter(pk=lista.pk, accesa=lista.accesa).update(**campi)
    if fatto:
        # Una richiesta arrivata durante l'aggiornamento resta in attesa.
        MailingList.objects.filter(pk=lista.pk, in_attesa_dal=in_attesa_dal).update(
            in_attesa_dal=None
        )
    if avvisa:
        _avvisa(lista, campi["problema"])
    return fatto


def _avvisa(lista: MailingList, motivo: str) -> None:
    """Una sola email per ogni blocco, alla Segreteria o, se non c'è nessuno, alla
    casella proprietaria. Senza indirizzi."""
    if lista.avvisata_il is not None:
        return
    segreteria = utenti_con_ruoli({Ruolo.Tipo.SEGRETERIA}).exclude(email="")
    destinatari = set(segreteria.values_list("email", flat=True)) or {
        _impostazioni().mailing_list_proprietario
    }
    contesto = {
        "lista": lista.nome,
        "motivo": motivo,
        "link": f"{settings.SITE_URL}{reverse('pattuglie:mailing_list_lista', args=[lista.pk])}",
    }
    inviate = 0
    for destinatario in sorted(destinatari):
        try:
            invia_email_template(
                codice_template=CodiceTemplateEmail.PATTUGLIE_MAILING_LIST,
                destinatari=[destinatario],
                contesto=contesto,
                fail_silently=False,
            )
            inviate += 1
        except Exception as errore:
            logger.error(
                "Mailing list %s: avviso non inviato (%s)", lista.pk, type(errore).__name__
            )
    if inviate:
        MailingList.objects.filter(pk=lista.pk).update(avvisata_il=timezone.now())


# --- Quando si aggiorna ----------------------------------------------------


def _prendi_turno() -> str | None:
    """Un solo aggiornamento alla volta, anche fra processi e container."""
    TurnoAggiornamento.objects.get_or_create(pk=1)
    adesso, chi = timezone.now(), uuid.uuid4().hex
    libero = TurnoAggiornamento.objects.filter(pk=1).filter(
        Q(fino_al__isnull=True) | Q(fino_al__lte=adesso)
    )
    return chi if libero.update(preso_da=chi, fino_al=adesso + DURATA_TURNO) else None


def _rinnova_turno(chi: str) -> bool:
    return bool(
        TurnoAggiornamento.objects.filter(pk=1, preso_da=chi).update(
            fino_al=timezone.now() + DURATA_TURNO
        )
    )


def _lascia_turno(chi: str) -> None:
    TurnoAggiornamento.objects.filter(pk=1, preso_da=chi).update(preso_da="", fino_al=None)


def _diversa(lista: MailingList) -> bool:
    """Lo specchio non corrisponde agli iscritti attesi. Non chiama Google."""
    attesi = {(a.indirizzo, str(a.ruolo), a.solo_invio) for a in membri_attesi(lista).tutti}
    return attesi != set(lista.iscritti.values_list("indirizzo", "ruolo", "solo_invio"))


def _in_funzione() -> QuerySet[MailingList]:
    return (
        MailingList.objects.filter(accesa=True)
        .exclude(organo__attivo=False)
        .select_related("organo")
        .order_by("in_attesa_dal", "pk")
    )


def aggiorna(*, notturno: bool = False) -> int:
    """Le liste con qualcosa da fare, e quante ne ha completate. Senza differenze
    non chiama Google. Chi trova il turno occupato lascia il lavoro segnato: lo fa
    chi ha il turno prima di finire, o il comando periodico."""
    if not google_gruppi.configurato() or not modulo.attivo():
        return 0
    da_fare = [
        lista.pk
        for lista in _in_funzione()
        if lista.in_attesa_dal is not None
        or lista.impostazioni_applicate_il is None
        or (notturno and _controllo_dovuto(lista))
        or _diversa(lista)
    ]
    # Prima di chiedere il turno: chi lo lascia ricontrolla che cosa è in attesa.
    MailingList.objects.filter(pk__in=da_fare).update(in_attesa_dal=timezone.now())
    completate = 0
    non_riuscite: set[int] = set()

    def prossima() -> MailingList | None:
        in_attesa = _in_funzione().filter(in_attesa_dal__isnull=False)
        return in_attesa.exclude(pk__in=non_riuscite).first()

    while prossima() is not None:
        turno = _prendi_turno()
        if turno is None:
            break
        try:
            while (lista := prossima()) is not None and _rinnova_turno(turno):
                if _aggiorna(lista, turno):
                    completate += 1
                else:
                    non_riuscite.add(lista.pk)
        finally:
            _lascia_turno(turno)
    return completate


def aggiorna_periodico() -> int:
    """Dal comando orario: riprende ciò che è rimasto indietro, le nomine iniziate
    o finite oggi e, una volta per notte, il controllo completo."""
    return aggiorna(notturno=True)


class _Lotto:
    """Le richieste di una transazione: parte solo la prima, le altre non fanno
    nulla. Un `on_commit` per ciascuna, così un savepoint annullato non conta."""

    partito = False


_stato = threading.local()


@contextmanager
def avvio_sospeso() -> Iterator[None]:
    """Per il comando periodico, che aggiorna da sé alla fine: un thread morirebbe
    con il comando, a metà del lavoro."""
    _stato.sospeso = True
    try:
        yield
    finally:
        _stato.sospeso = False


def segnala() -> None:
    """Da chiamare quando può essere cambiato chi fa parte di una lista. Dopo la
    transazione, e una volta sola per transazione, parte un controllo."""
    if not google_gruppi.configurato() or getattr(_stato, "sospeso", False):
        return
    lotto = getattr(_stato, "lotto", None)
    if lotto is None or lotto.partito:
        lotto = _stato.lotto = _Lotto()
    transaction.on_commit(partial(_avvia, lotto))


def _avvia(lotto: _Lotto) -> None:
    if lotto.partito:
        return
    lotto.partito = True
    if settings.EMAIL_IN_THREAD:
        threading.Thread(target=_in_thread, daemon=True).start()
    else:
        _senza_errori()


def _in_thread() -> None:
    close_old_connections()
    try:
        _senza_errori()
    finally:
        close_old_connections()


def _senza_errori() -> None:
    """La modifica che ha fatto partire l'aggiornamento è già salvata: qui niente
    deve risalire a chi l'ha fatta. Ciò che manca lo riprende il comando orario."""
    try:
        aggiorna()
    except Exception as errore:
        logger.error("Aggiornamento delle mailing list interrotto (%s)", type(errore).__name__)


# Di questi modelli contano solo alcuni campi: per esempio non l'ultimo accesso.
_CAMPI_RILEVANTI = {"Capo": {"email", "utente"}, "Utente": {"email", "stato"}}


def su_modifica(sender, update_fields=None, **kwargs) -> None:
    """Segnale sui modelli da cui dipende chi riceve: righe di composizione,
    nomine, incarichi, email e account dei capi, impostazioni."""
    rilevanti = _CAMPI_RILEVANTI.get(sender.__name__)
    if update_fields is None or rilevanti is None or rilevanti & set(update_fields):
        segnala()


# --- Lettura per le pagine --------------------------------------------------


def quanti_iscritti(lista: MailingList) -> int:
    """Su Google, senza la casella proprietaria e gli indirizzi rifiutati."""
    return lista.iscritti.exclude(google_id="").exclude(ruolo=RuoloLista.OWNER).count()


@dataclass
class RigaIscritto:
    atteso: Atteso
    stato: str

    @property
    def rifiutato(self) -> bool:
        return self.stato == "Rifiutato da Google"


def righe_iscritti(lista: MailingList, attesi: Attesi) -> list[RigaIscritto]:
    """Gli iscritti attesi e se sono già su Google."""
    specchio = {r.indirizzo: r for r in lista.iscritti.all()}

    def stato(atteso: Atteso) -> str:
        riga = specchio.get(atteso.indirizzo)
        if not lista.accesa:
            return ""
        if riga is None:
            return "Da aggiungere"
        return "Rifiutato da Google" if riga.rifiutato else "Iscritto"

    return [RigaIscritto(a, stato(a)) for a in attesi.membri]


def vista_in_pattuglia(utente: Utente, organo: Organo) -> dict | None:
    """Nella pagina di una pattuglia: ai componenti l'indirizzo, a incaricati e
    gestori anche gli iscritti."""
    lista = MailingList.objects.filter(organo=organo, accesa=True).first()
    if lista is None or not organo.e_pattuglia:
        return None
    if puo_nominare_segretari(utente, organo):
        attesi = membri_attesi(lista)
        return {"lista": lista, "righe": righe_iscritti(lista, attesi), "attesi": attesi}
    capo = capo_collegato(utente)
    if capo is not None and e_componente(organo, capo, timezone.localdate()):
        return {"lista": lista}
    return None
