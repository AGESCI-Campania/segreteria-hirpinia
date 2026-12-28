"""Deleghe: si affidano a chiunque, senza far entrare nel Comitato (D-72)."""

import pytest
from django.core.exceptions import ValidationError
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.pattuglie import nomine, organigramma
from apps.pattuglie.composizione import componenti_al
from apps.pattuglie.models import (
    AreaIncarico,
    IncaricoZona,
    Organo,
    Partecipazione,
    PattugliaIncarico,
    Posto,
    TipoOrgano,
)

from .conftest import ANNO, crea_capo, crea_incarico, persona, richiesta

pytestmark = pytest.mark.django_db


def crea_delega(nome="Formazione capi", **kwargs) -> IncaricoZona:
    dati = {"area": AreaIncarico.DELEGHE, "ruolo_tipo": "", "ruolo_branca": "", "diarchia": False}
    return crea_incarico(nome, **{**dati, **kwargs})


def membri() -> IncaricoZona:
    organigramma.assicura_incarichi_fissi(ANNO)
    return IncaricoZona.objects.get(anno_scout=ANNO, fisso="MEMBRI")


def in_comitato() -> set[str]:
    comitato = Organo.objects.get(tipo=TipoOrgano.COMITATO)
    return {c.capo.nome for c in componenti_al(comitato, timezone.localdate())}


def verifica(incarico, capo):
    fine = nomine.fine_predefinita(incarico)
    return nomine.verifica_nomina(incarico, capo, Posto.UNICO, timezone.localdate(), fine)


def test_a_un_membro_del_comitato(nomina, segreteria):
    ada = crea_capo("1", "Ada", "F")
    nomina(membri(), ada, "VARI")
    delega = crea_delega()
    assert verifica(delega, ada).avvisi == []
    fatta = nomina(delega, ada, "UNICO")
    assert in_comitato() == {"Ada"}
    nomine.cessa(richiesta(segreteria), fatta)
    assert in_comitato() == {"Ada"}


def test_a_un_altro_capo(nomina):
    """Un avviso, nessun blocco e nessun motivo da scrivere."""
    luca = crea_capo("1", "Luca", livello=3)
    utente = persona("luca@example.org", codice_socio="1")
    luca.utente = utente
    luca.save()
    delega = crea_delega()
    esito = verifica(delega, luca)
    assert not esito.blocchi and not esito.serve_motivo
    assert len(esito.avvisi) == 1 and "non fa parte del Comitato" in esito.avvisi[0]
    nomina(delega, luca, "UNICO")
    assert in_comitato() == set()
    assert not utente.ruoli.exists()


def test_sotto_soglia_serve_un_motivo(nomina):
    delega, luca = crea_delega(), crea_capo("1", "Luca", livello=2)
    with pytest.raises(ValidationError, match="motivo"):
        nomina(delega, luca, "UNICO")
    assert nomina(delega, luca, "UNICO", motivo="Esperienza").motivo_deroga == "Esperienza"


@pytest.mark.parametrize(
    ("campo", "dati"),
    [
        ("partecipa_comitato", {"partecipa_comitato": Partecipazione.CON_VOTO}),
        ("partecipa_comitato", {"partecipa_comitato": Partecipazione.SENZA_VOTO}),
        ("ruolo_tipo", {"ruolo_tipo": "MCZ"}),
    ],
)
def test_non_apre_ne_comitato_ne_ruoli(campo, dati):
    with pytest.raises(ValidationError) as exc:
        crea_delega(**dati)
    assert campo in exc.value.message_dict


@pytest.mark.parametrize(
    ("posti", "attesi"),
    [
        ({"diarchia": True}, ["M", "F"]),
        ({}, ["UNICO"]),
        ({"piu_persone": True}, ["VARI"]),
    ],
)
def test_posti_a_scelta_e_pattuglia(segreteria, posti, attesi):
    delega = IncaricoZona(
        anno_scout=ANNO,
        nome="Formazione capi",
        area=AreaIncarico.DELEGHE,
        pattuglia=PattugliaIncarico.MANUALE,
        **{"diarchia": False, **posti},
    )
    organigramma.salva_incarico(richiesta(segreteria), delega, [])
    assert delega.posti == attesi
    assert delega.organo.nome == "Pattuglia Formazione capi"


def test_deleghe_accanto_ai_nomi_senza_query_in_piu(client, segreteria, nomina):
    ada, luca = crea_capo("1", "Ada", "F"), crea_capo("2", "Luca")
    del_comitato = membri()
    nomina(del_comitato, ada, "VARI")
    nomina(del_comitato, luca, "VARI")
    client.force_login(segreteria)
    url = reverse("pattuglie:organigramma")
    client.get(url)
    crea_delega("Vuota")
    with CaptureQueriesContext(connection) as prima:
        client.get(url)
    vecchia = crea_delega("Stampa")
    nomine.cessa(richiesta(segreteria), nomina(vecchia, ada, "UNICO"))
    nomina(crea_delega("Formazione capi"), ada, "UNICO")
    nomina(crea_delega("Sviluppo"), ada, "UNICO")
    with CaptureQueriesContext(connection) as dopo:
        pagina = " ".join(client.get(url).text.split())
    assert len(prima) == len(dopo)
    assert 'Ada Prova <span class="fg-2 fs-sm">— Formazione capi, Sviluppo</span>' in pagina
    assert "Luca Prova</div>" in pagina
