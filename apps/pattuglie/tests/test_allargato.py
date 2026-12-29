"""Comitato di Zona Allargato (D-72): chi ne fa parte, chi non lo vede, documenti."""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Ruolo
from apps.pattuglie import documenti, google_calendar, organigramma, presenze, riunioni, verbali
from apps.pattuglie.composizione import aggiungi, componenti_al
from apps.pattuglie.models import (
    AreaIncarico,
    IncaricoZona,
    Organo,
    Partecipazione,
    TipoDocumento,
    TipoOrgano,
)
from apps.pattuglie.permessi import organi_visibili

from .conftest import ANNO, crea_capo, crea_comitato, crea_incarico, persona, richiesta
from .test_riunioni import DOMANI, IERI, crea_riunione
from .test_verbali import ORE, leggi, leggi_pdf

pytestmark = pytest.mark.django_db

FRASE = (
    "Sono invitati a partecipare, senza diritto di voto, anche gli incaricati alle Branche e "
    "ai Settori."
)


@pytest.fixture(autouse=True)
def cartella_media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


@pytest.fixture
def allargato() -> Organo:
    return Organo.objects.get(tipo=TipoOrgano.ALLARGATO)


def salva(segreteria, nome, area, invitato=False, **kwargs) -> IncaricoZona:
    dati = {"diarchia": False, "piu_persone": True, "invitato_allargato": invitato, **kwargs}
    incarico = IncaricoZona(anno_scout=ANNO, nome=nome, area=area, **dati)
    return organigramma.salva_incarico(richiesta(segreteria), incarico)


def fisso(codice) -> IncaricoZona:
    organigramma.assicura_incarichi_fissi(ANNO)
    return IncaricoZona.objects.get(anno_scout=ANNO, fisso=codice)


def con_account(codice, nome, **kwargs):
    capo = crea_capo(codice, nome, **kwargs)
    capo.utente = persona(f"{nome.lower()}@example.org", codice_socio=codice)
    capo.save()
    return capo


class TestComposizione:
    def test_chi_c_e_e_con_quale_voto(self, segreteria, nomina, allargato):
        delega, supporto = AreaIncarico.DELEGHE, AreaIncarico.SUPPORTO
        for i, (nome, incarico, posto) in enumerate(
            [
                ("Rdz", fisso("RDZ"), "M"),
                ("Aez", fisso("AEZ"), "UNICO"),
                ("Membro", fisso("MEMBRI"), "VARI"),
                ("Consigliere", fisso("CONSIGLIERE"), "VARI"),
                ("Branca", fisso("IABZ_EG"), "M"),
                (
                    "Settore",
                    salva(
                        segreteria,
                        "PC",
                        AreaIncarico.SETTORI,
                        ruolo_tipo="ISZ",
                        ruolo_settore="PC",
                    ),
                    "VARI",
                ),
                ("DelegaSi", salva(segreteria, "Stampa", delega, True), "VARI"),
                ("DelegaNo", salva(segreteria, "Sito", delega), "VARI"),
                ("SupportoSi", salva(segreteria, "Formatori", supporto, True), "VARI"),
                ("SupportoNo", salva(segreteria, "Magazzino", supporto), "VARI"),
            ]
        ):
            nomina(incarico, crea_capo(str(i), nome), posto)
        oggi = timezone.localdate()
        assert {c.capo.nome: c.con_voto for c in componenti_al(allargato, oggi)} == {
            "Rdz": True,
            "Aez": True,
            "Membro": True,
            "Consigliere": False,
            "Branca": False,
            "Settore": False,
            "DelegaSi": False,
            "SupportoSi": False,
        }
        comitato = componenti_al(Organo.objects.get(tipo="COMITATO"), oggi)
        assert {c.capo.nome for c in comitato} == {"Rdz", "Aez", "Membro", "Consigliere"}

    def test_un_membro_con_un_incarico_da_invitato_vota(self, nomina, allargato):
        ada = crea_capo("1", "Ada")
        nomina(fisso("IABZ_LC"), ada)
        nomina(fisso("MEMBRI"), ada, "VARI")
        (c,) = componenti_al(allargato, timezone.localdate())
        assert c.con_voto and len(c.motivi) == 2

    def test_invito_normalizzato(self, segreteria):
        """Lo decide il service layer, qualunque valore arrivi."""
        assert fisso("IABZ_EG").invitato_allargato and not fisso("RDZ").invitato_allargato
        branca = crea_incarico(invitato_allargato=False)
        assert organigramma.salva_incarico(richiesta(segreteria), branca).invitato_allargato
        branca.partecipa_comitato = Partecipazione.CON_VOTO
        salvato = organigramma.salva_incarico(richiesta(segreteria), branca)
        assert not salvato.invitato_allargato
        eletto = crea_comitato(invitato_allargato=True)
        assert not organigramma.salva_incarico(richiesta(segreteria), eletto).invitato_allargato

    def test_le_query_non_crescono_con_le_persone(self, nomina, allargato):
        nomina(fisso("MEMBRI"), crea_capo("0", "Primo"), "VARI")
        oggi = timezone.localdate()
        with CaptureQueriesContext(connection) as una:
            componenti_al(allargato, oggi)
        for i in range(1, 6):
            nomina(fisso("MEMBRI"), crea_capo(str(i), f"P{i}"), "VARI")
        with CaptureQueriesContext(connection) as sei:
            assert len(componenti_al(allargato, oggi)) == 6
        assert len(una) == len(sei)


class TestForm:
    def _dati(self, **kwargs):
        return {
            "nome": "Stampa",
            "area": "SUPPORTO",
            "livello_foca_minimo": "3",
            "quante_persone": "PIU",
            "pattuglia": "NESSUNA",
            "partecipa_comitato": "NO",
            "partecipa_consiglio": "NO",
            "preferenza_comitato": "False",
            "ordine": "0",
            **kwargs,
        }

    @pytest.mark.parametrize("pagina", ["incarico_crea", "delega_crea"])
    def test_la_scelta_e_obbligatoria(self, client, segreteria, pagina):
        client.force_login(segreteria)
        url = reverse(f"pattuglie:{pagina}")
        campo = client.get(url).context["form"]["invitato_allargato"]
        assert campo.value() is None  # nessun valore già scelto
        risposta = client.post(url, self._dati())
        assert "invitato_allargato" in risposta.context["form"].errors
        assert not IncaricoZona.objects.exists()

    @pytest.mark.parametrize(("scelta", "atteso"), [("True", True), ("False", False)])
    def test_si_salva_e_si_ritrova(self, client, segreteria, scelta, atteso):
        client.force_login(segreteria)
        client.post(reverse("pattuglie:incarico_crea"), self._dati(invitato_allargato=scelta))
        incarico = IncaricoZona.objects.get()
        assert incarico.invitato_allargato is atteso
        pagina = client.get(reverse("pattuglie:incarico_modifica", args=[incarico.pk])).text
        assert f'<option value="{scelta}" selected>' in pagina

    def test_per_i_settori_non_serve(self, client, segreteria):
        client.force_login(segreteria)
        dati = self._dati(area="SETTORI", ruolo_tipo="ISZ", ruolo_settore="PC")
        assert client.post(reverse("pattuglie:incarico_crea"), dati).status_code == 302
        assert IncaricoZona.objects.get().invitato_allargato


class TestChiVede:
    @pytest.fixture
    def riunione(self, segreteria, nomina, allargato):
        nomina(fisso("MEMBRI"), con_account("1", "Membro"), "VARI", data_inizio=IERI)
        r = crea_riunione(segreteria, allargato, titolo="Segretissima")
        presenze.segna(segreteria, r, {"1": "P"})
        r.refresh_from_db()
        contenuti = {r.punti.first().pk: verbali.ContenutoPunto("Discusso", "", "")}
        verbale = verbali.salva_bozza(segreteria, r, contenuti, **ORE)
        verbali.pubblica(richiesta(segreteria), verbale)
        return r

    def _indirizzi(self, r):
        return [
            reverse("pattuglie:allargato"),
            reverse("pattuglie:appuntamento", args=[r.pk]),
            reverse("pattuglie:verbale_scarica", args=[r.pk, "pdf"]),
            reverse("pattuglie:verbale_scarica", args=[r.pk, "word"]),
            reverse("pattuglie:convocazione_scarica", args=[r.pk, "pdf"]),
            reverse("pattuglie:convocazione_scarica", args=[r.pk, "word"]),
        ]

    def test_chi_ne_fa_parte(self, client, segreteria, nomina, riunione):
        invitato, iabz = con_account("2", "Invitato"), con_account("3", "Iabz")
        nomina(salva(segreteria, "Stampa", AreaIncarico.DELEGHE, True), invitato, "VARI")
        nomina(fisso("IABZ_EG"), iabz)
        membro = riunione.presenze.get().capo
        for utente in (membro.utente, invitato.utente, iabz.utente):
            client.force_login(utente)
            assert client.get(reverse("pattuglie:allargato")).status_code == 200
            assert "Segretissima" in client.get(reverse("pattuglie:calendario")).text
            assert client.get(self._indirizzi(riunione)[1]).status_code == 200
            assert client.get(self._indirizzi(riunione)[2]).status_code == 200
        # Chi è solo invitato non vede il Comitato.
        for utente in (invitato.utente, iabz.utente):
            assert not organi_visibili(utente).filter(tipo="COMITATO").exists()

    def test_chi_non_lo_vede(self, client, segreteria, nomina, riunione):
        cg = persona("e0133@campania.agesci.it")
        Ruolo.objects.create(utente=cg, tipo=Ruolo.Tipo.CG, gruppo_id="E0133")
        delegato, in_pattuglia = con_account("4", "Delegato"), con_account("5", "Componente")
        delega = salva(
            segreteria, "Sito", AreaIncarico.DELEGHE, pattuglia="MANUALE", nome_pattuglia="Web"
        )
        nomina(delega, delegato, "VARI")
        aggiungi(segreteria, delega.organo, in_pattuglia)
        for utente in (cg, delegato.utente, in_pattuglia.utente):
            client.force_login(utente)
            for url in self._indirizzi(riunione):
                assert client.get(url).status_code == 404, (utente, url)
            for nome in ("panoramica", "calendario"):
                pagina = client.get(reverse(f"pattuglie:{nome}")).text
                assert "Allargato" not in pagina and "Segretissima" not in pagina
            assert not presenze.presenze_visibili(utente).exists()

    def test_segreteria_gestisce(self, client, segreteria, riunione):
        client.force_login(segreteria)
        for url in self._indirizzi(riunione):
            assert client.get(url).status_code == 200, url
        assert "Comitato di Zona Allargato" in client.get(reverse("pattuglie:modelli")).text
        panoramica = client.get(reverse("pattuglie:panoramica")).text
        assert reverse("pattuglie:allargato") in panoramica


def test_mai_su_google(monkeypatch, settings, segreteria, allargato):
    settings.CALENDAR_ID = "zona@example.org"
    monkeypatch.setattr(google_calendar, "_token", lambda: pytest.fail("non deve servire"))
    crea_riunione(segreteria, allargato, DOMANI)
    assert google_calendar.sincronizza() == 0


def test_punti_predefiniti(segreteria, allargato):
    assert riunioni.punti_predefiniti(allargato) == []
    riunioni.salva_punti_predefiniti(segreteria, "ALLARGATO", ["Verifica"])
    assert riunioni.punti_predefiniti(allargato) == ["Verifica"]


class TestDocumenti:
    def _documenti(self, segreteria, tipo):
        from apps.pattuglie.models import Verbale

        r = crea_riunione(segreteria, Organo.objects.get(tipo=tipo))
        verbale = Verbale.objects.create(appuntamento=r, **ORE)
        return {
            "verbale": (
                leggi(documenti.verbale_word(verbale)),
                leggi_pdf(documenti.verbale_pdf(verbale)),
            ),
            "convocazione": (
                leggi(documenti.convocazione_word(r)),
                leggi_pdf(documenti.convocazione_pdf(r)),
            ),
        }

    def test_come_quelli_del_comitato_piu_la_frase(self, segreteria):
        allargati = self._documenti(segreteria, "ALLARGATO")
        comitato = self._documenti(segreteria, "COMITATO")
        for nome, (word, pdf) in allargati.items():
            assert word.count(FRASE) == 1 and pdf.count(FRASE) == 1, nome
            assert "Comitato di Zona Allargato" in word and "Comitato di Zona Allargato" in pdf
            # Tolti il nome e la frase, il documento Word è lo stesso.
            senza = word.replace(f"{FRASE}\n", "").replace(" Allargato", "")
            assert senza.replace(" ALLARGATO", "") == comitato[nome][0]
            for testo in comitato[nome]:
                assert "invitati" not in testo and "allargato" not in testo.lower()
        assert "Il Comitato di Zona è validamente costituito" in allargati["verbale"][0]

    def test_la_frase_segue_l_ordine_del_giorno(self, segreteria):
        for word, pdf in self._documenti(segreteria, "ALLARGATO").values():
            assert f"varie ed eventuali.\n\n{FRASE}\n" in word
            assert f"varie ed eventuali. {FRASE}" in pdf

    def test_nessun_dato_personale_nei_modelli(self):
        from docx import Document

        for tipo in (TipoDocumento.VERBALE_ALLARGATO, TipoDocumento.CONVOCAZIONE_ALLARGATO):
            percorso = documenti.CARTELLA_MODELLI / f"{tipo.lower()}.docx"
            dati = Document(str(percorso)).core_properties
            assert (dati.author, dati.last_modified_by) == ("AGESCI Zona Hirpinia", "")
