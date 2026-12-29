"""Schermate delle pagine «Contributo Fo.Ca.» della guida (campagne, valutazione,
chiusura e pagamento). Stesso impianto di `test_schermate.py`: persone, gruppi e
IBAN inventati, database usa e getta. Lo scenario è l'esempio numerico della
pagina «Chiudere e pagare», verificato con la funzione di calcolo."""

from __future__ import annotations

import datetime
import time
from decimal import Decimal

import pytest
from allauth.mfa.models import Authenticator
from django.urls import reverse
from django.utils import timezone
from selenium.webdriver.common.by import By
from test_schermate import Fotografo, _persona, browser  # noqa: F401

from apps.accounts.models import Ruolo
from apps.anagrafica.models import Capo, CensimentoCapo
from apps.contributi import campagne, inserimento, valutazione
from apps.contributi.calcolo import calcola_importi
from apps.contributi.models import TipologiaCampo
from apps.organizzazione.models import Gruppo, anno_scout_corrente

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)
GUIDA = "../docs-utente/contributo"

IBAN = "IT60X0542811101000000123456"
GRUPPI = [("E9101", "BORGO ESEMPIO 1"), ("E9102", "VALLE ESEMPIO 2"), ("E9103", "COLLE ESEMPIO 1")]
# cognome, nome, gruppo, tipologia, quota versata
RICHIESTE = [
    ("Rossi", "Marco", 0, "CFM", "51.50"),
    ("Bianchi", "Giulia", 0, "CFA", "51.50"),
    ("Esposito", "Luca", 0, "CCG", "20.00"),
    ("Russo", "Chiara", 1, "CFM", "51.50"),
    ("Romano", "Paolo", 1, "ALTRO", "45.00"),
    ("Colombo", "Sara", 2, "ALTRO", "60.00"),
    ("Ricci", "Andrea", 2, "ALTRO", "35.00"),
]


def _scenario():
    """Una campagna aperta con sette partecipazioni, create dal service layer."""
    anno = anno_scout_corrente()
    oggi = timezone.localdate()
    segreteria = _persona(
        "segreteria", "segreteria@example.org", "Ufficio", "Segreteria", Ruolo.Tipo.SEGRETERIA
    )
    comitato = _persona("comitato", "comitato@example.org", "Elena", "Marino", Ruolo.Tipo.MCZ)
    gruppi = [Gruppo.objects.create(codice=c, nome=n) for c, n in GRUPPI]
    gruppi[0].iban, gruppi[0].intestazione_conto = IBAN, "Gruppo di esempio 1"
    gruppi[0].save()
    capogruppo = _persona("capogruppo", "capogruppo@example.org", "Davide", "Greco")
    Ruolo.objects.create(utente=capogruppo, tipo=Ruolo.Tipo.CG, gruppo=gruppi[2])
    Authenticator.objects.create(user=capogruppo, type=Authenticator.Type.TOTP, data={})

    campagna = campagne.apri_campagna(
        utente=segreteria,
        anno=anno,
        budget=Decimal("200.00"),
        tetto_per_partecipazione=Decimal("50.00"),
        data_inizio_inserimento=oggi - datetime.timedelta(days=30),
        data_fine_inserimento=oggi + datetime.timedelta(days=60),
    )
    partecipazioni = {}
    for i, (cognome, nome, g, tipologia, quota) in enumerate(RICHIESTE):
        capo = Capo.objects.create(codice_socio=str(900001 + i), nome=nome, cognome=cognome)
        CensimentoCapo.objects.create(capo=capo, anno_scout=anno, gruppo=gruppi[g])
        partecipazioni[cognome] = inserimento.inserisci_partecipazione_manuale(
            utente=segreteria,
            campagna=campagna,
            codice_socio=capo.codice_socio,
            tipologia=TipologiaCampo.objects.get(codice=tipologia),
            descrizione_altro="Campo per formatori" if tipologia == "ALTRO" else "",
            data_inizio=datetime.date(anno - 1, 11, 7),
            data_fine=datetime.date(anno - 1, 11, 9),
            luogo="Base di esempio",
            quota_versata=Decimal(quota),
        )
    return segreteria, comitato, capogruppo, gruppi, campagna, partecipazioni


def test_schermate_contributo(live_server, browser):  # noqa: F811
    segreteria, comitato, capogruppo, gruppi, campagna, p = _scenario()
    foto = Fotografo(browser, live_server.url)

    def apri(nome_url, *args):
        foto.apri(reverse(f"contributi:{nome_url}", args=args))
        time.sleep(0.6)

    def scatta(nome):
        foto.scatta(GUIDA, nome)
        assert browser.execute_script(
            "return document.documentElement.scrollWidth <= window.innerWidth"
        ), nome
        # Neanche le tabelle devono scorrere di lato.
        assert browser.execute_script(
            "return [...document.querySelectorAll('.table-responsive')]"
            ".every(e => e.scrollWidth <= e.clientWidth + 1)"
        ), nome

    def scrivi(id_campo, valore):
        browser.execute_script(
            "document.getElementById(arguments[0]).value=arguments[1]", id_campo, valore
        )

    foto.accedi(segreteria)
    apri("campagna_crea")
    anno = campagna.anno
    for id_campo, valore in (
        ("id_anno", str(anno + 1)),
        ("id_budget", "3000.00"),
        ("id_data_inizio_inserimento", f"{anno}-10-01"),
        ("id_data_fine_inserimento", f"{anno + 1}-09-15"),
    ):
        scrivi(id_campo, valore)
    scatta("nuova-campagna")
    apri("campagna_dettaglio", campagna.pk)
    scatta("campagna-aperta")
    apri("campagna_riepilogo_gruppi", campagna.pk)
    scatta("riepilogo-gruppi")

    campagne.avvia_valutazione(utente=segreteria, campagna=campagna)
    foto.accedi(comitato)
    apri("campagna_dettaglio", campagna.pk)
    scatta("da-valutare")
    apri("partecipazione_respingi", campagna.pk, p["Ricci"].pk)
    browser.find_element(By.ID, "id_motivazione").send_keys(
        "Il campo non rientra fra quelli di formazione capi."
    )
    scatta("respingi")

    for cognome, azione in (("Ricci", "respingi"), ("Colombo", "documenti")):
        partecipazione = type(p[cognome]).objects.get(pk=p[cognome].pk)
        if azione == "respingi":
            valutazione.respingi_partecipazione(
                utente=comitato,
                partecipazione=partecipazione,
                motivazione="Il campo non rientra fra quelli di formazione capi.",
            )
        else:
            valutazione.richiedi_documenti(
                utente=comitato,
                partecipazione=partecipazione,
                motivo="Manca l'attestato di partecipazione al campo.",
            )

    foto.accedi(capogruppo)
    apri("campagna_dettaglio", campagna.pk)
    scatta("vista-gruppo")
    apri("partecipazione_allegato_carica", campagna.pk, p["Colombo"].pk)
    scatta("carica-allegato")

    for cognome in ("Romano", "Colombo"):
        valutazione.approva_partecipazione(
            utente=comitato, partecipazione=type(p[cognome]).objects.get(pk=p[cognome].pk)
        )

    # L'esempio numerico della pagina, con la funzione di calcolo vera.
    risultato = calcola_importi(campagna)
    assert risultato.n == 6
    assert sorted(risultato.importi.values()) == [Decimal("20.00")] + [Decimal("33.33")] * 5
    assert risultato.residuo == Decimal("13.35")
    # Secondo caso della pagina: con 600 € decide il tetto (campagna non salvata).
    campagna.budget = Decimal("600.00")
    assert calcola_importi(campagna).residuo == Decimal("335.00")
    campagna.budget = Decimal("200.00")

    foto.accedi(segreteria)
    apri("campagna_dettaglio", campagna.pk)
    browser.find_element(By.XPATH, "//button[normalize-space()='Simula calcolo']").click()
    time.sleep(0.6)
    scatta("simulazione")

    # Senza IBAN la chiusura si ferma.
    browser.find_element(By.XPATH, "//button[normalize-space()='Chiudi campagna']").click()
    time.sleep(0.6)
    browser.find_element(By.CSS_SELECTOR, "dialog[open] .btn-solid").click()
    time.sleep(0.8)
    assert "IBAN mancante" in browser.page_source
    scatta("chiusura-bloccata")

    for gruppo in gruppi[1:]:
        gruppo.iban, gruppo.intestazione_conto = IBAN, f"Gruppo di esempio {gruppo.codice[-1]}"
        gruppo.save()
    browser.find_element(By.XPATH, "//button[normalize-space()='Chiudi campagna']").click()
    time.sleep(0.6)
    browser.find_element(By.CSS_SELECTOR, "dialog[open] .btn-solid").click()
    time.sleep(0.8)
    scatta("campagna-chiusa")
    apri("campagna_bonifici", campagna.pk)
    scatta("bonifici")
    apri("campagna_liquida", campagna.pk)
    scrivi("id_data_liquidazione", f"{anno}-09-25")
    browser.find_element(By.ID, "id_riferimento_bonifico").send_keys("Distinta di esempio 42")
    scatta("liquida")


def test_schermate_capogruppo(live_server, browser):  # noqa: F811
    """Le pagine del capogruppo: IBAN del gruppo e inserimento di una partecipazione."""
    *_, capogruppo, gruppi, campagna, _p = _scenario()
    gruppo = gruppi[2]
    capo = Capo.objects.create(codice_socio="900020", nome="Elena", cognome="Marino")
    CensimentoCapo.objects.create(capo=capo, anno_scout=campagna.anno, gruppo=gruppo)
    foto = Fotografo(browser, live_server.url)
    pagina = "../docs-utente/capogruppo"

    def scrivi(id_campo, valore):
        browser.execute_script(
            "const c=document.getElementById(arguments[0]); c.value=arguments[1];"
            "c.dispatchEvent(new Event('change', {bubbles: true}))",
            id_campo,
            valore,
        )

    def invia(testo):
        foto.driver.execute_script("document.getElementById('ag-cookie-banner')?.remove()")
        bottone = browser.find_element(By.XPATH, f"//main//button[normalize-space()='{testo}']")
        browser.execute_script("arguments[0].click()", bottone)
        time.sleep(1)

    foto.accedi(capogruppo)
    foto.apri("/")
    foto.scatta(pagina, "home")
    foto.apri(reverse("organizzazione:gruppo_gestione", args=[gruppo.pk]))
    foto.scatta(pagina, "gestione-gruppo-vuoto")
    scrivi("id_iban", IBAN)
    scrivi("id_intestazione_conto", "Gruppo di esempio")
    foto.scatta(pagina, "gestione-gruppo-compilato")
    invia("Salva")
    assert "Dati del gruppo aggiornati" in browser.page_source
    foto.scatta(pagina, "gestione-gruppo-salvato")

    foto.apri(reverse("contributi:campagna_dettaglio", args=[campagna.pk]))
    foto.scatta(pagina, "campagna-dettaglio")
    foto.apri(reverse("contributi:partecipazione_inserisci", args=[campagna.pk]))
    ricerca = browser.find_element(
        By.CSS_SELECTOR, "main input[type=search], main input[type=text]"
    )
    ricerca.send_keys("Mari")
    time.sleep(1.2)
    browser.find_element(By.XPATH, "//main//*[contains(text(),'Marino')]").click()
    cfm = TipologiaCampo.objects.get(codice="CFM")
    for id_campo, valore in (
        ("id_tipologia", str(cfm.pk)),
        ("id_data_inizio", f"{campagna.anno - 1}-11-07"),
        ("id_data_fine", f"{campagna.anno - 1}-11-09"),
        ("id_luogo", "Base di esempio"),
        ("id_quota_versata", "51.50"),
    ):
        scrivi(id_campo, valore)
    foto.scatta(pagina, "inserisci-partecipazione-compilato")
    invia("Inserisci")
    assert "Marino" in browser.page_source and "/inserisci" not in browser.current_url
    foto.scatta(pagina, "partecipazione-inserita")
