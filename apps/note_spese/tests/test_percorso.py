"""Percorso in alto: da ogni pagina di una nota o di una campagna si torna al passo precedente."""

from __future__ import annotations

import pytest
from django.test import RequestFactory
from django.urls import resolve, reverse

from apps.accounts.models import Ruolo, Utente
from apps.core.context_processors import breadcrumb

pytestmark = pytest.mark.django_db


@pytest.fixture
def segreteria():
    utente = Utente.objects.create(email="segreteria@campania.agesci.it")
    Ruolo.objects.create(utente=utente, tipo=Ruolo.Tipo.SEGRETERIA)
    return utente


def _percorso(utente, nome, *args):
    richiesta = RequestFactory().get(reverse(nome, args=args))
    richiesta.user = utente
    richiesta.resolver_match = resolve(richiesta.path)
    return breadcrumb(richiesta)


@pytest.mark.parametrize(
    ("nome", "args", "indietro"),
    [
        ("note_spese:nota_dettaglio", [7], ("note_spese:nota_lista", [])),
        ("note_spese:nota_crea", [], ("note_spese:nota_lista", [])),
        ("note_spese:riga_crea", [7], ("note_spese:nota_dettaglio", [7])),
        ("note_spese:nota_richiedi_conferma", [7], ("note_spese:nota_dettaglio", [7])),
        ("note_spese:riga_duplica", [7, 9], ("note_spese:nota_dettaglio", [7])),
        ("note_spese:allegato_carica", [7, 9], ("note_spese:nota_dettaglio", [7])),
        (
            "contributi:importazione_partecipazioni_dettaglio",
            [7],
            ("contributi:campagna_lista", []),
        ),
        ("note_spese:evento_modifica", [7], ("note_spese:evento_lista", [])),
        ("contributi:campagna_dettaglio", [7], ("contributi:campagna_lista", [])),
        ("contributi:campagna_riepilogo_gruppi", [7], ("contributi:campagna_dettaglio", [7])),
        ("contributi:partecipazione_inserisci", [7], ("contributi:campagna_dettaglio", [7])),
    ],
)
def test_si_torna_al_passo_precedente(segreteria, nome, args, indietro):
    percorso = _percorso(segreteria, nome, *args)
    assert percorso["breadcrumb_indietro"]["url"] == reverse(indietro[0], args=indietro[1])
    assert "url" not in percorso["breadcrumb_items"][-1]


def test_un_capo_non_ha_il_link_all_elenco_degli_eventi():
    capo = Utente.objects.create(email="capo@example.it")
    percorso = _percorso(capo, "note_spese:evento_crea")
    assert percorso["breadcrumb_indietro"]["url"] == reverse("note_spese:panoramica")
