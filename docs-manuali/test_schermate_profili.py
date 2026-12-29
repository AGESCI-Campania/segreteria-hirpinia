"""Schermate dei profili e delle pagine sull'accesso della guida (`docs-utente/`).
Stesse regole di `test_schermate.py`: persone e gruppi inventati."""

from __future__ import annotations

import datetime
import time

import pytest
from django.urls import reverse
from django.utils import timezone
from selenium.webdriver.common.by import By
from test_schermate import Fotografo, _persona, browser  # noqa: F401
from test_schermate_pattuglie import _capi, _organigramma, _richiesta, _riunione

from apps.accounts.models import Delega, Ruolo
from apps.core.models import ImpostazioniPiattaforma
from apps.organizzazione.models import AnnoAssociativo, anno_scout_corrente
from apps.pattuglie import nomine, organigramma, ruoli
from apps.pattuglie.models import AreaIncarico, IncaricoZona, Organo

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

GUIDA = "../docs-utente"


def test_schermate_profili(live_server, browser, settings, monkeypatch):  # noqa: F811
    settings.EMAIL_IN_THREAD = False
    settings.SITE_URL = live_server.url
    impostazioni = ImpostazioniPiattaforma.corrente()
    impostazioni.modulo_pattuglie_attivo = True
    impostazioni.save()
    oggi = timezone.localdate()
    monkeypatch.setattr(
        "apps.pattuglie.composizione._ingressi_convenzionali",
        lambda: dict.fromkeys(["E9101", "E9102", "E9103"], oggi - datetime.timedelta(days=90)),
    )
    segreteria = _persona(
        "segreteria", "segreteria@example.org", "Segreteria", "di Zona", Ruolo.Tipo.SEGRETERIA
    )
    capi = _capi()
    _organigramma(segreteria, capi)
    anno = anno_scout_corrente()
    comuni = {"anno_scout": anno, "diarchia": False}
    for cognome, incarico in (
        (
            "Ferri",
            IncaricoZona(
                nome="Incaricato al Settore Nautico",
                area=AreaIncarico.SETTORI,
                ruolo_tipo="ISZ",
                ruolo_settore="Nautico",
                **comuni,
            ),
        ),
        (
            "Greco",
            IncaricoZona(
                nome="Tirocini e campi di formazione",
                area=AreaIncarico.DELEGHE,
                gestisce_foca=True,
                pattuglia="MANUALE",
                **comuni,
            ),
        ),
    ):
        salvato = organigramma.salva_incarico(_richiesta(segreteria), incarico)
        nomine.nomina(
            _richiesta(segreteria),
            incarico=salvato,
            capo=capi[cognome],
            posto=salvato.posti[0],
            data_inizio=oggi - datetime.timedelta(days=80),
            data_fine=AnnoAssociativo(anno=anno).data_fine,
        )
    eg = Organo.objects.get(branca="EG")
    _riunione(segreteria, eg, -14, assenti=("Russo",))
    _riunione(segreteria, eg, 20, "Verso San Giorgio")

    foto = Fotografo(browser, live_server.url)

    def scatta(cartella, nome, percorso="/"):
        foto.apri(percorso)
        time.sleep(0.6)  # il menu finisce di aprirsi
        foto.scatta(f"{GUIDA}/{cartella}", nome)
        fuori = browser.execute_script(
            "return document.documentElement.scrollWidth - window.innerWidth"
        )
        assert fuori <= 0, f"{nome}: la pagina esce dallo schermo di {fuori}px"

    def account(cognome):
        """L'account di un capo, con i ruoli delle sue nomine."""
        capo = capi[cognome]
        utente = _persona(cognome.lower(), capo.email, capo.nome, capo.cognome)
        capo.utente = utente
        capo.save()
        ruoli.allinea_ruoli(capo)
        return utente

    scatta("accesso", "accesso", reverse("account_login"))
    scatta("accesso", "attivazione", reverse("accounts:attiva"))

    rdz = _persona("rdz", "rdz@example.org", "Laura", "Mancini", Ruolo.Tipo.RDZ)
    foto.accedi(rdz)
    scatta("profili", "home-rdz")

    gruppo = _persona("gruppo", "borgo1@campania.agesci.it", "Borgo", "Esempio 1")
    ruolo = Ruolo.objects.create(utente=gruppo, tipo=Ruolo.Tipo.CG, gruppo_id="E9101")
    Delega.objects.create(
        delegante=gruppo,
        delegato=segreteria,
        ruolo=ruolo,
        attiva=True,
        data_fine=oggi + datetime.timedelta(days=60),
    )
    foto.accedi(gruppo)
    scatta("profili", "home-capogruppo")
    scatta("accesso", "deleghe", reverse("accounts:deleghe_lista"))

    comitato = account("Giordano")
    Ruolo.objects.create(utente=comitato, tipo=Ruolo.Tipo.CG, gruppo_id="E9102")
    foto.accedi(comitato)
    scatta("profili", "home-comitato")
    foto.apri("/")
    browser.execute_script("document.getElementById('ag-cookie-banner')?.remove()")
    browser.find_element(By.CSS_SELECTOR, ".ag-sidebar__user-toggle").click()
    time.sleep(0.6)
    assert browser.find_element(By.CSS_SELECTOR, ".ag-sidebar__user .menu").is_displayed()
    foto.scatta(f"{GUIDA}/accesso", "menu-account", intera=False)

    foto.accedi(account("Ferri"))
    scatta("profili", "home-settore")
    foto.accedi(account("Greco"))
    scatta("profili", "home-foca")
    foto.accedi(account("Costa"))
    scatta("profili", "pattuglia-branca", reverse("pattuglie:organo", args=[eg.pk]))
