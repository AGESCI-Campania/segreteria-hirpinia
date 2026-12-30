"""Conteggi dei resoconti di importazione: etichette in italiano."""

import inspect
import re

from apps.anagrafica import importazione, importazione_autorizzazioni
from apps.anagrafica.conteggi import ETICHETTE, conteggi_leggibili, etichetta
from apps.contributi import importazione_partecipazioni


def _chiavi_prodotte() -> set[str]:
    """Le chiavi scritte dai due import, lette dal codice: il dizionario iniziale
    e ogni `conteggi[...]`, compresa la scelta fra due chiavi."""
    chiavi: set[str] = set()
    for funzione in (
        importazione_partecipazioni.applica_piano_partecipazioni,
        importazione.applica_piano,
        importazione_autorizzazioni.applica_piano_autorizzazioni,
    ):
        sorgente = inspect.getsource(funzione)
        iniziale = re.search(r"conteggi = \{(.*?)\}", sorgente, re.S)
        assert iniziale
        chiavi |= set(re.findall(r'"(\w+)":', iniziale.group(1)))
        for indice in re.findall(r"conteggi\[([^\]]+)\]", sorgente):
            chiavi |= set(re.findall(r'"(\w+)"', indice))
    return chiavi


def test_ogni_chiave_degli_import_ha_un_etichetta():
    chiavi = _chiavi_prodotte()
    assert {"capi_nel_file", "censimenti_creati", "censimenti_aggiornati", "pdf_caricati"} <= chiavi
    assert chiavi - set(ETICHETTE) == set()


def test_chiave_sconosciuta():
    assert etichetta("righe_non_lette") == "Righe non lette"


def test_ordine_fisso_e_sconosciute_in_fondo():
    conteggi = {"avvisi": 1, "zeta_nuova": 2, "capi_nel_file": 3, "capi_creati": 4}
    assert conteggi_leggibili(conteggi) == [
        ("Capi nel file", 3),
        ("Capi nuovi", 4),
        ("Avvisi", 1),
        ("Zeta nuova", 2),
    ]
