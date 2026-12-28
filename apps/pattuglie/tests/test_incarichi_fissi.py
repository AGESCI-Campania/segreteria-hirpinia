"""Incarichi presenti ogni anno e incarichi con più persone (D-72)."""

import datetime
import threading

import pytest
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Ruolo
from apps.accounts.permessi import ruoli_effettivi
from apps.core.models import ImpostazioniPiattaforma
from apps.organizzazione.models import AnnoAssociativo
from apps.pattuglie import modulo, nomine, organigramma
from apps.pattuglie.composizione import componenti_al
from apps.pattuglie.models import (
    CAMPI_BLOCCATI_FISSI,
    INCARICHI_FISSI,
    AreaIncarico,
    IncaricoFisso,
    IncaricoZona,
    NominaZona,
    Organo,
    Posto,
    TipoCalendario,
    TipoOrgano,
    TokenCalendario,
)

from .conftest import ANNO, crea_capo, crea_comitato, crea_incarico, persona, richiesta

pytestmark = pytest.mark.django_db

VARI = Posto.VARI


def fisso(codice, anno=ANNO) -> IncaricoZona:
    organigramma.assicura_incarichi_fissi(anno)
    return IncaricoZona.objects.get(anno_scout=anno, fisso=codice)


def capo_con_account(codice, nome, **kwargs):
    capo = crea_capo(codice, nome, **kwargs)
    capo.utente = persona(f"{nome.lower()}@example.org", codice_socio=codice)
    capo.save()
    return capo


class TestIncarichiFissi:
    def test_creati_tutti_una_volta_sola(self):
        assert organigramma.assicura_incarichi_fissi(ANNO) == 7
        assert organigramma.assicura_incarichi_fissi(ANNO) == 0
        creati = {i.fisso: i for i in IncaricoZona.objects.all()}
        assert creati.keys() == {f.value for f in IncaricoFisso}
        for codice, definizione in INCARICHI_FISSI.items():
            for campo, valore in vars(definizione).items():
                assert getattr(creati[codice], campo) == valore, (codice, campo)
        assert {i.livello_foca_minimo for i in creati.values() if i.area == "COMITATO"} == {5}
        assert creati["IABZ_EG"].organo == Organo.objects.get(tipo="BRANCA", branca="EG")

    def test_quelli_esistenti_non_si_toccano(self):
        esistente = crea_comitato("Nostro nome", ruolo_tipo="RDZ", fisso="RDZ", ordine=9)
        assert organigramma.assicura_incarichi_fissi(ANNO) == 6
        esistente.refresh_from_db()
        assert (esistente.nome, esistente.ordine) == ("Nostro nome", 9)

    def test_nome_gia_usato_da_un_incarico_ordinario(self):
        crea_comitato("Consigliere Generale")
        assert fisso("CONSIGLIERE").nome == "Consigliere Generale (2)"

    def test_solo_anno_in_corso_e_prossimo_e_solo_a_modulo_acceso(self):
        assert organigramma.assicura_incarichi_fissi(ANNO - 1) == 0
        assert organigramma.assicura_incarichi_fissi(ANNO + 2) == 0
        ImpostazioniPiattaforma.objects.update(modulo_pattuglie_attivo=False)
        assert organigramma.assicura_incarichi_fissi(ANNO) == 0
        assert not IncaricoZona.objects.exists()

    def test_nascono_accendendo_il_modulo_e_dal_comando_periodico(self, segreteria):
        modulo.imposta(richiesta(segreteria), acceso=False)
        assert not IncaricoZona.objects.exists()
        modulo.imposta(richiesta(segreteria), acceso=True)
        assert IncaricoZona.objects.filter(anno_scout=ANNO).count() == 7
        assert IncaricoZona.objects.filter(anno_scout=ANNO + 1).count() == 7
        IncaricoZona.objects.all().delete()
        call_command("pattuglie_periodico")
        assert IncaricoZona.objects.count() == 14

    def test_nascono_aprendo_la_pagina(self, client, segreteria):
        client.force_login(segreteria)
        pagina = client.get(reverse("pattuglie:organigramma")).text
        for codice in IncaricoFisso:
            assert codice.label in pagina
        assert IncaricoZona.objects.count() == 7

    def test_non_si_eliminano(self, client, segreteria):
        incarico = fisso("AEZ")
        with pytest.raises(ValidationError, match="ogni anno"):
            organigramma.elimina_incarico(richiesta(segreteria), incarico)
        client.force_login(segreteria)
        assert "Elimina" not in client.get(reverse("pattuglie:incarico", args=[incarico.pk])).text
        client.post(reverse("pattuglie:incarico_elimina", args=[incarico.pk]))
        assert IncaricoZona.objects.filter(pk=incarico.pk).exists()

    @pytest.mark.parametrize(
        ("campo", "valore"),
        [
            ("area", AreaIncarico.SUPPORTO),
            ("diarchia", False),
            ("ruolo_tipo", ""),
            ("ruolo_branca", "LC"),
            ("partecipa_comitato", "CON_VOTO"),
            ("livello_foca_minimo", 2),
            ("fisso", ""),
        ],
    )
    def test_i_campi_strutturali_sono_bloccati(self, segreteria, campo, valore):
        incarico = fisso("IABZ_EG")
        setattr(incarico, campo, valore)
        with pytest.raises(ValidationError):
            organigramma.salva_incarico(richiesta(segreteria), incarico, [])

    def test_modifica_dalla_pagina(self, client, segreteria):
        """Un POST costruito a mano non cambia i campi che il form non mostra."""
        incarico = fisso("RDZ")
        client.force_login(segreteria)
        url = reverse("pattuglie:incarico_modifica", args=[incarico.pk])
        campi = client.get(url).context["form"].fields.keys()
        assert not campi & set(CAMPI_BLOCCATI_FISSI)
        risposta = client.post(
            url,
            {
                "nome": "I nostri Responsabili",
                "ordine": "7",
                "pattuglia": "NESSUNA",
                "partecipa_consiglio": "SENZA_VOTO",
                "delega_tematica": "Sviluppo",
                "area": "SUPPORTO",
                "ruolo_tipo": "",
                "livello_foca_minimo": "1",
                "partecipa_comitato": "NO",
                "fisso": "",
            },
        )
        assert risposta.status_code == 302
        prima = {c: getattr(incarico, c) for c in CAMPI_BLOCCATI_FISSI}
        incarico.refresh_from_db()
        assert {c: getattr(incarico, c) for c in CAMPI_BLOCCATI_FISSI} == prima
        assert (incarico.nome, incarico.ordine) == ("I nostri Responsabili", 7)
        assert incarico.partecipa_consiglio == "SENZA_VOTO"
        assert incarico.fisso == "RDZ"

    def test_il_form_non_propone_l_area_comitato(self, client, segreteria):
        client.force_login(segreteria)
        form = client.get(reverse("pattuglie:incarico_crea")).context["form"]
        assert "COMITATO" not in dict(form.fields["area"].choices)
        vecchio = crea_comitato()
        url = reverse("pattuglie:incarico_modifica", args=[vecchio.pk])
        assert "COMITATO" in dict(client.get(url).context["form"].fields["area"].choices)


@pytest.mark.django_db(transaction=True)
def test_due_richieste_contemporanee():
    Organo.objects.get_or_create(tipo="BRANCA", branca="LC", defaults={"nome": "Pattuglia L/C"})
    Organo.objects.get_or_create(tipo="BRANCA", branca="EG", defaults={"nome": "Pattuglia E/G"})
    Organo.objects.get_or_create(tipo="BRANCA", branca="RS", defaults={"nome": "Pattuglia R/S"})
    via = threading.Barrier(2)
    esiti = []

    def crea():
        try:
            via.wait(timeout=10)
            esiti.append(organigramma.assicura_incarichi_fissi(ANNO))
        finally:
            connection.close()

    fili = [threading.Thread(target=crea) for _ in range(2)]
    for filo in fili:
        filo.start()
    for filo in fili:
        filo.join(timeout=20)
    assert sorted(esiti) == [0, 7]
    assert IncaricoZona.objects.count() == 7


class TestCopiaDellAnno:
    def test_si_propone_anche_con_i_fissi_gia_creati(self, client, segreteria, nomina):
        nomina(fisso("RDZ"), crea_capo("1", "Luca"))
        organigramma.assicura_incarichi_fissi(ANNO + 1)
        assert organigramma.anno_da_copiare(ANNO + 1) == ANNO
        client.force_login(segreteria)
        url = reverse("pattuglie:organigramma") + f"?anno={ANNO + 1}"
        assert "Copia gli incarichi" in client.get(url).text
        crea_incarico("Ordinario", anno_scout=ANNO + 1)
        assert organigramma.anno_da_copiare(ANNO + 1) is None
        assert "Copia gli incarichi" not in client.get(url).text

    def test_non_dopo_una_nomina(self, nomina):
        crea_incarico("Ordinario")
        inizio = AnnoAssociativo(anno=ANNO + 1).data_inizio
        nomina(fisso("RDZ", ANNO + 1), crea_capo("1", "Luca"), data_inizio=inizio)
        assert organigramma.anno_da_copiare(ANNO + 1) is None

    def test_soli_fissi_mai_ricoperti_non_sono_un_origine(self):
        organigramma.assicura_incarichi_fissi(ANNO)
        assert organigramma.anno_da_copiare(ANNO + 1) is None

    def test_nessun_doppione_e_mandati_che_proseguono(self, segreteria, nomina):
        oltre = AnnoAssociativo(anno=ANNO + 1).data_inizio + datetime.timedelta(days=80)
        membri = fisso("MEMBRI")
        ada = nomina(membri, crea_capo("1", "Ada", "F"), VARI, data_fine=oltre)
        bea = nomina(membri, crea_capo("2", "Bea", "F"), VARI, data_fine=oltre)
        nomina(membri, crea_capo("3", "Ciro"), VARI)
        crea_incarico("Formatori", area="SUPPORTO", ruolo_tipo="", ruolo_branca="")
        # Nomi scambiati fra due fissi, e uno preso da un incarico ordinario.
        lc, eg = fisso("IABZ_LC"), fisso("IABZ_EG")
        IncaricoZona.objects.filter(pk=lc.pk).update(nome="x", delega_tematica="Caccia")
        IncaricoZona.objects.filter(pk=eg.pk).update(nome=lc.nome)
        IncaricoZona.objects.filter(pk=lc.pk).update(nome=eg.nome)
        organigramma.assicura_incarichi_fissi(ANNO + 1)

        assert organigramma.duplica_anno(richiesta(segreteria), ANNO + 1) == 8

        nuovo = IncaricoZona.objects.filter(anno_scout=ANNO + 1)
        assert nuovo.count() == 8 and nuovo.exclude(fisso="").count() == 7
        copiato = nuovo.get(fisso="IABZ_LC")
        assert (copiato.nome, copiato.delega_tematica) == ("Incaricati E/G", "Caccia")
        riportate = NominaZona.objects.filter(incarico=nuovo.get(fisso="MEMBRI"))
        assert {n.riportata_da for n in riportate} == {ada, bea}

    def test_origine_senza_fissi(self, segreteria):
        """Un anno precedente a questa regola, con un nome uguale a quello di un fisso."""
        crea_incarico("Consigliere Generale", area="SUPPORTO", ruolo_tipo="", ruolo_branca="")
        organigramma.duplica_anno(richiesta(segreteria), ANNO + 1)
        nuovo = IncaricoZona.objects.filter(anno_scout=ANNO + 1)
        assert nuovo.count() == 8
        assert nuovo.get(fisso="CONSIGLIERE").nome == "Consigliere Generale (2)"
        assert nuovo.get(fisso="RDZ").nome == "Responsabili di Zona"


class TestPiuPersone:
    def test_senza_limiti_di_numero_e_di_sesso(self, nomina):
        membri = fisso("MEMBRI")
        luca, marco = crea_capo("1", "Luca"), crea_capo("2", "Marco")
        prima = nomina(membri, luca, VARI)
        nomina(membri, marco, VARI)
        assert nomine.inizio_predefinito(membri, VARI) == timezone.localdate()
        with pytest.raises(ValidationError, match="ha già questo incarico"):
            nomina(membri, luca, VARI)
        with pytest.raises(ValidationError, match="non è previsto"):
            nomina(membri, crea_capo("3", "Ada", "F"), "F")
        assert [n.capo for n in organigramma.casella(membri).posti[0].in_carica] == [luca, marco]
        assert prima.posto == VARI

    def test_una_cessazione_non_tocca_gli_altri(self, nomina, segreteria):
        membri = fisso("MEMBRI")
        luca, marco = capo_con_account("1", "Luca"), capo_con_account("2", "Marco")
        nomine.cessa(richiesta(segreteria), nomina(membri, luca, VARI))
        nomina(membri, marco, VARI)
        nomina(membri, luca, VARI)  # rientra lo stesso giorno
        nomine.cessa(richiesta(segreteria), NominaZona.objects.get(capo=marco))
        assert ruoli_effettivi(marco.utente) == []
        assert [r.tipo for r in ruoli_effettivi(luca.utente)] == ["MCZ"]

    def test_tutte_in_ordine_di_cognome_anche_le_future(self, nomina):
        membri = fisso("MEMBRI")
        fra_poco = timezone.localdate() + datetime.timedelta(days=5)
        for codice, cognome, inizio in [
            ("1", "Verdi", None),
            ("2", "Bianchi", None),
            ("3", "Rossi", fra_poco),
            ("4", "Alba", fra_poco),
        ]:
            capo = crea_capo(codice, "Nome")
            capo.cognome = cognome
            capo.save()
            nomina(membri, capo, VARI, **({"data_inizio": inizio} if inizio else {}))
        posto = organigramma.casella(membri).posti[0]
        assert [n.capo.cognome for n in posto.in_carica] == ["Bianchi", "Verdi"]
        assert [n.capo.cognome for n in posto.prossime] == ["Alba", "Rossi"]

    def test_diarchia_e_piu_persone_non_insieme(self):
        with pytest.raises(ValidationError, match="non entrambe"):
            crea_incarico(diarchia=True, piu_persone=True)

    def test_i_posti_non_cambiano_con_qualcuno_in_carica(self, nomina, segreteria):
        incarico = crea_incarico(diarchia=False, piu_persone=True)
        nomina(incarico, crea_capo("1", "Luca"), VARI)
        incarico.piu_persone = False
        with pytest.raises(ValidationError, match="cessa prima"):
            organigramma.salva_incarico(richiesta(segreteria), incarico, [])

    @pytest.mark.parametrize("quante", [0, 1, 6])
    def test_pagine(self, client, segreteria, nomina, quante):
        membri = fisso("MEMBRI")
        for i in range(quante):
            nomina(membri, crea_capo(str(i), f"Persona{i}"), VARI)
        client.force_login(segreteria)
        pagina = client.get(reverse("pattuglie:organigramma")).text
        scheda = client.get(reverse("pattuglie:incarico", args=[membri.pk]))
        assert "Aggiungi una persona" in scheda.text
        assert ("Vacante" in scheda.text) == (quante == 0)
        assert not scheda.context["precedenti"]
        for i in range(quante):
            assert f"Persona{i} Prova" in pagina and f"Persona{i} Prova" in scheda.text
        url = reverse("pattuglie:nomina", args=[membri.pk, "VARI"])
        assert client.get(url).status_code == 200

    def test_le_query_non_crescono_con_le_persone(
        self, client, segreteria, nomina, django_assert_num_queries
    ):
        membri = fisso("MEMBRI")
        url = reverse("pattuglie:organigramma")
        client.force_login(segreteria)
        nomina(membri, crea_capo("0", "Primo"), VARI)
        client.get(url)
        with CaptureQueriesContext(connection) as una:
            client.get(url)
        for i in range(1, 8):
            nomina(membri, crea_capo(str(i), f"P{i}"), VARI)
        with django_assert_num_queries(len(una)):
            client.get(url)


class TestConsigliereGenerale:
    @pytest.mark.parametrize("livello", [4, None])
    def test_il_livello_5_non_ha_deroghe(self, nomina, livello):
        with pytest.raises(ValidationError, match="Fo.Ca."):
            nomina(fisso("CONSIGLIERE"), crea_capo("1", "Ada", "F", livello), VARI, motivo="Serve")
        assert not NominaZona.objects.exists()

    def test_piu_di_uno_senza_voto_in_comitato_e_con_voto_in_consiglio(self, nomina):
        for codice, nome in [("1", "Ada"), ("2", "Bea")]:
            nomina(fisso("CONSIGLIERE"), crea_capo(codice, nome, "F"), VARI)
        oggi = timezone.localdate()
        voti = {
            tipo: {c.capo.nome: c.con_voto for c in componenti_al(organo, oggi)}
            for tipo, organo in (
                (t, Organo.objects.get(tipo=t)) for t in (TipoOrgano.COMITATO, TipoOrgano.CONSIGLIO)
            )
        }
        assert voti[TipoOrgano.COMITATO] == {"Ada": False, "Bea": False}
        assert voti[TipoOrgano.CONSIGLIO] == {"Ada": True, "Bea": True}

    def test_il_ruolo_si_apre_e_si_chiude_con_la_nomina(self, nomina, segreteria):
        ada = capo_con_account("1", "Ada", sesso="F")
        fatta = nomina(fisso("CONSIGLIERE"), ada, VARI)
        assert [r.tipo for r in ruoli_effettivi(ada.utente)] == [Ruolo.Tipo.CGZ]
        nomine.cessa(richiesta(segreteria), fatta)
        assert ruoli_effettivi(ada.utente) == []


@pytest.mark.django_db(transaction=True)
def test_migrazione_dei_dati_della_prova():
    """Da `0009`, con gli incarichi del database di prova e due candidati allo stesso
    fisso. Alla fine si torna all'ultima migrazione, qualunque sia l'esito."""
    esecutore = MigrationExecutor(connection)
    ultime = [n for n in esecutore.loader.graph.leaf_nodes() if n[0] == "pattuglie"]
    # Tornando indietro resta valido solo il link di Zona, che poi si conserva.
    utente = persona("ada@example.org")
    for tipo in TipoCalendario:
        TokenCalendario.objects.create(utente=utente, calendario=tipo, token_hash=tipo.value)
    try:
        esecutore.migrate([("pattuglie", "0009_calendario")])
        vecchie = esecutore.loader.project_state([("pattuglie", "0009_calendario")]).apps
        Incarico = vecchie.get_model("pattuglie", "IncaricoZona")
        Nomina = vecchie.get_model("pattuglie", "NominaZona")
        Capo = vecchie.get_model("anagrafica", "Capo")

        def crea(nome, area, ruolo="", branca="", nominati=2, **altro):
            incarico = Incarico.objects.create(
                anno_scout=2027,
                nome=nome,
                area=area,
                ruolo_tipo=ruolo,
                ruolo_branca=branca,
                **altro,
            )
            for i in range(nominati):
                codice = f"{incarico.pk}{i}"
                Nomina.objects.create(
                    incarico=incarico,
                    capo=Capo.objects.create(codice_socio=codice, nome="N", cognome="C"),
                    posto="MF"[i],
                    data_inizio=datetime.date(2026, 10, 1),
                    data_fine=datetime.date(2027, 9, 30),
                )
            return incarico.pk

        voto = {"partecipa_comitato": "CON_VOTO", "partecipa_consiglio": "CON_VOTO"}
        rdz = crea("Responsabile di Zona", "COMITATO", "RDZ", livello_foca_minimo=5, **voto)
        lc = crea("Incaricato L/C", "BRANCHE", "IABZ", "LC", pattuglia="AUTORIZZAZIONI")
        formatori = crea("Formatori", "SUPPORTO", pattuglia="MANUALE")
        mcz = crea("Un membro", "COMITATO", "MCZ", livello_foca_minimo=5, **voto)
        eg_vuoto = crea("Branca E/G vuota", "BRANCHE", "IABZ", "EG", nominati=0)
        eg = crea("Branca E/G", "BRANCHE", "IABZ", "EG")
        eg_dopo = crea("Branca E/G altra", "BRANCHE", "IABZ", "EG")
        settore = crea("Settore PC", "SETTORI", "ISZ", nominati=1, ruolo_settore="PC")
        prima = dict(Incarico.objects.values_list("pk", "nome"))
        nomine_prima = set(Nomina.objects.values_list("pk", "incarico", "posto", "cessata_il"))
    finally:
        MigrationExecutor(connection).migrate(ultime)

    fissi = dict(IncaricoZona.objects.values_list("pk", "fisso"))
    assert fissi == {
        rdz: "RDZ",
        lc: "IABZ_LC",
        eg: "IABZ_EG",
        formatori: "",
        mcz: "",
        eg_vuoto: "",
        eg_dopo: "",
        settore: "",
    }
    invitati = IncaricoZona.objects.filter(invitato_allargato=True)
    assert set(invitati.values_list("pk", flat=True)) == {lc, eg, eg_vuoto, eg_dopo, settore}
    assert dict(IncaricoZona.objects.values_list("pk", "nome")) == prima
    valido = TokenCalendario.objects.get(revocato_il__isnull=True)
    assert (valido.calendario, valido.token_hash) == ("ZONA", "ZONA")
    dopo = set(NominaZona.objects.values_list("pk", "incarico", "posto", "cessata_il"))
    assert dopo == nomine_prima
