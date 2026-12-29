"""Correggere i dati di una campagna finché gli importi non sono congelati."""

import datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest
from auditlog.models import LogEntry
from django.core.exceptions import PermissionDenied, ValidationError
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Delega, Ruolo
from apps.contributi.campagne import modifica_campagna, puo_modificare_campagna
from apps.contributi.models import (
    Campagna,
    ContributoPartecipazione,
    Partecipazione,
    StatoCampagna,
)


def _modifica(scena, *, utente=None, sessione=None, **dati) -> Campagna:
    base = {
        "anno": 2026,
        "budget": Decimal("1000.00"),
        "tetto_per_partecipazione": Decimal("50.00"),
        "data_inizio_inserimento": datetime.date(2025, 10, 1),
        "data_fine_inserimento": datetime.date(2026, 9, 30),
    }
    return modifica_campagna(
        SimpleNamespace(session=sessione or {}),
        utente=utente or scena.segreteria,
        campagna=scena.campagna,
        **{**base, **dati},
    )


def _in_stato(scena, stato: str) -> None:
    """`scena.campagna` resta indietro, come in una pagina aperta da tempo."""
    Campagna.objects.filter(pk=scena.campagna.pk).update(stato=stato)


class TestRegola:
    @pytest.mark.parametrize("stato", [StatoCampagna.APERTA, StatoCampagna.IN_VALUTAZIONE])
    def test_si_corregge_ed_e_tracciato(self, scena, stato):
        _in_stato(scena, stato)
        _modifica(scena, budget=Decimal("800.00"), data_fine_inserimento=datetime.date(2026, 8, 1))
        campagna = Campagna.objects.get()
        assert campagna.budget == Decimal("800.00")
        assert campagna.data_fine_inserimento == datetime.date(2026, 8, 1)
        assert campagna.stato == stato
        voce = LogEntry.objects.get_for_object(campagna).first()
        assert voce.changes["budget"] == ["1000.00", "800.00"]

    @pytest.mark.parametrize("stato", [StatoCampagna.CHIUSA, StatoCampagna.LIQUIDATA])
    def test_dopo_la_chiusura_no(self, scena, stato):
        _in_stato(scena, stato)
        with pytest.raises(ValidationError, match="non si possono più cambiare"):
            _modifica(scena, budget=Decimal("800.00"))
        assert Campagna.objects.get().budget == Decimal("1000.00")
        assert not puo_modificare_campagna(scena.segreteria, Campagna.objects.get())

    def test_anno_solo_senza_partecipazioni(self, scena):
        with pytest.raises(ValidationError) as errore:
            _modifica(scena, anno=2027)
        assert "anno" in errore.value.message_dict
        Partecipazione.objects.all().delete()
        assert _modifica(scena, anno=2027).anno == 2027

    def test_anno_gia_usato(self, scena):
        Partecipazione.objects.all().delete()
        Campagna.objects.create(
            anno=2027,
            budget=Decimal("1.00"),
            data_inizio_inserimento=datetime.date(2026, 10, 1),
            data_fine_inserimento=datetime.date(2027, 9, 30),
        )
        with pytest.raises(ValidationError):
            _modifica(scena, anno=2027)

    @pytest.mark.parametrize(
        ("dati", "restano"),
        [
            ({"budget": Decimal("800.00")}, False),
            ({"tetto_per_partecipazione": Decimal("40.00")}, False),
            ({"data_fine_inserimento": datetime.date(2026, 8, 1)}, True),
        ],
    )
    def test_le_simulazioni_vecchie_si_cancellano(self, scena, dati, restano):
        ContributoPartecipazione.objects.create(
            partecipazione=scena.partecipazione, importo=Decimal("50.00"), is_simulazione=True
        )
        _modifica(scena, **dati)
        assert ContributoPartecipazione.objects.exists() == restano

    @pytest.mark.parametrize("chi", ["cg", "mcz"])
    def test_chi_non_gestisce_le_campagne(self, scena, chi):
        with pytest.raises(PermissionDenied):
            _modifica(scena, utente=getattr(scena, chi))

    def test_mai_per_delega(self, scena):
        oggi = timezone.localdate()
        Delega.objects.create(
            ruolo=Ruolo.objects.get(utente=scena.segreteria),
            delegante=scena.segreteria,
            delegato=scena.altro_cg,
            data_inizio=oggi,
            data_fine=oggi + datetime.timedelta(days=5),
        )
        with pytest.raises(PermissionDenied):
            _modifica(scena, utente=scena.altro_cg)

    def test_vietata_in_impersonificazione(self, scena):
        with pytest.raises(PermissionDenied):
            _modifica(scena, sessione={"hijack_history": ["1"]}, budget=Decimal("800.00"))
        assert Campagna.objects.get().budget == Decimal("1000.00")


class TestPagina:
    @pytest.fixture
    def url(self, scena) -> str:
        return reverse("contributi:campagna_modifica", args=[scena.campagna.pk])

    def _dati(self, **altri) -> dict:
        return {
            "anno": "2027",
            "budget": "900.00",
            "tetto_per_partecipazione": "45.00",
            "data_inizio_inserimento": "2025-10-01",
            "data_fine_inserimento": "2026-09-30",
            **altri,
        }

    def test_segreteria_corregge_ma_non_l_anno(self, client, scena, url):
        client.force_login(scena.segreteria)
        dettaglio = reverse("contributi:campagna_dettaglio", args=[scena.campagna.pk])
        assert url in client.get(dettaglio).text
        pagina = client.get(url)
        assert pagina.context["form"].fields["anno"].disabled
        assert 'value="2025-10-01"' in pagina.text
        assert client.post(url, self._dati()).status_code == 302
        campagna = Campagna.objects.get()
        assert (campagna.anno, campagna.budget) == (2026, Decimal("900.00"))

    def test_date_al_contrario(self, client, scena, url):
        client.force_login(scena.segreteria)
        risposta = client.post(url, self._dati(data_fine_inserimento="2025-01-01"))
        assert risposta.status_code == 200
        assert risposta.context["form"].errors

    def test_campagna_chiusa_si_torna_indietro(self, client, scena, url):
        _in_stato(scena, StatoCampagna.CHIUSA)
        client.force_login(scena.segreteria)
        assert "non si possono più cambiare" in client.get(url, follow=True).text
        assert "non si possono più cambiare" in client.post(url, self._dati()).text
        assert Campagna.objects.get().budget == Decimal("1000.00")

    def test_altri_403(self, client, scena, url):
        for utente in (scena.cg, scena.mcz):
            client.force_login(utente)
            assert client.get(url).status_code == 403
            assert client.post(url, self._dati()).status_code == 403


def test_una_nuova_campagna_propone_il_tetto_predefinito():
    from apps.contributi.forms import CampagnaForm

    assert CampagnaForm()["tetto_per_partecipazione"].value() == Decimal("50.00")
