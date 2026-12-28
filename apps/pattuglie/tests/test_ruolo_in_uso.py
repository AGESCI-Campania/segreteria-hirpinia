# ruff: noqa: F811  (le fixture importate da test_riunioni)
"""Pattuglie, Consiglio e Comitato seguono il ruolo in uso (D-73). Solo persone
inventate."""

import datetime

import pytest
from allauth.mfa.models import Authenticator
from django.core.exceptions import PermissionDenied
from django.urls import reverse

from apps.accounts.models import Ruolo
from apps.accounts.permessi import con_ruolo_in_uso, utenti_con_ruoli
from apps.accounts.ruolo_in_uso import scelte
from apps.organizzazione.models import Gruppo
from apps.pattuglie import calendario, modulo, presenze, statistiche, verbali
from apps.pattuglie.models import (
    ComponenteOrgano,
    Organo,
    Partecipazione,
    Presenza,
    SegretarioOrgano,
    TipoCalendario,
)
from apps.pattuglie.permessi import (
    e_comitato,
    organi_visibili,
    puo_gestire,
    puo_gestire_organigramma,
)

from .conftest import ANNO, crea_comitato, crea_incarico, persona, richiesta
from .test_riunioni import (  # noqa: F401  (fixture)
    DOMANI,
    IERI,
    capi,
    composizione_da_ieri,
    crea_riunione,
    eg,
)

pytestmark = pytest.mark.django_db

Tipo = Ruolo.Tipo
RISERVATI = ("COMITATO", "ALLARGATO")


@pytest.fixture(autouse=True)
def cartella_media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


def organo(tipo) -> Organo:
    return Organo.objects.get(tipo=tipo)


def da(utente, tipo):
    (chiave,) = (s.chiave for s in scelte(utente) if s.chiave.startswith(f"{tipo}:"))
    return con_ruolo_in_uso(utente, chiave)


def passa_a(client, utente, tipo) -> None:
    dati = {"ruolo": da(utente, tipo).ruolo_in_uso}
    assert client.post(reverse("accounts:cambia_ruolo"), dati).status_code == 302


def segretario(capo, di: Organo) -> None:
    SegretarioOrgano.objects.create(organo=di, capo=capo, dal=IERI)


@pytest.fixture
def ada(capi, nomina):
    """Capogruppo e membro del Comitato, con un account solo."""
    capo = capi[0]
    incarico = crea_comitato(partecipa_comitato=Partecipazione.CON_VOTO)
    nomina(incarico, capo, "F", data_inizio=IERI)
    utente = capo.utente
    Ruolo.objects.create(utente=utente, tipo=Tipo.CG, gruppo=Gruppo.objects.get(codice="E0133"))
    Authenticator.objects.create(user=utente, type=Authenticator.Type.TOTP, data={})
    assert [s.chiave.split(":")[0] for s in scelte(utente)] == [Tipo.MCZ, Tipo.CG]
    return capo


def di_lettura(tipo, riunione) -> list[str]:
    return [
        reverse(f"pattuglie:{tipo.lower()}"),
        reverse("pattuglie:organo", args=[riunione.organo_id]),
        reverse("pattuglie:appuntamento", args=[riunione.pk]),
        reverse("pattuglie:verbale_scarica", args=[riunione.pk, "pdf"]),
        reverse("pattuglie:convocazione_scarica", args=[riunione.pk, "pdf"]),
        reverse("pattuglie:statistiche_organo", args=[riunione.organo_id]),
    ]


def di_gestione(riunione) -> list[str]:
    nomi = ("verbale", "appuntamento_modifica")
    return [reverse(f"pattuglie:{nome}", args=[riunione.pk]) for nome in nomi]


@pytest.fixture
def svolta(segreteria):
    def _svolta(tipo):
        riunione = crea_riunione(segreteria, organo(tipo))
        segni = {str(c.pk): "P" for c in presenze.convocati(riunione)}
        presenze.segna(segreteria, riunione, segni)
        riunione.refresh_from_db()
        punto = riunione.punti.first()
        verbale = verbali.salva_bozza(
            segreteria,
            riunione,
            {punto.pk: verbali.ContenutoPunto("Discussione", "Decisione", "")},
            ora_apertura=datetime.time(21),
            ora_chiusura=datetime.time(23),
        )
        verbali.pubblica(richiesta(segreteria), verbale)
        verbale.refresh_from_db()
        return riunione, verbale

    return _svolta


@pytest.mark.parametrize("tipo", RISERVATI)
@pytest.mark.parametrize("da_segretario", [False, True])
def test_comitato_solo_dal_ruolo_di_comitato(client, ada, svolta, tipo, da_segretario):
    utente = ada.utente
    if da_segretario:
        segretario(ada, organo(tipo))
    riunione, verbale = svolta(tipo)
    client.force_login(utente)
    lettura, gestione = di_lettura(tipo, riunione), di_gestione(riunione)
    for url in lettura:
        assert client.get(url, follow=True).status_code == 200, url
    for url in gestione:
        assert (client.get(url).status_code == 403) != da_segretario, url
    passa_a(client, utente, Tipo.CG)
    for url in (*lettura, *gestione):
        assert client.get(url).status_code == 404, url
    segna = reverse("pattuglie:presenze_segna", args=[riunione.pk])
    assert client.post(segna).status_code == 404
    da_cg = da(utente, Tipo.CG)
    assert not e_comitato(da_cg) and not puo_gestire(da_cg, organo(tipo))
    assert not organi_visibili(da_cg).filter(tipo__in=RISERVATI).exists()
    assert not verbali.puo_vedere_verbale(da_cg, verbale)
    assert not presenze.presenze_visibili(da_cg).filter(appuntamento=riunione).exists()
    assert tipo not in {m.organo.tipo for m in statistiche.mie_presenze(da_cg, ANNO)}
    da_mcz = da(utente, Tipo.MCZ)
    assert e_comitato(da_mcz) and verbali.puo_vedere_verbale(da_mcz, verbale)
    assert puo_gestire(da_mcz, organo(tipo)) == da_segretario
    assert presenze.presenze_visibili(da_mcz).filter(appuntamento=riunione).exists()


def test_una_riga_di_composizione_non_riapre_il_comitato(ada):
    for tipo in RISERVATI:
        ComponenteOrgano.objects.create(organo=organo(tipo), capo=ada, dal=IERI)
    assert not organi_visibili(da(ada.utente, Tipo.CG)).filter(tipo__in=RISERVATI).exists()


def test_il_segretario_di_pattuglia_lo_e_con_ogni_ruolo(ada, eg):
    segretario(ada, eg)
    for tipo in (Tipo.MCZ, Tipo.CG):
        assert puo_gestire(da(ada.utente, tipo), eg), tipo


def test_un_incarico_senza_ruolo_vale_sempre(ada, nomina):
    """Per esempio i formatori: nessun ruolo da scegliere per arrivarci."""
    incarico = crea_comitato("Formatori", ruolo_tipo="")
    nomina(incarico, ada, "F")
    for tipo in (Tipo.MCZ, Tipo.CG):
        assert e_comitato(da(ada.utente, tipo)), tipo


def test_una_nomina_il_cui_ruolo_non_c_e_vale(ada):
    """Senza il ruolo non lo si potrebbe mai scegliere: l'accesso resta."""
    utente = ada.utente
    Ruolo.objects.create(utente=utente, tipo=Tipo.IABZ, branca="LC")
    assert not e_comitato(da(utente, Tipo.CG))
    Ruolo.objects.filter(utente=utente, tipo=Tipo.MCZ).update(attivo=False)
    assert e_comitato(da(utente, Tipo.CG))


def test_l_incaricato_di_branca_solo_dal_suo_ruolo(ada, nomina, eg):
    nomina(crea_incarico(organo=eg), ada, "F")
    utente = ada.utente
    assert puo_gestire(da(utente, Tipo.IABZ), eg)
    assert not puo_gestire(da(utente, Tipo.CG), eg)
    # Resta componente della pattuglia per la sua unità.
    assert organi_visibili(da(utente, Tipo.CG)).filter(pk=eg.pk).exists()


def test_presenze_di_una_pattuglia_lasciata(ada, segreteria, eg):
    riunione = crea_riunione(segreteria, eg)
    presenze.segna(segreteria, riunione, {"1": "P", "2": "A"})
    ComponenteOrgano.objects.filter(capo=ada, organo=eg).update(al=IERI)
    Ruolo.objects.create(utente=ada.utente, tipo=Tipo.IABZ, branca="LC")
    da_iabz = da(ada.utente, Tipo.IABZ)
    assert not organi_visibili(da_iabz).filter(pk=eg.pk).exists()
    assert Presenza.objects.get(capo=ada) in presenze.presenze_visibili(da_iabz)
    assert eg in {m.organo for m in statistiche.mie_presenze(da_iabz, ANNO)}


def test_link_ical_gia_creato_resta_completo(client, ada, segreteria):
    crea_riunione(segreteria, organo("COMITATO"), DOMANI)
    utente = ada.utente
    token = calendario.crea_token(utente, TipoCalendario.COMITATO)
    client.force_login(utente)
    passa_a(client, utente, Tipo.CG)
    risposta = client.get(reverse("pattuglie:ical", args=[token]))
    assert risposta.status_code == 200 and risposta.text.count("BEGIN:VEVENT") == 1


def test_la_pagina_dei_link_offre_i_calendari_del_ruolo_in_uso(ada):
    utente = ada.utente
    assert set(calendario.calendari_visibili(da(utente, Tipo.MCZ))) == set(TipoCalendario)
    da_cg = da(utente, Tipo.CG)
    assert calendario.calendari_visibili(da_cg) == [TipoCalendario.ZONA]
    with pytest.raises(PermissionDenied):
        calendario.crea_token(da_cg, TipoCalendario.COMITATO)


def test_i_destinatari_non_dipendono_dal_ruolo_in_uso(client, ada):
    utente = ada.utente
    client.force_login(utente)
    passa_a(client, utente, Tipo.CG)
    assert utente in utenti_con_ruoli({Tipo.MCZ})
    assert ada in presenze.convocati(
        crea_riunione(persona("s@campania.agesci.it", Tipo.SEGRETERIA), organo("COMITATO"), DOMANI)
    )


class TestGestione:
    @pytest.fixture
    def due_ruoli(self):
        utente = persona("due@campania.agesci.it", Tipo.SEGRETERIA)
        gruppo = Gruppo.objects.get_or_create(codice="E0133", defaults={"nome": "AVELLINO 1"})[0]
        Ruolo.objects.create(utente=utente, tipo=Tipo.CG, gruppo=gruppo)
        return utente

    def test_organigramma_e_modulo_solo_dal_ruolo_che_gestisce(self, due_ruoli):
        da_cg = da(due_ruoli, Tipo.CG)
        assert puo_gestire_organigramma(da(due_ruoli, Tipo.SEGRETERIA))
        assert not puo_gestire_organigramma(da_cg)
        with pytest.raises(PermissionDenied):
            modulo.imposta(richiesta(da_cg), acceso=False)
        assert modulo.attivo()

    def test_una_nomina_solo_dal_ruolo_che_gestisce(self, due_ruoli, nomina, capi):
        incarico = crea_incarico()
        with pytest.raises(PermissionDenied):
            nomina(incarico, capi[0], "F", utente=da(due_ruoli, Tipo.CG))
        nomina(incarico, capi[0], "F", utente=da(due_ruoli, Tipo.SEGRETERIA))

    def test_da_segreteria_si_spegne(self, due_ruoli):
        modulo.imposta(richiesta(da(due_ruoli, Tipo.SEGRETERIA)), acceso=False)
        assert not modulo.attivo()
