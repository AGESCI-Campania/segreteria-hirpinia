"""Riunioni, eventi e presenze (D-72)."""

import datetime

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Ruolo
from apps.anagrafica.models import BrancaUnita, FunzioneIncarico
from apps.pattuglie import composizione, organigramma, presenze, riunioni
from apps.pattuglie.models import (
    Appuntamento,
    ComponenteOrgano,
    Organo,
    PattugliaIncarico,
    Presenza,
    StatoAppuntamento,
)

from .conftest import crea_capo, crea_incarico, persona, richiesta
from .test_composizione import in_unita

pytestmark = pytest.mark.django_db
IERI = timezone.localdate() - datetime.timedelta(days=1)
DOMANI = timezone.localdate() + datetime.timedelta(days=1)


def alle(giorno, ora) -> datetime.datetime:
    return timezone.make_aware(datetime.datetime.combine(giorno, datetime.time(ora)))


def crea_riunione(utente, organo, giorno=IERI, dalle=20, a=22, punti=("Uno", "Due"), **kwargs):
    return riunioni.salva(
        utente,
        Appuntamento(
            organo=organo,
            tipo=kwargs.pop("tipo", "RIUNIONE"),
            titolo=kwargs.pop("titolo", "Riunione"),
            luogo="Sede",
            inizio=alle(giorno, dalle),
            fine=alle(giorno, a),
            **kwargs,
        ),
        list(punti),
    )


@pytest.fixture(autouse=True)
def composizione_da_ieri(monkeypatch):
    """Le righe aperte nei test valgono già ieri."""
    monkeypatch.setattr(
        composizione,
        "_ingressi_convenzionali",
        lambda: dict.fromkeys(["E0133", "E0200"], IERI - datetime.timedelta(days=30)),
    )


@pytest.fixture
def eg():
    return Organo.objects.get(branca="EG")


@pytest.fixture
def capi():
    ada, bea = crea_capo("1", "Ada", "F"), crea_capo("2", "Bea", "F")
    in_unita(ada, BrancaUnita.EG)
    in_unita(bea, BrancaUnita.EG, gruppo="E0200")
    composizione.ricalcola_tutto()
    for capo in (ada, bea):
        capo.utente = persona(f"{capo.nome.lower()}@example.org")
        capo.save()
    return ada, bea


class TestCiclo:
    def test_svolta_solo_con_tutti_i_segni(self, segreteria, eg, capi):
        r = crea_riunione(segreteria, eg)
        with pytest.raises(ValidationError, match="Bea Prova"):
            presenze.segna(segreteria, r, {"1": "P"})
        assert not Presenza.objects.exists()
        presenze.segna(segreteria, r, {"1": "P", "2": "A"})
        r.refresh_from_db()
        assert r.svolta

    def test_un_import_successivo_non_cambia_i_convocati(self, segreteria, eg, capi):
        r = crea_riunione(segreteria, eg)
        presenze.segna(segreteria, r, {"1": "P", "2": "A"})
        ComponenteOrgano.objects.filter(capo_id="2").delete()
        in_unita(crea_capo("3", "Carlo"), BrancaUnita.EG)
        composizione.ricalcola_tutto()
        assert [c.nome for c in presenze.convocati(r)] == ["Ada", "Bea"]
        presenze.segna(segreteria, r, {"1": "P", "2": "P"})
        assert r.presenze.filter(esito="P").count() == 2

    def test_non_si_segna_il_futuro_ne_un_evento_ne_un_annullata(self, segreteria, eg, capi):
        tutti = {"1": "P", "2": "P"}
        with pytest.raises(ValidationError):
            presenze.segna(segreteria, crea_riunione(segreteria, eg, DOMANI), tutti)
        with pytest.raises(ValidationError):
            presenze.segna(segreteria, crea_riunione(segreteria, eg, tipo="EVENTO"), tutti)
        r = crea_riunione(segreteria, eg)
        riunioni.annulla(segreteria, r)
        with pytest.raises(ValidationError):
            presenze.segna(segreteria, r, tutti)

    def test_annullata_e_ripristinata(self, segreteria, eg, capi):
        r = crea_riunione(segreteria, eg)
        presenze.segna(segreteria, r, {"1": "P", "2": "A"})
        r.refresh_from_db()
        riunioni.annulla(segreteria, r)
        riunioni.ripristina(segreteria, r)
        assert r.stato == StatoAppuntamento.SVOLTA

    def test_il_giorno_di_una_riunione_svolta_non_cambia(self, segreteria, eg, capi):
        r = crea_riunione(segreteria, eg)
        presenze.segna(segreteria, r, {"1": "P", "2": "A"})
        r.refresh_from_db()
        r.inizio -= datetime.timedelta(days=2)
        with pytest.raises(ValidationError):
            riunioni.salva(segreteria, r, ["Uno"])

    def test_i_punti_verbalizzati_non_si_perdono(self, segreteria, eg):
        r = crea_riunione(segreteria, eg)
        r.punti.filter(titolo="Uno").update(testo="Discusso")
        riunioni.salva(segreteria, r, ["Tre", "Uno"])
        assert [(p.ordine, p.titolo, p.testo) for p in r.punti.all()] == [
            (1, "Tre", ""),
            (2, "Uno", "Discusso"),
        ]
        with pytest.raises(ValidationError):
            riunioni.salva(segreteria, r, ["Tre"])
        assert r.punti.count() == 2

    def test_solo_chi_gestisce(self, eg, capi):
        with pytest.raises(PermissionDenied):
            crea_riunione(capi[0].utente, eg)

    def test_sovrapposizioni(self, segreteria, eg):
        lc = Organo.objects.get(branca="LC")
        r = crea_riunione(segreteria, eg, dalle=20, a=22)
        crea_riunione(segreteria, lc, dalle=22, a=23)
        assert not riunioni.sovrapposizioni(alle(IERI, 18), alle(IERI, 20))
        assert list(riunioni.sovrapposizioni(alle(IERI, 21), alle(IERI, 22))) == [r]
        assert not riunioni.sovrapposizioni(r.inizio, r.fine, escluso=r.pk)
        riunioni.annulla(segreteria, r)
        assert not riunioni.sovrapposizioni(alle(IERI, 21), alle(IERI, 22))


class TestRegolaIabz:
    @pytest.fixture
    def ivo(self, segreteria, nomina, capi, monkeypatch):
        """Incaricato E/G che fa servizio in un'unità L/C."""
        ivo = crea_capo("9", "Ivo")
        in_unita(ivo, BrancaUnita.LC)
        composizione.ricalcola_tutto()
        incarico = organigramma.salva_incarico(
            richiesta(segreteria), crea_incarico(pattuglia=PattugliaIncarico.AUTORIZZAZIONI), []
        )
        nomina(incarico, ivo, data_inizio=IERI - datetime.timedelta(days=30))
        return ivo

    def _esito(self, segreteria, eg, esito_eg, ore_lc=(20, 22)):
        lc = Organo.objects.get(branca="LC")
        qui = crea_riunione(segreteria, lc, dalle=ore_lc[0], a=ore_lc[1])
        la = crea_riunione(segreteria, eg, dalle=20, a=22)
        presenze.segna(segreteria, qui, {"9": "A"})
        presenze.segna(segreteria, la, {"9": esito_eg, "1": "P", "2": "P"})
        (effettiva,) = presenze.effettive(qui.presenze.all())
        return effettiva, la

    def test_presente_in_entrambe_se_in_contemporanea(self, segreteria, eg, ivo):
        effettiva, _ = self._esito(segreteria, eg, "P", (21, 23))
        assert effettiva.presente and effettiva.come_incaricato_di == eg
        assert effettiva.descrizione == "Presente come IABZ della Pattuglia E/G"

    def test_non_vale_se_solo_consecutive(self, segreteria, eg, ivo):
        assert not self._esito(segreteria, eg, "P", (22, 23))[0].presente

    def test_non_vale_se_assente_anche_nella_propria(self, segreteria, eg, ivo):
        assert not self._esito(segreteria, eg, "A")[0].presente

    def test_non_vale_se_l_altra_e_annullata(self, segreteria, eg, ivo):
        effettiva, la = self._esito(segreteria, eg, "P")
        la.refresh_from_db()
        riunioni.annulla(segreteria, la)
        assert not presenze.effettive([effettiva.presenza])[0].presente

    def test_non_vale_al_contrario(self, segreteria, eg, ivo):
        lc = Organo.objects.get(branca="LC")
        qui, la = crea_riunione(segreteria, lc), crea_riunione(segreteria, eg)
        presenze.segna(segreteria, qui, {"9": "P"})
        presenze.segna(segreteria, la, {"9": "A", "1": "P", "2": "P"})
        assert not presenze.effettive(la.presenze.filter(capo_id="9"))[0].presente


class TestPresenzeVisibili:
    @pytest.fixture
    def svolta(self, segreteria, eg, capi):
        r = crea_riunione(segreteria, eg)
        presenze.segna(segreteria, r, {"1": "P", "2": "A"})
        return r

    def _nomi(self, utente):
        return {p.capo.nome for p in presenze.presenze_visibili(utente)}

    def test_ognuno_le_sue(self, svolta, capi, segreteria):
        assert self._nomi(capi[0].utente) == {"Ada"}
        assert self._nomi(segreteria) == {"Ada", "Bea"}
        assert self._nomi(persona("mcz@campania.agesci.it", Ruolo.Tipo.MCZ)) == {"Ada", "Bea"}
        assert self._nomi(persona("x@example.org")) == set()

    def test_chi_gestisce_vede_la_sua_pattuglia(self, svolta, capi, eg, segreteria):
        composizione.nomina_segretario(segreteria, eg, capi[0])
        assert self._nomi(capi[0].utente) == {"Ada", "Bea"}

    def test_capogruppo_i_propri_capi(self, svolta):
        # Bea è censita in E0133 e in servizio in E0200: conta per entrambi.
        for gruppo, attesi in (("E0133", {"Ada", "Bea"}), ("E0200", {"Bea"})):
            cg = persona(f"{gruppo}@campania.agesci.it")
            Ruolo.objects.create(utente=cg, tipo=Ruolo.Tipo.CG, gruppo_id=gruppo)
            assert self._nomi(cg) == attesi

    def test_consiglio_solo_la_propria_diarchia(self, segreteria):
        for codice, gruppo in (("5", "E0133"), ("6", "E0133"), ("7", "E0200")):
            in_unita(
                crea_capo(codice, f"Cg{codice}"),
                BrancaUnita.ADULTI,
                gruppo=gruppo,
                funzione=FunzioneIncarico.CAPO_GRUPPO,
            )
        composizione.ricalcola_tutto()
        r = crea_riunione(segreteria, Organo.objects.get(tipo="CONSIGLIO"))
        presenze.segna(segreteria, r, {"5": "P", "6": "A", "7": "P"})
        cg = persona("gruppo@campania.agesci.it")
        Ruolo.objects.create(utente=cg, tipo=Ruolo.Tipo.CG, gruppo_id="E0133")
        assert self._nomi(cg) == {"Cg5", "Cg6"}


class TestPagine:
    DATI = {
        "titolo": "Riunione di pattuglia",
        "giorno": IERI.isoformat(),
        "ora_inizio": "21:00",
        "ora_fine": "00:30",
        "luogo": "Avellino",
        "ordine_del_giorno": "Verifica\n\n- San Giorgio",
        "promemoria_giorni": "3",
    }

    def test_dalla_convocazione_alle_presenze(self, client, segreteria, eg, capi):
        client.force_login(segreteria)
        crea = reverse("pattuglie:appuntamento_crea", args=[eg.pk, "riunione"])
        assert client.get(crea).status_code == 200
        client.post(crea, self.DATI)
        r = Appuntamento.objects.get()
        assert [p.titolo for p in r.punti.all()] == ["Verifica", "San Giorgio"]
        assert (r.fine - r.inizio) == datetime.timedelta(hours=3, minutes=30)
        url = reverse("pattuglie:appuntamento", args=[r.pk])
        assert "Segna tutti presenti" in client.get(url).content.decode()
        client.post(
            reverse("pattuglie:presenze_segna", args=[r.pk]), {"esito_1": "P", "esito_2": "A"}
        )
        assert "Presenti 1 su 2" in client.get(url).content.decode()
        assert (
            client.get(reverse("pattuglie:appuntamento_modifica", args=[r.pk])).status_code == 200
        )

        client.force_login(capi[0].utente)
        pagina = client.get(url).content.decode()
        assert "Ada Prova: Presente" in pagina and "Bea Prova" not in pagina
        assert (
            "Tu: presente" in client.get(reverse("pattuglie:organo", args=[eg.pk])).content.decode()
        )
        assert client.get(crea).status_code == 403
        assert (
            "Riunione di pattuglia" in client.get(reverse("pattuglie:calendario")).content.decode()
        )

    def test_la_sovrapposizione_chiede_conferma(self, client, segreteria, eg):
        crea_riunione(segreteria, eg, dalle=21, a=22)
        client.force_login(segreteria)
        url = reverse("pattuglie:appuntamento_crea", args=[eg.pk, "riunione"])
        assert "Negli stessi orari" in client.post(url, self.DATI).content.decode()
        client.post(url, {**self.DATI, "conferma": "1"})
        assert Appuntamento.objects.count() == 2

    def test_evento_di_piu_giorni(self, client, segreteria, eg):
        client.force_login(segreteria)
        url = reverse("pattuglie:appuntamento_crea", args=[eg.pk, "evento"])
        dati = {
            "titolo": "San Giorgio",
            "giorno": DOMANI.isoformat(),
            "data_fine": (DOMANI + datetime.timedelta(days=1)).isoformat(),
        }
        assert client.post(url, dati).status_code == 302
        evento = Appuntamento.objects.get()
        assert evento.giornata_intera and evento.quando.startswith("dal ")

    def test_consiglio_con_punti_statutari(self, client, segreteria):
        consiglio = Organo.objects.get(tipo="CONSIGLIO")
        predefiniti = riunioni.punti_predefiniti(consiglio)
        assert len(predefiniti) == 10
        client.force_login(segreteria)
        url = reverse("pattuglie:appuntamento_crea", args=[consiglio.pk, "riunione"])
        client.post(
            url,
            {**self.DATI, "punti_predefiniti": predefiniti[3:5], "ordine_del_giorno": "Altro"},
        )
        punti = [p.titolo for p in Appuntamento.objects.get().punti.all()]
        assert punti == [*predefiniti[3:5], "Altro"]

    def test_appuntamento_di_altri_404(self, client, segreteria, capi):
        r = crea_riunione(segreteria, Organo.objects.get(tipo="COMITATO"))
        client.force_login(capi[0].utente)
        assert client.get(reverse("pattuglie:appuntamento", args=[r.pk])).status_code == 404
        cg = persona("cg@campania.agesci.it")
        Ruolo.objects.create(utente=cg, tipo=Ruolo.Tipo.CG, gruppo_id="E0133")
        client.force_login(cg)
        assert client.get(reverse("pattuglie:appuntamento", args=[r.pk])).status_code == 404
