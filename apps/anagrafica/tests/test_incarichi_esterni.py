"""Incarichi esterni a zona o regione (D-78). Solo persone inventate."""

import pytest
from auditlog.models import LogEntry
from django.core.exceptions import PermissionDenied, ValidationError
from django.urls import reverse

from apps.accounts.models import Ruolo
from apps.anagrafica import incarichi_esterni
from apps.anagrafica.esportazione import FiltriEsportazione, genera_righe_esportazione
from apps.anagrafica.models import CensimentoCapo, IncaricoEsterno, IncaricoUnita
from apps.anagrafica.tests.test_capi_in_attesa import (  # noqa: F401  (fixture)
    ANNO,
    _autorizza,
    _censito,
    _in_lista,
    _menu,
    _persona,
    altro,
    gruppo,
)
from apps.pattuglie.models import ComponenteOrgano

pytestmark = pytest.mark.django_db

DATI = {
    "gruppo": "NAPOLI 3",
    "zona_regione": "Zona Napoli",
    "branca": "EG",
    "funzione": "CAPO_UNITA",
}


@pytest.fixture
def capo(gruppo):  # noqa: F811
    """Censito quest'anno e assente dall'autorizzazione del suo gruppo."""
    _censito("10", gruppo, anno=ANNO)
    capo = _censito("11", gruppo, anno=ANNO, cognome="ESTERNI")
    _autorizza("10")
    assert _in_lista("E0133") == {"11"}
    return capo


@pytest.fixture
def cg(gruppo):  # noqa: F811
    utente = _persona("cg@campania.agesci.it")
    Ruolo.objects.create(utente=utente, tipo=Ruolo.Tipo.CG, gruppo=gruppo)
    return utente


@pytest.fixture
def segreteria():
    return _persona("segreteria@campania.agesci.it", Ruolo.Tipo.SEGRETERIA)


def _dell_anno_scorso(capo) -> IncaricoEsterno:
    return IncaricoEsterno.objects.create(capo=capo, anno_scout=ANNO - 1, **DATI)


class TestRegole:
    def test_toglie_da_senza_incarichi_e_basta(self, capo, cg):
        ruoli, componenti = Ruolo.objects.count(), ComponenteOrgano.objects.count()
        incarico = incarichi_esterni.registra(cg, "11", **{**DATI, "funzione": "CAPO_GRUPPO"})
        assert _in_lista("E0133") == set()
        censimento = CensimentoCapo.objects.get(capo=capo)
        assert not censimento.a_disposizione
        assert not censimento.is_capogruppo
        assert censimento.branca == ""
        assert Ruolo.objects.count() == ruoli
        assert ComponenteOrgano.objects.count() == componenti
        assert not IncaricoUnita.objects.filter(capo=capo).exists()
        assert LogEntry.objects.get_for_object(incarico).exists()

    def test_un_nuovo_import_non_lo_tocca(self, capo, cg):
        incarichi_esterni.registra(cg, "11", **DATI)
        piano, _ = _autorizza("10")
        assert piano.senza_incarichi == []
        assert _in_lista("E0133") == set()

    def test_chiuso_torna_in_elenco(self, capo, cg):
        incarico = incarichi_esterni.registra(cg, "11", **DATI)
        incarichi_esterni.chiudi(cg, incarico)
        assert _in_lista("E0133") == {"11"}
        assert CensimentoCapo.objects.get(capo=capo).a_disposizione
        incarico.refresh_from_db()
        assert incarico.chiuso_da == cg
        with pytest.raises(ValidationError):
            incarichi_esterni.chiudi(cg, incarico)
        incarichi_esterni.registra(cg, "11", **DATI)

    def test_vale_un_anno_e_si_conferma(self, capo, cg):
        _dell_anno_scorso(capo)
        assert _in_lista("E0133") == {"11"}
        assert list(incarichi_esterni.da_confermare(["10", "11"])) == ["11"]
        (nuovo,) = incarichi_esterni.conferma_anno(cg, "11")
        assert (nuovo.anno_scout, nuovo.gruppo, nuovo.creato_da) == (ANNO, "NAPOLI 3", cg)
        assert _in_lista("E0133") == set()
        with pytest.raises(ValidationError):
            incarichi_esterni.conferma_anno(cg, "11")

    def test_uno_chiuso_non_si_riconferma(self, capo, cg):
        vecchio = _dell_anno_scorso(capo)
        incarichi_esterni.chiudi(cg, vecchio)
        assert incarichi_esterni.da_confermare(["11"]) == {}

    def test_branca_obbligatoria_e_doppioni(self, capo, cg):
        with pytest.raises(ValidationError) as errore:
            incarichi_esterni.registra(cg, "11", **{**DATI, "branca": ""})
        assert "branca" in errore.value.message_dict
        incarichi_esterni.registra(cg, "11", **DATI)
        with pytest.raises(ValidationError, match="già registrato"):
            incarichi_esterni.registra(cg, "11", **DATI)

    def test_perimetro(self, capo, altro, cg):  # noqa: F811
        _censito("20", altro, anno=ANNO)
        estraneo = _dell_anno_scorso(_censito("21", altro, anno=ANNO))
        senza_ruolo = _persona("nessuno@example.org")
        for utente, codice in ((cg, "20"), (senza_ruolo, "11"), (cg, "999")):
            with pytest.raises(PermissionDenied):
                incarichi_esterni.registra(utente, codice, **DATI)
        with pytest.raises(PermissionDenied):
            incarichi_esterni.conferma_anno(cg, "21")
        with pytest.raises(PermissionDenied):
            incarichi_esterni.chiudi(cg, estraneo)

    def test_capo_disattivato(self, capo, segreteria):
        incarichi_esterni.registra(segreteria, "11", **DATI)
        capo.attivo = False
        capo.save()
        assert not incarichi_esterni.elenco(segreteria).exists()
        with pytest.raises(PermissionDenied):
            incarichi_esterni.registra(segreteria, "11", **{**DATI, "gruppo": "NAPOLI 4"})


class TestEsportazione:
    def _righe(self, utente, **filtri):
        righe = genera_righe_esportazione(utente, FiltriEsportazione(anno_scout=ANNO, **filtri))
        return [r for r in righe if r.codice_socio == "11"]

    def test_riga_e_filtri(self, capo, cg):
        assert self._righe(cg)[0].funzione_label == "A disposizione"
        incarichi_esterni.registra(cg, "11", **DATI)
        (riga,) = self._righe(cg)
        assert riga.gruppo_servizio_nome == "NAPOLI 3 (Zona Napoli)"
        assert (riga.nome_unita, riga.funzione_label) == ("Incarico esterno", "Capo unità")
        assert self._righe(cg, gruppo=("E0133",), branca=("EG",), funzione=("CAPO_UNITA",))
        assert not self._righe(cg, branca=("LC",))
        assert not self._righe(cg, funzione=("CAPO_GRUPPO",))
        assert not self._righe(cg, unita=("T1",))


class TestPagine:
    def test_giro_completo(self, client, capo, cg):
        client.force_login(cg)
        elenco = reverse("anagrafica:senza_incarichi")
        modulo = reverse("anagrafica:incarico_esterno", args=["11"])
        assert modulo in client.get(elenco).content.decode()
        assert f'href="{elenco}"' in client.get(modulo).content.decode()

        senza_branca = client.post(modulo, {**DATI, "branca": ""}).content.decode()
        assert "indica la branca" in senza_branca
        pagina = client.post(modulo, DATI, follow=True).content.decode()
        assert "NAPOLI 3" in pagina
        assert "Tutti i capi hanno un incarico" in pagina
        # La voce di menu resta: è lì che l'incarico si chiude.
        assert "Senza incarichi" in _menu(cg)
        incarichi = reverse("anagrafica:capo_incarichi", args=["11"])
        assert "NAPOLI 3 (Zona Napoli)" in client.get(incarichi).content.decode()
        assert "già registrato" in client.post(modulo, DATI).content.decode()

        incarico = IncaricoEsterno.objects.get()
        chiudi = reverse("anagrafica:incarico_esterno_chiudi", args=[incarico.pk])
        assert modulo in client.post(chiudi, follow=True).content.decode()

    def test_conferma_dell_anno_scorso(self, client, capo, cg):
        _dell_anno_scorso(capo)
        client.force_login(cg)
        conferma = reverse("anagrafica:incarico_esterno_conferma", args=["11"])
        assert conferma in client.get(reverse("anagrafica:senza_incarichi")).content.decode()
        pagina = client.post(conferma, follow=True).content.decode()
        assert "confermato per quest&#x27;anno" in pagina
        assert conferma not in pagina

    def test_fuori_perimetro(self, client, capo, altro, cg):  # noqa: F811
        _censito("20", altro, anno=ANNO)
        client.force_login(cg)
        modulo = reverse("anagrafica:incarico_esterno", args=["20"])
        assert client.get(modulo).status_code == 404
        assert client.post(modulo, DATI).status_code == 404
        assert not IncaricoEsterno.objects.exists()

    def test_senza_ruolo(self, client, capo):
        client.force_login(_persona("nessuno@example.org"))
        for nome, argomento in (
            ("incarico_esterno", "11"),
            ("incarico_esterno_conferma", "11"),
            ("incarico_esterno_chiudi", 1),
        ):
            indirizzo = reverse(f"anagrafica:{nome}", args=[argomento])
            assert client.post(indirizzo, DATI).status_code == 403
