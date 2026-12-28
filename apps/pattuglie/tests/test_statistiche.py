# ruff: noqa: F811  (le fixture importate da test_riunioni)
"""Cruscotti e statistiche di presenza (D-72)."""

import datetime
import io

import pytest
from django.core.exceptions import PermissionDenied
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from apps.accounts.models import Ruolo
from apps.anagrafica.models import BrancaUnita, Capo, FunzioneIncarico
from apps.organizzazione.models import Gruppo, anno_scout_corrente, anno_scout_del
from apps.pattuglie import composizione, presenze, riunioni, statistiche
from apps.pattuglie.models import Appuntamento, Organo
from apps.pattuglie.statistiche import Conteggio, Mese, Quadro

from .conftest import crea_capo, persona
from .test_composizione import in_unita
from .test_riunioni import (  # noqa: F401  (fixture)
    IERI,
    capi,
    composizione_da_ieri,
    crea_riunione,
    eg,
)

pytestmark = pytest.mark.django_db
ANNO = anno_scout_del(IERI)


@pytest.fixture
def capogruppo():
    cg = persona("gruppo@campania.agesci.it")
    Ruolo.objects.create(utente=cg, tipo=Ruolo.Tipo.CG, gruppo_id="E0200")
    return cg


@pytest.fixture
def dati(segreteria, eg, capi):
    """E/G: Ada (E0133) 2 su 2, Bea (censita E0133, in servizio E0200) 1 su 2."""
    in_unita(crea_capo("5", "Cleo"), BrancaUnita.LC, gruppo="E0200")
    composizione.ricalcola_tutto()
    for dalle, bea in ((18, "P"), (20, "A")):
        r = crea_riunione(segreteria, eg, dalle=dalle, a=dalle + 1)
        presenze.segna(segreteria, r, {"1": "P", "2": bea})
    lc = crea_riunione(segreteria, Organo.objects.get(branca="LC"), dalle=10, a=11)
    presenze.segna(segreteria, lc, {"5": "P"})
    annullata = crea_riunione(segreteria, eg, dalle=14, a=15)
    presenze.segna(segreteria, annullata, {"1": "A", "2": "A"})
    annullata.refresh_from_db()
    riunioni.annulla(segreteria, annullata)


def e0200() -> Gruppo:
    return Gruppo.objects.get(codice="E0200")


class TestQuadri:
    def test_gruppo(self, dati, capogruppo):
        q = statistiche.cruscotto_gruppo(capogruppo, e0200(), ANNO)
        assert {r.capo.nome: r.perche for r in q.righe} == {
            "Bea": "in servizio",
            "Cleo": "censito e in servizio" if _censito_in("5", "E0200") else "in servizio",
        }
        # Totale presenze su totale convocazioni, non media delle percentuali.
        assert (q.totale.presenti, q.totale.convocati) == (2, 3)
        assert (q.totale_zona.presenti, q.totale_zona.convocati) == (4, 5)
        eg_ = next(c for c in q.colonne if c.organo.branca == "EG")
        assert (eg_.propri.percentuale, eg_.zona.percentuale) == (50, 75)
        assert [c.convocati for _, c in q.riunioni] == [1, 1, 1]

    def test_zona(self, dati, segreteria):
        q = statistiche.quadro_zona(segreteria, ANNO)
        assert not q.confronto and len(q.righe) == 3
        assert {g.codice: (c.presenti, c.convocati) for g, c in q.gruppi}["E0200"] == (2, 3)
        assert [i.organo.tipo for i in q.istituzionali] == ["CONSIGLIO", "COMITATO", "ALLARGATO"]

    def test_consiglio_solo_la_propria_diarchia(self, segreteria, capogruppo):
        for codice, gruppo in (("6", "E0133"), ("7", "E0200")):
            in_unita(
                crea_capo(codice, f"Cg{codice}"),
                BrancaUnita.ADULTI,
                gruppo=gruppo,
                funzione=FunzioneIncarico.CAPO_GRUPPO,
            )
        composizione.ricalcola_tutto()
        r = crea_riunione(segreteria, Organo.objects.get(tipo="CONSIGLIO"))
        presenze.segna(segreteria, r, {"6": "A", "7": "P"})
        (consiglio,) = statistiche.cruscotto_gruppo(capogruppo, e0200(), ANNO).istituzionali
        assert [(c.nome, n.presenti, n.convocati) for c, n in consiglio.righe] == [("Cg7", 1, 1)]

    def test_accessi(self, dati, capogruppo, capi, eg, segreteria):
        with pytest.raises(PermissionDenied):
            statistiche.cruscotto_gruppo(capogruppo, Gruppo.objects.get(codice="E0133"), ANNO)
        with pytest.raises(PermissionDenied):
            statistiche.quadro_zona(capogruppo, ANNO)
        with pytest.raises(PermissionDenied):
            statistiche.statistiche_organo(capi[0].utente, eg, ANNO)
        composizione.nomina_segretario(segreteria, eg, capi[0])
        assert statistiche.statistiche_organo(capi[0].utente, eg, ANNO).totale.convocati == 4

    def test_le_mie(self, dati, capi, capogruppo):
        (mie,) = statistiche.mie_presenze(capi[1].utente, ANNO)
        assert (mie.conteggio.presenti, mie.conteggio.convocati) == (1, 2)
        assert statistiche.mie_presenze(capogruppo, ANNO) == []


def _censito_in(codice: str, gruppo: str) -> bool:
    return "censito" in composizione.capi_dei_gruppi([gruppo]).get(codice, set())


def _quadro_mesi(*mesi: tuple[int, int, int]) -> Quadro:
    """(mese, percentuale del gruppo, percentuale di Zona); -1 = nessuna riunione."""
    elenco = []
    for mese, propria, zona in mesi:
        m = Mese(datetime.date(2026, mese, 1))
        if propria >= 0:
            m.propri = Conteggio(propria, 100)
        if zona >= 0:
            m.zona = Conteggio(zona, 100)
        elenco.append(m)
    return Quadro("G", 2027, [], [], elenco, [], Conteggio(), Conteggio(), True)


class TestGrafici:
    def test_mesi_senza_riunioni_senza_punto(self):
        g = statistiche.grafico_mesi(_quadro_mesi((10, 0, 100), (11, -1, -1), (12, 50, 52)))
        gruppo, zona = g.linee
        assert len(gruppo.punti) == len(zona.punti) == 2 and len(g.mesi) == 3
        assert gruppo.punti[0].y > gruppo.punti[1].y > zona.punti[1].y > zona.punti[0].y
        assert abs(gruppo.y_nome - zona.y_nome) >= 12

    def test_un_mese_solo_non_fa_un_andamento(self):
        assert statistiche.grafico_mesi(_quadro_mesi((10, 50, 50))) is None

    def test_mesi_da_ottobre(self, segreteria, eg, capi):
        r = crea_riunione(segreteria, eg)
        presenze.segna(segreteria, r, {"1": "P", "2": "P"})
        mesi = statistiche.quadro_zona(segreteria, ANNO).mesi
        assert mesi[0].primo == datetime.date(ANNO - 1, 10, 1)
        assert mesi[-1].primo == IERI.replace(day=1)


class TestPagine:
    URL = reverse("pattuglie:cruscotto")

    def test_capogruppo(self, client, dati, capogruppo):
        client.force_login(capogruppo)
        pagina = client.get(self.URL, {"anno": ANNO}).content.decode()
        assert "Cleo" in pagina and "Media di Zona" in pagina
        # Nessun nome di capi di altri gruppi.
        assert "Prova Ada" not in pagina
        assert client.get(self.URL, {"gruppo": "E0133"}).status_code == 403

    def test_zona_e_scelta_del_gruppo(self, client, dati, segreteria):
        client.force_login(segreteria)
        assert "Tutta la Zona" in client.get(self.URL, {"anno": ANNO}).content.decode()
        r = client.get(self.URL, {"anno": ANNO, "gruppo": "E0200"})
        assert r.context["gruppo"].codice == "E0200"

    def test_componente_va_alle_sue(self, client, dati, capi):
        client.force_login(capi[0].utente)
        r = client.get(self.URL, follow=True)
        assert "Le mie presenze" in r.content.decode()
        statistiche_eg = reverse(
            "pattuglie:statistiche_organo", args=[Organo.objects.get(branca="EG").pk]
        )
        assert client.get(statistiche_eg).status_code == 403

    def test_excel(self, client, dati, capogruppo):
        Capo.objects.filter(pk="5").update(cognome="=1+1")
        client.force_login(capogruppo)
        r = client.get(self.URL, {"anno": ANNO, "formato": "excel"})
        cartella = load_workbook(io.BytesIO(r.content))
        assert cartella.sheetnames[:4] == ["Capi", "Pattuglie", "Mesi", "Riunioni"]
        valori = [c.value for riga in cartella["Capi"] for c in riga]
        assert "'=1+1" in valori and "Ada" not in valori

    def test_pdf(self, client, dati, segreteria):
        client.force_login(segreteria)
        r = client.get(self.URL, {"anno": ANNO, "formato": "pdf"})
        assert r.content.startswith(b"%PDF")

    def test_senza_dati(self, client, segreteria):
        client.force_login(segreteria)
        for formato in ("", "pdf", "excel"):
            assert client.get(self.URL, {"formato": formato}).status_code == 200
        assert not Appuntamento.objects.filter(inizio__lt=timezone.now()).exists()
        assert anno_scout_corrente() >= ANNO
