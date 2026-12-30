"""Schermate delle pagine «Anagrafica» e «Tirocinanti» della guida
(docs-utente/anagrafica/, docs-utente/formazione/). Stesso impianto di
`test_schermate.py`: persone e gruppi inventati, database usa e getta.

I due caricamenti passano dalle pagine vere. La ricerca soci è un CSV inventato;
dei PDF di autorizzazione si simula solo la lettura, perché non esiste un
modo di generarne di finti che il parser riconosca."""

from __future__ import annotations

import datetime
import time

import pytest
from django.test import Client
from django.urls import reverse
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions
from selenium.webdriver.support.ui import Select, WebDriverWait
from test_schermate import Fotografo, _persona, browser  # noqa: F401

from apps.accounts.models import Ruolo
from apps.anagrafica import importazione_autorizzazioni, tirocinio
from apps.anagrafica.models import (
    BrancaUnita,
    Capo,
    CensimentoCapo,
    EsportazioneAnagrafica,
    FunzioneIncarico,
    IncaricoUnita,
    OrigineIncarico,
)
from apps.anagrafica.parser.autorizzazioni import ParseResult
from apps.organizzazione.models import Gruppo, StatoGruppoAnno, anno_scout_corrente

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)
ANAGRAFICA = "../docs-utente/anagrafica"
FORMAZIONE = "../docs-utente/formazione"

GRUPPI = {"E9101": "BORGO ESEMPIO 1", "E9102": "VALLE ESEMPIO 2", "E9103": "COLLE ESEMPIO 1"}

# codice socio -> cognome, nome, sesso
PERSONE = {
    "900001": ("Rossi", "Marco", "M"),
    "900002": ("Bianchi", "Giulia", "F"),
    "900003": ("Esposito", "Luca", "M"),
    "900004": ("Russo", "Chiara", "F"),
    "900005": ("Romano", "Paolo", "M"),
    "900006": ("Colombo", "Sara", "F"),
    "900007": ("Ricci", "Andrea", "M"),
    "900008": ("Marino", "Elena", "F"),
    "900009": ("Greco", "Davide", "M"),
    "900010": ("Conti", "Anna", "F"),
    "900011": ("Ferri", "Nicola", "M"),
}
# codice socio -> gruppo, livello, ingresso in Co.Ca. (anni fa) nella ricerca soci di quest'anno
NEL_FILE = {
    "900001": ("E9101", 5, 8),
    "900002": ("E9101", 5, 6),
    "900003": ("E9102", 4, 5),  # trasferito da E9101
    "900004": ("E9101", 1, 0),
    "900005": ("E9101", 1, 3),
    "900006": ("E9102", 5, 7),
    "900007": ("E9102", 1, 0),
    "900008": ("E9102", 1, 2),
    "900009": ("E9101", 3, 4),
    "900011": ("E9102", 1, 0),  # nuovo
}

COLONNE = (
    "ANNO SCOUT,CODICE SOCIO,NOME,COGNOME,SESSO,DATA NASCITA,COMUNE NASCITA,CODICE FISCALE,"
    "NAZIONALITA,INDIRIZZO,CIVICO,COMUNE RESIDENZA,PROVINCIA RESIDENZA,CAP,EMAIL,CELLULARE,"
    "PROFESSIONE,LIVELLO FOCA,INGRESSO COCA,COMUNITA SOCIO,STATUS SOCIO,GRUPPO,ORDINALE,"
    "EMAIL GRUPPO,INDIRIZZO GRUPPO,CIVICO GRUPPO,CAP GRUPPO,RESIDENZA GRUPPO,"
    "PROVINCIA GRUPPO,TELEFONO GRUPPO,CODICE FISCALE GRUPPO,PARROCCHIA GRUPPO,DIOCESI GRUPPO,"
    "DENOM. SOCIALE GRUPPO"
)


def _email_gruppo(codice: str) -> str:
    return GRUPPI[codice].lower().replace(" ", "") + "@example.org"


def _ricerca_soci() -> str:
    anno = anno_scout_corrente()
    righe = ["sep=,", COLONNE]
    for socio, (gruppo, livello, anni) in NEL_FILE.items():
        cognome, nome, sesso = PERSONE[socio]
        email = f"{nome}.{cognome}@example.org".lower()
        stato = "IN SOSPESO" if socio == "900009" else "RINNOVO ADESIONE"
        valori = [anno, socio, nome.upper(), cognome.upper(), sesso, None, "AVELLINO", ""]
        valori += ["ITALIA", "VIA ESEMPIO", "1", "AVELLINO", "AV", "83100", email, ""]
        valori += ["", livello, anno - anni, "", stato, GRUPPI[gruppo], gruppo]
        valori += [_email_gruppo(gruppo), "VIA DEL GRUPPO", "2", "83100", "AVELLINO", "AV"]
        valori += ["", "", "", "", ""]
        # La data è l'unico campo senza `="…"`; la virgola finale c'è anche nel file vero.
        righe.append(",".join("01/01/1990" if v is None else f'="{v}"' for v in valori) + ",")
    return "\n".join(righe) + "\n"


def _prima() -> None:
    """La situazione dell'anno scorso, da cui parte la ricerca soci nuova."""
    anno = anno_scout_corrente()
    for codice, nome in GRUPPI.items():
        Gruppo.objects.create(codice=codice, nome=nome, email_istituzionale=_email_gruppo(codice))
    for socio, (cognome, nome, sesso) in PERSONE.items():
        if socio == "900011":
            continue
        capo = Capo.objects.create(codice_socio=socio, nome=nome, cognome=cognome, sesso=sesso)
        gruppo = "E9101" if socio in {"900003", "900010"} else NEL_FILE[socio][0]
        CensimentoCapo.objects.create(
            capo=capo, anno_scout=anno - 1, gruppo_id=gruppo, ingresso_coca=str(anno - 5)
        )
    uscente = Capo.objects.get(pk="900010")
    uscente.utente = _persona("anna", "anna.conti@example.org", "Anna", "Conti")
    uscente.save()
    StatoGruppoAnno.objects.create(
        gruppo_id="E9103", anno_scout=anno - 1, attivo=False, motivo="Comunità Capi sciolta"
    )


# codice socio, nome nel PDF, sesso, livello, unità, funzione
AUTORIZZAZIONI = {
    "E9101": [
        ("900001", "ROSSI MARCO", "M", 5, "G1 COMUNITA CAPI", "CAPO GRUPPO"),
        ("900002", "BIANCHI GIULIA", "F", 5, "G1 COMUNITA CAPI", "CAPO GRUPPO"),
        ("900004", "RUSSO CHIARA", "F", 1, "E1 REPARTO ESEMPIO", "AIUTO CAPO UNITÀ"),
        ("900009", "GRECO DAVIDE", "M", 3, "E1 REPARTO ESEMPIO", "CAPO UNITÀ"),
        ("900012", "VERDI PAOLA", "F", 1, "L1 BRANCO ESEMPIO", "AIUTO CAPO UNITÀ"),
    ],
    "E9102": [
        ("900003", "ESPOSITO LUCA", "M", 4, "R1 CLAN ESEMPIO", "CAPO UNITÀ"),
        ("900006", "COLOMBO SARA", "F", 5, "G1 COMUNITA CAPI", "CAPO GRUPPO"),
        ("900007", "RICCI ANDREA", "M", 1, "L1 CERCHIO ESEMPIO", "AIUTO CAPO UNITÀ"),
        ("900011", "FERRI NICOLA", "M", 1, "E1 REPARTO ESEMPIO", "AIUTO CAPO UNITÀ"),
    ],
}
BRANCHE = {"G": "Adulti", "E": "E/G", "L": "L/C", "R": "R/S"}


def _leggi_finto(sorgente) -> ParseResult:
    gruppo = sorgente.read().decode().split()[-1]
    anno = anno_scout_corrente()
    records = [
        {
            "codice_socio": socio,
            "nome": nome,
            "genere": sesso,
            "livello_foca": livello,
            "ingresso_coca": "",
            "unita": unita,
            "branca": BRANCHE[unita[0]],
            "genere_unita": "MISTA",
            "funzione": funzione,
            "anno": anno,
        }
        for socio, nome, sesso, livello, unita, funzione in AUTORIZZAZIONI[gruppo]
    ]
    return ParseResult(
        datetime.datetime(anno - 1, 11, 20), anno, GRUPPI[gruppo], gruppo, records=records
    )


def test_schermate_anagrafica(live_server, browser, settings, tmp_path, monkeypatch):  # noqa: F811
    settings.MEDIA_ROOT = tmp_path
    monkeypatch.setattr(importazione_autorizzazioni, "parse_pdf", _leggi_finto)
    anno = anno_scout_corrente()
    segreteria = _persona(
        "segreteria", "segreteria@example.org", "Segreteria", "di Zona", "SEGRETERIA"
    )
    _prima()
    foto = Fotografo(browser, live_server.url)
    attesa = WebDriverWait(browser, 10)

    def scatta(nome, vista=None, args=(), query="", cartella=ANAGRAFICA, **kwargs):
        if vista:
            foto.apri(reverse(vista, args=args) + query)
        time.sleep(0.6)  # il menu finisce di aprirsi
        foto.scatta(cartella, nome, **kwargs)
        larghezza = browser.execute_script(
            "return document.documentElement.scrollWidth - window.innerWidth"
        )
        assert larghezza <= 0, f"{nome}: la pagina esce dallo schermo di {larghezza}px"

    def carica(vista, *percorsi):
        foto.apri(reverse(vista))
        browser.find_element(By.ID, "id_file").send_keys("\n".join(str(p) for p in percorsi))
        browser.find_element(By.CSS_SELECTOR, "#id_file ~ button, form button").click()
        attesa.until(expected_conditions.presence_of_element_located((By.ID, "form-conferma")))

    def conferma():
        bottone = browser.find_element(By.CSS_SELECTOR, "#form-conferma button")
        browser.execute_script("arguments[0].click()", bottone)
        attesa.until(expected_conditions.url_matches(r"/\d+/$"))

    foto.accedi(segreteria)

    # Ricerca soci.
    scatta("ricerca-soci-carica", "anagrafica:importazione_anteprima")
    csv = tmp_path / "ricercasoci.csv"
    csv.write_text(_ricerca_soci(), encoding="utf-8-sig")
    carica("anagrafica:importazione_anteprima", csv)
    scatta("ricerca-soci-anteprima")
    conferma()
    scatta("ricerca-soci-report")
    scatta("archivio", "anagrafica:archivio")

    # Autorizzazioni, con un incarico assegnato a mano che verrà sostituito.
    IncaricoUnita.objects.create(
        capo_id="900009",
        anno_scout=anno,
        gruppo_servizio_id="E9101",
        codice_unita="E1",
        nome_unita="REPARTO ESEMPIO",
        branca=BrancaUnita.EG,
        funzione=FunzioneIncarico.AIUTO_CAPO_UNITA,
        origine=OrigineIncarico.MANUALE,
    )
    pdf = []
    for gruppo in AUTORIZZAZIONI:
        file = tmp_path / f"autorizzazione-{gruppo}.pdf"
        file.write_text(f"PDF finto {gruppo}")
        pdf.append(file)
    scatta("autorizzazioni-carica", "anagrafica:importazione_autorizzazioni_anteprima")
    carica("anagrafica:importazione_autorizzazioni_anteprima", *pdf)
    scatta("autorizzazioni-anteprima")
    conferma()
    scatta("autorizzazioni-report")
    scatta("importazioni", "anagrafica:importazione_cruscotto")

    # Chi presta servizio fuori dalla Zona.
    foto.apri(reverse("anagrafica:incarico_esterno", args=["900008"]))
    browser.find_element(By.ID, "id_gruppo").send_keys("Esempio 5")
    browser.find_element(By.ID, "id_zona_regione").send_keys("Zona Esempio")
    Select(browser.find_element(By.ID, "id_funzione")).select_by_value("AIUTO_CAPO_UNITA")
    Select(browser.find_element(By.ID, "id_branca")).select_by_value("LC")
    scatta("incarico-esterno")
    bottone = browser.find_element(By.CSS_SELECTOR, "main form button.btn-solid")
    browser.execute_script("arguments[0].click()", bottone)
    attesa.until(expected_conditions.url_contains("senza-incarichi"))
    scatta("senza-incarichi", "anagrafica:senza_incarichi")

    # Incarico a mano, dalla persona senza incarichi.
    foto.apri(reverse("anagrafica:assegna_incarico"))
    browser.find_element(By.ID, "ricerca-socio").send_keys("Romano")
    voce = (By.CSS_SELECTOR, "#ricerca-socio-risultati li")
    attesa.until(expected_conditions.element_to_be_clickable(voce)).click()
    Select(browser.find_element(By.ID, "id_gruppo_servizio")).select_by_value("E9101")
    browser.find_element(By.ID, "id_codice_unita").send_keys("E1")
    browser.find_element(By.ID, "id_nome_unita").send_keys("REPARTO ESEMPIO")
    Select(browser.find_element(By.ID, "id_funzione")).select_by_value("AIUTO_CAPO_UNITA")
    Select(browser.find_element(By.ID, "id_branca")).select_by_value("EG")
    scatta("assegna-incarico")
    bottone = browser.find_element(By.CSS_SELECTOR, "#form-assegna-incarico button[type=submit]")
    browser.execute_script("arguments[0].click()", bottone)
    attesa.until(expected_conditions.url_contains("/capi/900005/"))
    scatta("incarichi-persona")

    # Visualizzare ed esportare.
    query = (
        f"?anno_scout={anno}&gruppo=E9101&raggruppamento=NESSUNO&profilo_colonne=MINIMO&formato="
    )
    scatta("visualizza", "anagrafica:esportazione", query=query)
    foto.apri(reverse("anagrafica:ricerca_capo") + "?codice_socio=900006")
    scatta("cerca-capo")
    admin = _persona("admin", "admin@example.org", "Ada", "Amministratrice", Ruolo.Tipo.ADMIN)
    admin.authenticator_set.update(type="webauthn")
    # Un'esportazione vera, perché il registro mostri quello che scrive la pagina.
    client = Client()
    client.force_login(segreteria)
    client.post(
        reverse("anagrafica:esportazione"),
        {
            "anno_scout": anno,
            "gruppo": "E9101",
            "raggruppamento": "NESSUNO",
            "profilo_colonne": "MINIMO",
            "formato": "xlsx",
        },
    )
    assert EsportazioneAnagrafica.objects.count() == 1
    foto.accedi(admin)
    scatta("registro", "anagrafica:esportazione_lista")
    foto.accedi(segreteria)

    # Gruppi.
    scatta("gruppi", "organizzazione:gruppo_lista")
    scatta("gruppo-scheda", "organizzazione:gruppo_gestione", ["E9101"])
    scatta("gruppo-incarichi", "anagrafica:gruppo_incarichi", ["E9101"])
    scatta("gruppo-nuovo", "organizzazione:gruppo_crea")
    scatta("gruppo-disattiva", "organizzazione:gruppo_disattiva", ["E9102"])
    scatta("gruppo-riattiva", "organizzazione:gruppo_riattiva", ["E9103"])

    # Tirocinanti.
    # Un capo nuovo entrato quest'anno, secondo l'autorizzazione.
    nuovo = Capo.objects.create(codice_socio="900013", nome="IRENE", cognome="GALLO", sesso="F")
    CensimentoCapo.objects.create(
        capo=nuovo,
        anno_scout=anno,
        gruppo_id="E9102",
        livello_foca=1,
        ingresso_coca=str(anno),
        provvisorio=True,
    )
    IncaricoUnita.objects.create(
        capo=nuovo,
        anno_scout=anno,
        gruppo_servizio_id="E9102",
        codice_unita="R1",
        nome_unita="CLAN ESEMPIO",
        branca=BrancaUnita.RS,
        funzione=FunzioneIncarico.AIUTO_CAPO_UNITA,
        origine=OrigineIncarico.IMPORT,
    )
    tirocinio.segna_completato(segreteria, "900007", datetime.date.today())
    scatta("tirocinanti", "anagrafica:tirocinanti", cartella=FORMAZIONE)
