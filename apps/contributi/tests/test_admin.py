"""Regressione: un ModelAdmin senza readonly_fields sullo stato crasherebbe
al primo salvataggio (FSMField protected=True + ModelForm._post_clean(), che
ri-assegna ogni campo del form)."""

import datetime
from decimal import Decimal

import pytest
from django.contrib.admin.sites import AdminSite
from django.urls import reverse

from apps.accounts.models import Utente
from apps.anagrafica.models import Capo, CensimentoCapo
from apps.contributi.admin import CampagnaAdmin, PartecipazioneAdmin
from apps.contributi.models import (
    Campagna,
    ContributoPartecipazione,
    Partecipazione,
    StatoCampagna,
    TipologiaCampo,
)
from apps.organizzazione.models import Gruppo

pytestmark = pytest.mark.django_db

ANNO = 2026


def _crea_via_admin_form(model_admin, instance, dati_form):
    form_class = model_admin.get_form(request=None, obj=instance)
    form = form_class(data=dati_form, instance=instance)
    assert form.is_valid(), form.errors
    form.save()


class TestCampagnaAdminNonCrasha:
    def test_modifica_campagna_da_admin(self):
        campagna = Campagna.objects.create(
            anno=ANNO,
            budget=Decimal("1000.00"),
            data_inizio_inserimento=datetime.date(2025, 10, 1),
            data_fine_inserimento=datetime.date(2026, 9, 30),
        )
        model_admin = CampagnaAdmin(Campagna, AdminSite())

        _crea_via_admin_form(
            model_admin,
            campagna,
            {
                "anno": ANNO,
                "budget": "1200.00",
                "tetto_per_partecipazione": "50.00",
                "data_inizio_inserimento": "2025-10-01",
                "data_fine_inserimento": "2026-09-30",
                "riferimento_bonifico": "",
            },
        )

        campagna.refresh_from_db()
        assert campagna.budget == Decimal("1200.00")


class TestCampagnaChiusaInSolaLettura:
    """Come in `modifica_campagna()`: dopo la chiusura i dati non si toccano."""

    @pytest.fixture
    def pannello(self, client):
        client.force_login(
            Utente.objects.create_superuser("admin-prova", "admin@example.org", "password-di-prova")
        )
        return client

    def _campagna(self, stato):
        campagna = Campagna.objects.create(
            anno=ANNO,
            budget=Decimal("1000.00"),
            data_inizio_inserimento=datetime.date(2025, 10, 1),
            data_fine_inserimento=datetime.date(2026, 9, 30),
        )
        Campagna.objects.filter(pk=campagna.pk).update(stato=stato)
        return campagna

    def _salva(self, client, campagna):
        return client.post(
            reverse("admin:contributi_campagna_change", args=[campagna.pk]),
            {
                "anno": ANNO,
                "budget": "1200.00",
                "tetto_per_partecipazione": "50.00",
                "data_inizio_inserimento": "2025-10-01",
                "data_fine_inserimento": "2026-09-30",
                "riferimento_bonifico": "",
            },
        )

    @pytest.mark.parametrize("stato", [StatoCampagna.CHIUSA, StatoCampagna.LIQUIDATA])
    def test_non_si_modifica_ne_si_elimina(self, pannello, stato):
        campagna = self._campagna(stato)

        assert self._salva(pannello, campagna).status_code == 403
        pannello.post(
            reverse("admin:contributi_campagna_changelist"),
            {"action": "delete_selected", "_selected_action": campagna.pk, "post": "yes"},
        )

        campagna = Campagna.objects.get(pk=campagna.pk)
        assert campagna.budget == Decimal("1000.00")

    def test_si_puo_ancora_guardare(self, pannello):
        campagna = self._campagna(StatoCampagna.CHIUSA)
        url = reverse("admin:contributi_campagna_change", args=[campagna.pk])
        assert pannello.get(url).status_code == 200

    def test_prima_della_chiusura_si_modifica(self, pannello):
        campagna = self._campagna(StatoCampagna.APERTA)
        assert self._salva(pannello, campagna).status_code == 302
        assert Campagna.objects.get(pk=campagna.pk).budget == Decimal("1200.00")


class TestPartecipazioneAdminNonCrasha:
    def test_modifica_partecipazione_da_admin(self):
        gruppo = Gruppo.objects.create(codice="E0133", nome="AVELLINO 1")
        capo = Capo.objects.create(codice_socio="10001", nome="MARIO", cognome="ROSSI")
        CensimentoCapo.objects.create(capo=capo, anno_scout=ANNO, gruppo=gruppo)
        campagna = Campagna.objects.create(
            anno=ANNO,
            budget=Decimal("1000.00"),
            data_inizio_inserimento=datetime.date(2025, 10, 1),
            data_fine_inserimento=datetime.date(2026, 9, 30),
        )
        tipologia = TipologiaCampo.objects.get(codice="CFM")
        partecipazione = Partecipazione(
            campagna=campagna,
            capo=capo,
            gruppo=gruppo,
            tipologia=tipologia,
            data_inizio=datetime.date(2026, 6, 1),
            data_fine=datetime.date(2026, 6, 8),
            luogo="Base scout",
            quota_versata=Decimal("51.50"),
        )
        partecipazione.full_clean(exclude=["stato"])
        partecipazione.save()

        model_admin = PartecipazioneAdmin(Partecipazione, AdminSite())

        _crea_via_admin_form(
            model_admin,
            partecipazione,
            {
                "campagna": campagna.pk,
                "capo": capo.pk,
                "gruppo": gruppo.pk,
                "tipologia": tipologia.pk,
                "descrizione_altro": "",
                "data_inizio": "2026-06-01",
                "data_fine": "2026-06-08",
                "luogo": "Base scout modificata",
                "quota_versata": "51.50",
                "motivazione_respingimento": "",
            },
        )

        partecipazione.refresh_from_db()
        assert partecipazione.luogo == "Base scout modificata"


class TestPartecipazioneDiCampagnaChiusa:
    @pytest.fixture
    def pannello(self, client):
        client.force_login(
            Utente.objects.create_superuser("admin-prova", "admin@example.org", "password-di-prova")
        )
        return client

    @pytest.fixture
    def partecipazione(self):
        gruppo = Gruppo.objects.create(codice="E0133", nome="AVELLINO 1")
        capo = Capo.objects.create(codice_socio="10001", nome="MARIO", cognome="ROSSI")
        CensimentoCapo.objects.create(capo=capo, anno_scout=ANNO, gruppo=gruppo)
        campagna = Campagna.objects.create(
            anno=ANNO,
            budget=Decimal("1000.00"),
            data_inizio_inserimento=datetime.date(2025, 10, 1),
            data_fine_inserimento=datetime.date(2026, 9, 30),
        )
        return Partecipazione.objects.create(
            campagna=campagna,
            capo=capo,
            gruppo=gruppo,
            tipologia=TipologiaCampo.objects.get(codice="CFM"),
            data_inizio=datetime.date(2026, 6, 1),
            data_fine=datetime.date(2026, 6, 8),
            quota_versata=Decimal("51.50"),
        )

    def _dati(self, p):
        return {
            "campagna": p.campagna_id,
            "capo": p.capo_id,
            "gruppo": p.gruppo_id,
            "tipologia": p.tipologia_id,
            "data_inizio": "2026-06-01",
            "data_fine": "2026-06-08",
            "quota_versata": "99.00",
        }

    def _chiudi(self, p, stato=StatoCampagna.CHIUSA):
        Campagna.objects.filter(pk=p.campagna_id).update(stato=stato)

    def _elimina(self, client, oggetto):
        nome = oggetto._meta.model_name
        client.post(
            reverse(f"admin:contributi_{nome}_changelist"),
            {"action": "delete_selected", "_selected_action": oggetto.pk, "post": "yes"},
        )
        return client.post(
            reverse(f"admin:contributi_{nome}_delete", args=[oggetto.pk]), {"post": "yes"}
        )

    @pytest.mark.parametrize("stato", [StatoCampagna.CHIUSA, StatoCampagna.LIQUIDATA])
    def test_non_si_modifica_ne_si_elimina(self, pannello, partecipazione, stato):
        self._chiudi(partecipazione, stato)
        url = reverse("admin:contributi_partecipazione_change", args=[partecipazione.pk])

        assert pannello.get(url).status_code == 200
        assert pannello.post(url, self._dati(partecipazione)).status_code == 403
        assert self._elimina(pannello, partecipazione).status_code == 403
        partecipazione.refresh_from_db()
        assert partecipazione.quota_versata == Decimal("51.50")

    def test_non_se_ne_aggiunge_una(self, pannello, partecipazione):
        self._chiudi(partecipazione)
        dati = self._dati(partecipazione) | {"data_inizio": "2026-07-01", "data_fine": "2026-07-08"}

        risposta = pannello.post(reverse("admin:contributi_partecipazione_add"), dati)

        assert "campagna" in risposta.context["adminform"].form.errors
        assert Partecipazione.objects.count() == 1

    def test_prima_della_chiusura_si_modifica(self, pannello, partecipazione):
        url = reverse("admin:contributi_partecipazione_change", args=[partecipazione.pk])
        assert pannello.post(url, self._dati(partecipazione)).status_code == 302
        partecipazione.refresh_from_db()
        assert partecipazione.quota_versata == Decimal("99.00")

    @pytest.mark.parametrize(("simulazione", "restano"), [(False, 1), (True, 0)])
    def test_importo_definitivo_non_si_elimina(
        self, pannello, partecipazione, simulazione, restano
    ):
        contributo = ContributoPartecipazione.objects.create(
            partecipazione=partecipazione, importo=Decimal("20.00"), is_simulazione=simulazione
        )
        self._elimina(pannello, contributo)
        assert ContributoPartecipazione.objects.count() == restano
