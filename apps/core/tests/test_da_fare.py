"""Il riquadro «Da fare» della Home conta ciò che le pagine collegate mostrano davvero."""

from __future__ import annotations

import datetime

import pytest
from allauth.mfa.models import Authenticator
from django.utils import timezone

from apps.accounts.models import Ruolo, StatoUtente, TipoUtente, Utente
from apps.anagrafica.models import Capo, CensimentoCapo, IncaricoUnita, OrigineIncarico
from apps.assemblee.models import Assemblea, Seduta, TipoAssemblea
from apps.core import da_fare
from apps.organizzazione.models import Gruppo, anno_scout_corrente

pytestmark = pytest.mark.django_db


def _utente(nome: str, ruolo: str | None = None, gruppo: Gruppo | None = None) -> Utente:
    utente = Utente.objects.create(
        username=nome,
        email=f"{nome}@example.org",
        tipo=TipoUtente.PERSONA,
        stato=StatoUtente.ATTIVO,
    )
    if ruolo:
        Ruolo.objects.create(utente=utente, tipo=ruolo, gruppo=gruppo)
        Authenticator.objects.create(user=utente, type=Authenticator.Type.TOTP, data={})
    return utente


@pytest.fixture
def capo_senza_incarichi():
    gruppo = Gruppo.objects.create(codice="E9101", nome="BORGO ESEMPIO 1")
    capo = Capo.objects.create(codice_socio="900100", nome="Ada", cognome="Prova")
    anno = anno_scout_corrente()
    CensimentoCapo.objects.create(capo=capo, gruppo=gruppo, anno_scout=anno)
    # Solo un gruppo con l'autorizzazione importata può avere capi senza incarichi.
    altra = Capo.objects.create(codice_socio="900101", nome="Eva", cognome="Prova")
    CensimentoCapo.objects.create(capo=altra, gruppo=gruppo, anno_scout=anno)
    IncaricoUnita.objects.create(
        capo=altra,
        gruppo_servizio=gruppo,
        anno_scout=anno,
        codice_unita="B1",
        nome_unita="BRANCO",
        branca="LC",
        genere_unita="MISTO",
        funzione="CAPO UNITA'",
        origine=OrigineIncarico.IMPORT,
    )
    return capo


def test_chi_non_ha_ruoli_non_vede_nulla(capo_senza_incarichi):
    assert da_fare.voci(_utente("nessuno")) == []


def test_i_capi_senza_incarichi_solo_a_chi_li_assegna(capo_senza_incarichi):
    voce = next(
        v for v in da_fare.voci(_utente("seg", Ruolo.Tipo.SEGRETERIA)) if "incaric" in v.testo
    )
    assert (voce.numero, voce.testo) == (1, "capo senza incarichi")
    assert all("incaric" not in v.testo for v in da_fare.voci(_utente("iabz", Ruolo.Tipo.IABZ)))


def test_un_capogruppo_conta_solo_il_suo_gruppo(capo_senza_incarichi):
    altro = Gruppo.objects.create(codice="E9102", nome="VALLE ESEMPIO 2")
    assert da_fare.voci(_utente("cg", Ruolo.Tipo.CG, altro)) == []


def test_assemblea_in_corso_in_cima_finche_non_si_chiude(capo_senza_incarichi):
    segreteria = _utente("seg", Ruolo.Tipo.SEGRETERIA)
    assemblea = Assemblea.objects.create(
        tipo=TipoAssemblea.PRIMAVERILE, anno_scout=anno_scout_corrente(), creata_da=segreteria
    )
    seduta = Seduta.objects.create(
        assemblea=assemblea,
        convocazione=1,
        data=timezone.localdate(),
        ora=datetime.time(9, 30),
        luogo="Sala esempio",
        aperta_il=timezone.now(),
    )
    prima = da_fare.voci(segreteria)[0]
    assert "lavori in corso" in prima.testo and prima.urgente
    seduta.chiusa_il = timezone.now()
    seduta.save()
    assert all("lavori in corso" not in v.testo for v in da_fare.voci(segreteria))


def test_la_home_mostra_il_riquadro(client, capo_senza_incarichi):
    client.force_login(_utente("seg", Ruolo.Tipo.SEGRETERIA))
    html = client.get("/").content.decode()
    assert "Da fare" in html and "capo senza incarichi" in html and "Tutte le funzioni" in html
    assert 'id="invito-app"' in html


def test_nessun_appuntamento_a_modulo_spento():
    assert da_fare.prossimi_appuntamenti(_utente("seg", Ruolo.Tipo.SEGRETERIA)) == []
