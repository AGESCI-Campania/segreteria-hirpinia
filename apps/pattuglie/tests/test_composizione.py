"""Composizione di pattuglie, Consiglio e Comitato (D-72)."""

import datetime

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Ruolo
from apps.anagrafica.incarichi import cessa_incarico_manuale
from apps.anagrafica.models import (
    BrancaUnita,
    FunzioneIncarico,
    IncaricoUnita,
    OrigineIncarico,
    TrasferimentoCapo,
)
from apps.organizzazione.gruppi import disattiva_gruppo
from apps.organizzazione.models import AnnoAssociativo, Gruppo
from apps.pattuglie import composizione, organigramma, permessi
from apps.pattuglie.models import (
    ComponenteOrgano,
    Organo,
    OrigineComponente,
    Partecipazione,
    PattugliaIncarico,
    SpostamentoManuale,
    VersoSpostamento,
)

from .conftest import ANNO, crea_capo, crea_comitato, crea_incarico, persona, richiesta

pytestmark = pytest.mark.django_db
OGGI = timezone.localdate()


def in_unita(capo, branca, gruppo="E0133", anno=ANNO, origine=OrigineIncarico.IMPORT, **kwargs):
    Gruppo.objects.get_or_create(codice=gruppo, defaults={"nome": f"GRUPPO {gruppo}"})
    kwargs.setdefault("funzione", FunzioneIncarico.AIUTO_CAPO_UNITA)
    return IncaricoUnita.objects.create(
        capo=capo,
        anno_scout=anno,
        gruppo_servizio_id=gruppo,
        codice_unita=f"{branca}1",
        nome_unita="UNITA",
        branca=branca,
        origine=origine,
        **kwargs,
    )


def organo(**filtro) -> Organo:
    return Organo.objects.get(**filtro)


def nomi(o, giorno=OGGI):
    return {c.capo.nome for c in composizione.componenti_al(o, giorno)}


class TestPattugliaDiBranca:
    def test_chi_serve_in_due_branche_e_in_entrambe(self):
        ada = crea_capo("1", "Ada", "F")
        in_unita(ada, BrancaUnita.LC)
        in_unita(ada, BrancaUnita.RS)
        composizione.ricalcola_tutto()
        assert nomi(organo(branca="LC")) == {"Ada"}
        assert nomi(organo(branca="RS")) == {"Ada"}
        assert nomi(organo(branca="EG")) == set()

    def test_chi_serve_in_due_gruppi_resta_finche_ne_ha_uno(self):
        ada = crea_capo("1", "Ada")
        primo = in_unita(ada, BrancaUnita.EG)
        in_unita(ada, BrancaUnita.EG, gruppo="E0200")
        composizione.ricalcola_tutto()
        eg = organo(branca="EG")
        assert len(composizione.componenti_al(eg, OGGI)) == 1
        primo.cessato_il = timezone.now()
        primo.save()
        composizione.ricalcola_tutto()
        assert nomi(eg) == {"Ada"}
        assert eg.righe.filter(al__isnull=True).count() == 1

    def test_ricalcolo_senza_novita_non_scrive(self):
        ada = crea_capo("1", "Ada")
        vecchio = in_unita(ada, BrancaUnita.EG)
        assert composizione.ricalcola_tutto() == 1
        # L'import ricrea gli incarichi: la riga resta la stessa.
        vecchio.cessato_il = timezone.now()
        vecchio.save()
        in_unita(ada, BrancaUnita.EG)
        assert composizione.ricalcola_tutto() == 0

    def test_inizio_anno_vale_l_anno_prima_finche_il_gruppo_non_importa(self):
        ada, bea = crea_capo("1", "Ada"), crea_capo("2", "Bea")
        in_unita(ada, BrancaUnita.EG, anno=ANNO - 1)
        in_unita(bea, BrancaUnita.EG, anno=ANNO - 1, gruppo="E0200")
        composizione.ricalcola_tutto()
        eg = organo(branca="EG")
        assert nomi(eg) == {"Ada", "Bea"}
        carlo = crea_capo("3", "Carlo")
        in_unita(carlo, BrancaUnita.EG)
        composizione.ricalcola_tutto()
        assert nomi(eg) == {"Carlo", "Bea"}

    def test_incarico_manuale_del_nuovo_anno_si_aggiunge(self):
        ada, bea = crea_capo("1", "Ada"), crea_capo("2", "Bea")
        in_unita(ada, BrancaUnita.EG, anno=ANNO - 1)
        in_unita(bea, BrancaUnita.EG, origine=OrigineIncarico.MANUALE)
        composizione.ricalcola_tutto()
        assert nomi(organo(branca="EG")) == {"Ada", "Bea"}

    def test_escluso_chi_si_e_trasferito_dopo_quell_anno(self):
        ada = crea_capo("1", "Ada")
        in_unita(ada, BrancaUnita.EG, anno=ANNO - 1)
        nuovo = Gruppo.objects.create(codice="E0200", nome="ARIANO 1")
        TrasferimentoCapo.objects.create(
            capo=ada, anno_scout=ANNO, gruppo_origine_id="E0133", gruppo_destino=nuovo
        )
        composizione.ricalcola_tutto()
        assert nomi(organo(branca="EG")) == set()

    def test_esclusi_capo_disattivato_e_gruppo_non_attivo(self, segreteria):
        ada, bea = crea_capo("1", "Ada"), crea_capo("2", "Bea")
        in_unita(ada, BrancaUnita.EG)
        in_unita(bea, BrancaUnita.EG, gruppo="E0200")
        composizione.ricalcola_tutto()
        ada.attivo = False
        ada.save()
        disattiva_gruppo(utente=segreteria, gruppo=Gruppo.objects.get(pk="E0200"), motivo="chiuso")
        composizione.ricalcola_tutto()
        assert nomi(organo(branca="EG")) == set()

    def test_disattivare_un_gruppo_aggiorna_subito(self, segreteria):
        in_unita(crea_capo("1", "Ada"), BrancaUnita.EG, gruppo="E0200")
        composizione.ricalcola_tutto()
        disattiva_gruppo(utente=segreteria, gruppo=Gruppo.objects.get(pk="E0200"), motivo="chiuso")
        assert nomi(organo(branca="EG")) == set()

    def test_cessare_un_incarico_manuale_aggiorna_subito(self, segreteria):
        incarico = in_unita(crea_capo("1", "Ada"), BrancaUnita.EG, origine=OrigineIncarico.MANUALE)
        composizione.ricalcola_tutto()
        cessa_incarico_manuale(utente=segreteria, incarico=incarico)
        assert nomi(organo(branca="EG")) == set()

    def test_composizione_a_una_data_passata(self, monkeypatch):
        ada = crea_capo("1", "Ada")
        eg = organo(branca="EG")
        ComponenteOrgano.objects.create(
            organo=eg,
            capo=ada,
            origine=OrigineComponente.AUTORIZZAZIONE,
            gruppo_servizio_id="E0133",
            dal=OGGI - datetime.timedelta(days=30),
            al=OGGI - datetime.timedelta(days=10),
        )
        assert nomi(eg, OGGI - datetime.timedelta(days=11)) == {"Ada"}
        assert nomi(eg, OGGI - datetime.timedelta(days=10)) == set()

    def test_ingresso_convenzionale_solo_alla_prima_lettura(self, monkeypatch):
        monkeypatch.setattr(composizione, "ANNO_AVVIO", ANNO)
        in_unita(crea_capo("1", "Ada"), BrancaUnita.LC)
        composizione.ricalcola_tutto()
        inizio = AnnoAssociativo(anno=ANNO).data_inizio
        assert ComponenteOrgano.objects.get(capo_id="1").dal == inizio
        in_unita(crea_capo("2", "Bea"), BrancaUnita.EG)
        composizione.ricalcola_tutto()
        assert ComponenteOrgano.objects.get(capo_id="2").dal == OGGI

    def test_incaricato_senza_servizio_ne_fa_parte(self, nomina, segreteria):
        incarico = organigramma.salva_incarico(
            richiesta(segreteria), crea_incarico(pattuglia=PattugliaIncarico.AUTORIZZAZIONI), []
        )
        nomina(incarico, crea_capo("9", "Ivo"))
        (ivo,) = composizione.componenti_al(organo(branca="EG"), OGGI)
        assert ivo.incaricato and ivo.motivi == ["Branca E/G"]


class TestSpostamenti:
    def _sposta(self, utente, capo, verso, gruppo="E0133"):
        return composizione.registra_spostamento(
            utente,
            organo=organo(branca="EG"),
            capo=capo,
            gruppo=Gruppo.objects.get(pk=gruppo),
            verso=verso,
        )

    def test_entra_ed_esce(self, segreteria):
        ada, bea = crea_capo("1", "Ada"), crea_capo("2", "Bea")
        in_unita(ada, BrancaUnita.EG, anno=ANNO - 1)
        composizione.ricalcola_tutto()
        self._sposta(segreteria, bea, VersoSpostamento.ENTRA)
        self._sposta(segreteria, ada, VersoSpostamento.ESCE)
        assert nomi(organo(branca="EG")) == {"Bea"}
        composizione.ricalcola_tutto()
        assert nomi(organo(branca="EG")) == {"Bea"}

    def test_annullare_uno_spostamento_non_ne_crea_un_altro(self, segreteria):
        bea = crea_capo("2", "Bea")
        self._sposta(segreteria, bea, VersoSpostamento.ENTRA)
        self._sposta(segreteria, bea, VersoSpostamento.ESCE)
        assert nomi(organo(branca="EG")) == set()
        assert not SpostamentoManuale.objects.filter(sostituito_il__isnull=True).exists()

    def test_l_autorizzazione_li_sostituisce_con_un_avviso(self, segreteria):
        bea = crea_capo("2", "Bea")
        self._sposta(segreteria, bea, VersoSpostamento.ENTRA)
        assert composizione.avvisi_spostamenti({"E0133": ANNO - 1}) == []
        (avviso,) = composizione.avvisi_spostamenti({"E0133": ANNO})
        assert "Bea Prova" in avviso.dettaglio
        composizione.dopo_import_autorizzazioni({"E0133": ANNO})
        assert nomi(organo(branca="EG")) == set()

    def test_solo_segreteria_e_rdz(self):
        bea = crea_capo("2", "Bea")
        with pytest.raises(PermissionDenied):
            self._sposta(persona("x@y.it"), bea, VersoSpostamento.ENTRA)


class TestPattugliaDiIncarico:
    @pytest.fixture
    def formatori(self, segreteria):
        incarico = crea_comitato(pattuglia=PattugliaIncarico.MANUALE)
        incarico.nome_pattuglia = "Formatori"
        return organigramma.salva_incarico(richiesta(segreteria), incarico, []).organo

    def test_componenti_a_mano(self, segreteria, formatori):
        ada = crea_capo("1", "Ada")
        composizione.aggiungi(segreteria, formatori, ada)
        with pytest.raises(ValidationError):
            composizione.aggiungi(segreteria, formatori, ada)
        assert nomi(formatori) == {"Ada"}
        composizione.togli(segreteria, formatori, ada)
        assert nomi(formatori) == set()
        with pytest.raises(ValidationError):
            composizione.aggiungi(segreteria, organo(branca="EG"), ada)

    def test_stessa_pattuglia_da_un_anno_all_altro_e_rinomina(self, segreteria, formatori):
        incarico = formatori.incarichi.get()
        altro = crea_comitato(anno_scout=ANNO + 1, pattuglia=PattugliaIncarico.MANUALE)
        altro.nome_pattuglia = "Formatori"
        assert organigramma.salva_incarico(richiesta(segreteria), altro, []).organo == formatori
        incarico.nome_pattuglia = "Pattuglia Formatori"
        organigramma.salva_incarico(richiesta(segreteria), incarico, [])
        formatori.refresh_from_db()
        assert formatori.nome == "Pattuglia Formatori"

    def test_senza_incarichi_non_e_piu_in_attivita(self, segreteria, formatori):
        incarico = formatori.incarichi.get()
        incarico.pattuglia = PattugliaIncarico.NESSUNA
        organigramma.salva_incarico(richiesta(segreteria), incarico, [])
        formatori.refresh_from_db()
        assert not formatori.attivo


class TestConsiglioEComitato:
    def test_composizione_e_voto(self, nomina):
        in_unita(crea_capo("1", "Cg"), BrancaUnita.ADULTI, funzione=FunzioneIncarico.CAPO_GRUPPO)
        in_unita(crea_capo("2", "Ae"), BrancaUnita.ADULTI, funzione=FunzioneIncarico.AE_GRUPPO)
        in_unita(crea_capo("3", "Capo"), BrancaUnita.EG)
        composizione.ricalcola_tutto()
        nomina(
            crea_comitato(
                partecipa_comitato=Partecipazione.CON_VOTO,
                partecipa_consiglio=Partecipazione.CON_VOTO,
            ),
            crea_capo("4", "Membro"),
        )
        nomina(crea_incarico(partecipa_consiglio=Partecipazione.SENZA_VOTO), crea_capo("5", "Iabz"))
        nomina(
            crea_comitato(
                "Consigliere Generale",
                partecipa_comitato=Partecipazione.SENZA_VOTO,
                partecipa_consiglio=Partecipazione.CON_VOTO,
            ),
            crea_capo("6", "Cons"),
        )
        voti = {
            c.capo.nome: c.con_voto
            for c in composizione.componenti_al(organo(tipo="CONSIGLIO"), OGGI)
        }
        assert voti == {"Cg": True, "Ae": True, "Membro": True, "Iabz": False, "Cons": True}
        comitato = composizione.componenti_al(organo(tipo="COMITATO"), OGGI)
        assert {c.capo.nome: c.con_voto for c in comitato} == {"Membro": True, "Cons": False}

    def test_un_invitato_che_e_anche_capogruppo_vota(self, nomina):
        ada = crea_capo("1", "Ada")
        in_unita(ada, BrancaUnita.ADULTI, funzione=FunzioneIncarico.CAPO_GRUPPO)
        composizione.ricalcola_tutto()
        nomina(crea_incarico(partecipa_consiglio=Partecipazione.SENZA_VOTO), ada)
        (c,) = composizione.componenti_al(organo(tipo="CONSIGLIO"), OGGI)
        assert c.con_voto and len(c.motivi) == 2


class TestSegretariEPermessi:
    @pytest.fixture
    def eg(self):
        return organo(branca="EG")

    @pytest.fixture
    def ada(self):
        capo = crea_capo("1", "Ada")
        in_unita(capo, BrancaUnita.EG)
        composizione.ricalcola_tutto()
        capo.utente = persona("ada@example.org")
        capo.save()
        return capo

    @pytest.fixture
    def ivo(self, nomina, segreteria):
        capo = crea_capo("9", "Ivo")
        capo.utente = persona("ivo@example.org")
        capo.save()
        incarico = organigramma.salva_incarico(
            richiesta(segreteria), crea_incarico(pattuglia=PattugliaIncarico.AUTORIZZAZIONI), []
        )
        nomina(incarico, capo)
        return capo

    def test_l_incaricato_nomina_e_il_segretario_gestisce(self, eg, ada, ivo):
        assert not permessi.puo_gestire(ada.utente, eg)
        composizione.nomina_segretario(ivo.utente, eg, ada)
        assert permessi.puo_gestire(ada.utente, eg)
        assert not permessi.puo_nominare_segretari(ada.utente, eg)
        assert not permessi.puo_gestire(ada.utente, organo(branca="LC"))
        with pytest.raises(PermissionDenied):
            composizione.nomina_segretario(ada.utente, eg, ivo)

    def test_uscendo_dalla_pattuglia_si_perde_la_segreteria(self, eg, ada, ivo):
        composizione.nomina_segretario(ivo.utente, eg, ada)
        IncaricoUnita.objects.update(cessato_il=timezone.now())
        composizione.ricalcola_tutto()
        assert not permessi.puo_gestire(ada.utente, eg)

    def test_segretario_solo_fra_i_componenti(self, eg, ivo):
        with pytest.raises(ValidationError):
            composizione.nomina_segretario(ivo.utente, eg, crea_capo("3", "Fuori"))

    def test_organi_visibili(self, ada, ivo, segreteria):
        def tipi(utente):
            return {o.nome for o in permessi.organi_visibili(utente)}

        assert tipi(ada.utente) == {"Pattuglia E/G"}
        assert tipi(ivo.utente) == {"Pattuglia E/G", "Comitato di Zona Allargato"}
        assert len(tipi(segreteria)) == 6
        assert len(tipi(persona("aez@campania.agesci.it", Ruolo.Tipo.AEZ))) == 6
        cg = persona("cg@campania.agesci.it")
        Ruolo.objects.create(utente=cg, tipo=Ruolo.Tipo.CG, gruppo_id="E0133")
        assert tipi(cg) == {
            "Pattuglia L/C",
            "Pattuglia E/G",
            "Pattuglia R/S",
            "Consiglio di Zona",
        }
        assert tipi(persona("nessuno@example.org")) == set()

    def test_pagine(self, client, ada, ivo, segreteria, eg):
        client.force_login(ada.utente)
        assert client.get(reverse("pattuglie:panoramica")).status_code == 200
        pagina = client.get(reverse("pattuglie:organo", args=[eg.pk]))
        assert "Ada Prova" in pagina.content.decode()
        assert "Nomina segretario" not in pagina.content.decode()
        lc = organo(branca="LC")
        assert client.get(reverse("pattuglie:organo", args=[lc.pk])).status_code == 404
        assert client.get(reverse("pattuglie:consiglio")).status_code == 404
        assert client.get(reverse("pattuglie:componenti", args=[eg.pk])).status_code == 403
        assert client.get(reverse("pattuglie:componenti_cerca", args=[eg.pk])).status_code == 403

        client.force_login(segreteria)
        for nome in ("panoramica", "pattuglie", "consiglio", "comitato"):
            assert client.get(reverse(f"pattuglie:{nome}")).status_code == 200
        url = reverse("pattuglie:componenti", args=[eg.pk])
        assert client.get(url).status_code == 200
        bea = crea_capo("2", "Bea")
        client.post(url, {"codice_socio": bea.pk, "gruppo_servizio": "E0133"})
        assert nomi(eg) == {"Ada", "Ivo", "Bea"}
        client.post(
            reverse("pattuglie:componente_esce", args=[eg.pk]),
            {"codice_socio": bea.pk, "gruppo": "E0133"},
        )
        assert nomi(eg) == {"Ada", "Ivo"}
        client.post(reverse("pattuglie:segretario_nomina", args=[eg.pk]), {"codice_socio": ada.pk})
        assert permessi.puo_gestire(ada.utente, eg)
