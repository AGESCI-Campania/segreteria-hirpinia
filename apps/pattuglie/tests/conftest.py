"""Fixture dell'organigramma di Zona. Solo persone inventate."""

import datetime
from types import SimpleNamespace

import pytest
import requests
from allauth.mfa.models import Authenticator
from django.utils import timezone

from apps.accounts.models import Ruolo, StatoUtente, TipoUtente, Utente
from apps.anagrafica.models import Capo, CensimentoCapo
from apps.core.models import ImpostazioniPiattaforma
from apps.organizzazione.models import AnnoAssociativo, Gruppo, anno_scout_corrente
from apps.pattuglie import nomine
from apps.pattuglie.models import AreaIncarico, IncaricoZona, RuoloInZona

ANNO = anno_scout_corrente()


def persona(email: str, ruolo: str | None = None, **kwargs) -> Utente:
    kwargs.setdefault("stato", StatoUtente.ATTIVO)
    utente = Utente.objects.create_user(
        username=email, email=email, password="prova-prova", tipo=TipoUtente.PERSONA, **kwargs
    )
    if ruolo:
        # Da inizio anno: i test con una data fissata non devono precederlo.
        Ruolo.objects.create(
            utente=utente, tipo=ruolo, data_inizio=AnnoAssociativo(anno=ANNO).data_inizio
        )
        Authenticator.objects.create(user=utente, type=Authenticator.Type.TOTP, data={})
    return utente


def richiesta(utente: Utente, *, impersonata: bool = False):
    """Quanto basta al service layer: utente e sessione."""
    return SimpleNamespace(user=utente, session={"hijack_history": ["1"]} if impersonata else {})


def crea_capo(codice, nome, sesso="M", livello=5, email="", anno=ANNO, gruppo="E0133") -> Capo:
    capo = Capo.objects.create(
        codice_socio=codice, nome=nome, cognome="Prova", sesso=sesso, email=email
    )
    g, _ = Gruppo.objects.get_or_create(codice=gruppo, defaults={"nome": "AVELLINO 1"})
    CensimentoCapo.objects.create(capo=capo, anno_scout=anno, gruppo=g, livello_foca=livello)
    return capo


def crea_incarico(nome="Branca E/G", **kwargs) -> IncaricoZona:
    dati = {
        "anno_scout": ANNO,
        "area": AreaIncarico.BRANCHE,
        "livello_foca_minimo": 3,
        "ruolo_tipo": RuoloInZona.IABZ,
        "ruolo_branca": "EG",
        **kwargs,
    }
    incarico = IncaricoZona(nome=nome, **dati)
    incarico.full_clean()
    incarico.save()
    return incarico


def crea_comitato(nome="Formazione Capi", **kwargs) -> IncaricoZona:
    dati = {
        "area": AreaIncarico.COMITATO,
        "livello_foca_minimo": 5,
        "ruolo_tipo": RuoloInZona.MCZ,
        "ruolo_branca": "",
        **kwargs,
    }
    return crea_incarico(nome, **dati)


@pytest.fixture
def segreteria() -> Utente:
    return persona("segreteria@campania.agesci.it", Ruolo.Tipo.SEGRETERIA)


@pytest.fixture
def nomina(segreteria):
    def _nomina(incarico, capo, posto="M", *, utente=None, impersonata=False, **kwargs):
        kwargs.setdefault("data_inizio", timezone.localdate())
        kwargs.setdefault("data_fine", AnnoAssociativo(anno=incarico.anno_scout).data_fine)
        return nomine.nomina(
            richiesta(utente or segreteria, impersonata=impersonata),
            incarico=incarico,
            capo=capo,
            posto=posto,
            **kwargs,
        )

    return _nomina


IERI = timezone.localdate() - datetime.timedelta(days=1)


@pytest.fixture(autouse=True)
def senza_google(monkeypatch):
    """Nessun test parla davvero con Google, nemmeno per sbaglio. Le altre
    richieste passano: le icone del tema si leggono con `requests`."""
    invia = requests.sessions.Session.send

    def controlla(sessione, richiesta_http, **kwargs):
        if "google" in richiesta_http.url:
            raise AssertionError("Un test ha provato a chiamare Google.")
        return invia(sessione, richiesta_http, **kwargs)

    monkeypatch.setattr(requests.sessions.Session, "send", controlla)


@pytest.fixture(autouse=True)
def modulo_acceso(db):
    ImpostazioniPiattaforma.objects.update_or_create(
        pk=1, defaults={"modulo_pattuglie_attivo": True}
    )
