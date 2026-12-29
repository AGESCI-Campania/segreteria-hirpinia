"""Schermate del manuale di Pattuglie e Consiglio di Zona (D-72) e della pagina
«Pattuglie e Consiglio» della guida dei capigruppo. Stesso impianto di
`test_schermate.py`: persone e gruppi inventati, database usa e getta."""

from __future__ import annotations

import datetime
import time
from types import SimpleNamespace

import pytest
from django.urls import reverse
from django.utils import timezone
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support import expected_conditions
from selenium.webdriver.support.ui import Select, WebDriverWait
from test_schermate import TELEFONO, Fotografo, _apri_riquadro, _persona, browser  # noqa: F401

from apps.accounts.models import Ruolo
from apps.anagrafica.models import (
    BrancaUnita,
    Capo,
    CensimentoCapo,
    FunzioneIncarico,
    IncaricoUnita,
    OrigineIncarico,
)
from apps.core.models import ImpostazioniPiattaforma
from apps.organizzazione.models import AnnoAssociativo, Gruppo, anno_scout_corrente
from apps.pattuglie import (
    avvisi_email,
    composizione,
    google_gruppi,
    mailing_list,
    nomine,
    organigramma,
    persone,
    presenze,
    riunioni,
    verbali,
)
from apps.pattuglie.models import (
    Appuntamento,
    AreaIncarico,
    IncaricoZona,
    MailingList,
    NominaZona,
    Organo,
    Posto,
    Tutoraggio,
)
from apps.pattuglie.tests.google_in_memoria import GoogleInMemoria
from apps.pattuglie.verbali import ContenutoPunto

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)
MANUALE = "pattuglie"
GUIDA = "../docs-utente/capogruppo"

GRUPPI = [("E9101", "BORGO ESEMPIO 1"), ("E9102", "VALLE ESEMPIO 2"), ("E9103", "COLLE ESEMPIO 1")]
# cognome, nome, sesso, branca, gruppo di servizio, gruppo di censimento
CAPI = [
    ("Rossi", "Marco", "M", "EG", 0, 0),
    ("Bianchi", "Giulia", "F", "EG", 0, 0),
    ("Esposito", "Luca", "M", "EG", 1, 1),
    ("Russo", "Chiara", "F", "EG", 2, 0),
    ("Romano", "Paolo", "M", "LC", 0, 0),
    ("Colombo", "Sara", "F", "LC", 1, 1),
    ("Ricci", "Andrea", "M", "LC", 2, 2),
    ("Marino", "Elena", "F", "RS", 0, 0),
    ("Greco", "Davide", "M", "RS", 1, 1),
    ("Gallo", "Stefano", "M", "ADULTI", 0, 0),
    ("Conti", "Anna", "F", "ADULTI", 0, 0),
    ("De Luca", "Matteo", "M", "ADULTI", 1, 1),
    ("Costa", "Simone", "M", None, 0, 2),
    ("Giordano", "Francesca", "F", None, 0, 1),
    ("Ferri", "Nicola", "M", None, 0, 0),
]


def _richiesta(utente):
    return SimpleNamespace(user=utente, session={})


def _capi() -> dict[str, Capo]:
    anno = anno_scout_corrente()
    for codice, nome in GRUPPI:
        Gruppo.objects.create(codice=codice, nome=nome)
    capi = {}
    for i, (cognome, nome, sesso, branca, servizio, censimento) in enumerate(CAPI):
        capo = Capo.objects.create(
            codice_socio=str(900001 + i),
            nome=nome,
            cognome=cognome,
            sesso=sesso,
            email=f"{nome}.{cognome}@example.org".lower().replace(" ", ""),
        )
        CensimentoCapo.objects.create(
            capo=capo, anno_scout=anno, gruppo_id=GRUPPI[censimento][0], livello_foca=5
        )
        if branca:
            IncaricoUnita.objects.create(
                capo=capo,
                anno_scout=anno,
                gruppo_servizio_id=GRUPPI[servizio][0],
                codice_unita=f"{branca}1",
                nome_unita="UNITÀ",
                branca=BrancaUnita(branca),
                funzione=(
                    FunzioneIncarico.CAPO_GRUPPO
                    if branca == "ADULTI"
                    else FunzioneIncarico.CAPO_UNITA
                ),
                origine=OrigineIncarico.IMPORT,
            )
        capi[cognome] = capo
    composizione.ricalcola_tutto()
    return capi


def _organigramma(segreteria, capi) -> IncaricoZona:
    """Gli incarichi di ogni anno, più una delega con la sua pattuglia."""
    anno = anno_scout_corrente()
    organigramma.assicura_incarichi_fissi(anno)

    def fisso(codice) -> IncaricoZona:
        return IncaricoZona.objects.get(anno_scout=anno, fisso=codice)

    def nomina(i, cognome, posto=""):
        nomine.nomina(
            _richiesta(segreteria),
            incarico=i,
            capo=capi[cognome],
            posto=posto or capi[cognome].sesso,
            data_inizio=timezone.localdate() - datetime.timedelta(days=80),
            data_fine=AnnoAssociativo(anno=anno).data_fine,
        )

    formazione = organigramma.salva_incarico(
        _richiesta(segreteria),
        IncaricoZona(
            anno_scout=anno,
            nome="Formazione Capi",
            area=AreaIncarico.DELEGHE,
            livello_foca_minimo=3,
            diarchia=False,
            pattuglia="MANUALE",
            nome_pattuglia="Pattuglia Formatori",
            invitato_allargato=True,
        ),
    )
    nomina(fisso("MEMBRI"), "Giordano", Posto.VARI)
    nomina(formazione, "Giordano", Posto.UNICO)
    eg = fisso("IABZ_EG")
    nomina(eg, "Costa")
    return eg


def _riunione(segreteria, organo, giorni, titolo="Riunione di pattuglia", assenti=()):
    giorno = timezone.localdate() + datetime.timedelta(days=giorni)

    def alle(ora):
        return timezone.make_aware(datetime.datetime.combine(giorno, datetime.time(ora)))

    r = riunioni.salva(
        segreteria,
        Appuntamento(
            organo=organo,
            tipo="RIUNIONE",
            titolo=titolo,
            luogo="Sede di Zona",
            inizio=alle(20),
            fine=alle(22),
            promemoria_giorni=3,
        ),
        ["Verifica del Campo di Zona", "San Giorgio: ambientazione"],
    )
    if giorni < 0:
        presenze.segna(
            segreteria,
            r,
            {c.pk: "A" if c.cognome in assenti else "P" for c in presenze.convocati(r)},
        )
        r.refresh_from_db()
    return r


def _fine_proposta(browser, foto, capo):  # noqa: F811
    """Scegliendo la persona e l'inizio la fine si propone da sola, finché non la
    si scrive a mano."""
    rdz = IncaricoZona.objects.get(anno_scout=anno_scout_corrente(), fisso="RDZ")
    foto.apri(reverse("pattuglie:nomina", args=[rdz.pk, capo.sesso]))
    cerca = browser.find_element(By.ID, "ricerca-socio")
    cerca.send_keys(capo.cognome)
    attesa = WebDriverWait(browser, 5)
    voce = (By.CSS_SELECTOR, "#ricerca-socio-risultati li")
    attesa.until(expected_conditions.element_to_be_clickable(voce)).click()
    nota = (By.ID, "nota-durata")
    attesa.until(expected_conditions.text_to_be_present_in_element(nota, "ha già fatto"))
    inizio = browser.find_element(By.ID, "id_data_inizio")
    fine = browser.find_element(By.ID, "id_data_fine")

    def scrivi(campo, valore):
        browser.execute_script(
            "arguments[0].value = arguments[1];"
            "arguments[0].dispatchEvent(new Event('input', {bubbles: true}));"
            "arguments[0].dispatchEvent(new Event('change', {bubbles: true}));",
            campo,
            valore,
        )

    scrivi(inizio, "2035-01-10")
    attesa.until(lambda _: fine.get_attribute("value") == "2039-01-10")
    scrivi(fine, "2036-05-01")
    scrivi(inizio, "2035-02-10")
    time.sleep(0.6)
    assert fine.get_attribute("value") == "2036-05-01"


def _tutor(browser, foto, scatta, membro, prove):  # noqa: F811
    """La tabella dei tutor: data comune, un solo «Salva», errore sulla riga."""
    codice = GRUPPI[1][0]
    inizio = f"{anno_scout_corrente() - 1}-12-01"
    data = browser.find_element(By.ID, "data-comune-valore")
    browser.execute_script("arguments[0].value = arguments[1]", data, inizio)
    browser.find_element(By.CSS_SELECTOR, "#data-comune button").click()
    dal = browser.find_element(By.ID, f"id_{codice}-dal")
    assert dal.get_attribute("value") == inizio
    salvato = browser.find_element(By.ID, f"id_{GRUPPI[0][0]}-dal")
    assert salvato.get_attribute("value") != inizio  # ha già un tutor: non si tocca
    Select(browser.find_element(By.ID, f"id_{codice}-tutor")).select_by_value(membro.pk)
    # Il filtro guarda il tutor scelto, non tutti i nomi del menu, e Invio non salva.
    filtro = browser.find_element(By.CSS_SELECTOR, "#gruppi input[type=search]")
    filtro.send_keys(membro.cognome, Keys.ENTER)
    righe = browser.find_elements(By.CSS_SELECTOR, "#gruppi tbody tr")
    assert sum(r.is_displayed() for r in righe) == 2
    for _ in membro.cognome:
        filtro.send_keys(Keys.BACKSPACE)
    scatta("tutor-scelta", cartella=prove)
    scatta("telefono-tutor", cartella=prove, dimensioni=TELEFONO)
    salva = browser.find_element(By.CSS_SELECTOR, "button[value=tutor_salva]")
    browser.execute_script("arguments[0].click()", salva)
    WebDriverWait(browser, 5).until(expected_conditions.staleness_of(salva))
    scatta("tutor-salvati", cartella=prove)
    assert Tutoraggio.objects.filter(gruppo_id=codice, capo=membro).exists()
    foto.apri(f"{reverse('pattuglie:revisione')}?anno={anno_scout_corrente() + 1}")
    scatta("tutor-anno-prossimo", cartella=prove)


def _nuova_delega(browser, scatta, membro, prove):  # noqa: F811
    """Dal modulo alla nomina di un membro del Comitato, con la durata più lunga del
    mandato, e la chiusura del mandato che lascia scegliere le deleghe. In `prove`
    vanno le schermate da guardare che non servono al manuale."""
    attesa = WebDriverWait(browser, 5)

    def premi(selettore):
        elemento = browser.find_element(By.CSS_SELECTOR, selettore)
        browser.execute_script("arguments[0].scrollIntoView({block: 'center'})", elemento)
        elemento.click()

    scatta("incarico-crea", "incarico_crea", cartella=prove)
    scatta("delega-nuova", "delega_crea")
    nome_pattuglia = browser.find_element(By.ID, "id_nome_pattuglia")
    assert not nome_pattuglia.is_displayed()
    Select(browser.find_element(By.ID, "id_pattuglia")).select_by_value("MANUALE")
    assert nome_pattuglia.is_displayed()
    Select(browser.find_element(By.ID, "id_pattuglia")).select_by_value("NESSUNA")
    browser.find_element(By.ID, "id_nome").send_keys("Archivio della Zona")
    Select(browser.find_element(By.ID, "id_preferenza_comitato")).select_by_value("True")
    Select(browser.find_element(By.ID, "id_invitato_allargato")).select_by_value("False")
    premi("#form-incarico button[type=submit]")

    bottone = f"#membri-comitato button[data-codice='{membro.pk}']"
    attesa.until(expected_conditions.presence_of_element_located((By.CSS_SELECTOR, bottone)))
    premi(bottone)
    due = "#scelte-durata button"
    attesa.until(lambda b: len(b.find_elements(By.CSS_SELECTOR, due)) == 2)
    fine = browser.find_element(By.ID, "id_data_fine")
    con_il_mandato = fine.get_attribute("value")
    premi(f"{due}:nth-child(2)")
    assert fine.get_attribute("value") > con_il_mandato
    scatta("delega-nomina")
    scatta("telefono-delega-nomina", cartella=prove, dimensioni=TELEFONO)
    premi("form button[type=submit].btn-solid.theme-primary")
    attesa.until(expected_conditions.staleness_of(fine))
    scatta("delega-verifica", cartella=prove)
    conferma = browser.find_element(By.NAME, "conferma")
    premi("button[name=conferma]")
    attesa.until(expected_conditions.staleness_of(conferma))
    delega = NominaZona.objects.get(capo=membro, incarico__nome="Archivio della Zona")
    scatta("scadenza", "nomina_scadenza", [delega.pk], cartella=prove)
    mandato = NominaZona.objects.get(capo=membro, incarico__area=AreaIncarico.COMITATO)
    scatta("chiudi-mandato", "incarico", [mandato.incarico_id], cartella=prove)


def test_schermate_pattuglie(live_server, browser, settings, tmp_path, monkeypatch):  # noqa: F811
    settings.MEDIA_ROOT = tmp_path
    ImpostazioniPiattaforma.objects.update_or_create(
        pk=1, defaults={"modulo_pattuglie_attivo": True}
    )
    oggi = timezone.localdate()
    monkeypatch.setattr(
        composizione,
        "_ingressi_convenzionali",
        lambda: dict.fromkeys([g[0] for g in GRUPPI], oggi - datetime.timedelta(days=90)),
    )
    segreteria = _persona(
        "segreteria", "segreteria@campania.agesci.it", "Segreteria", "di Zona", "SEGRETERIA"
    )
    capi = _capi()
    incarico = _organigramma(segreteria, capi)
    eg, lc = Organo.objects.get(branca="EG"), Organo.objects.get(branca="LC")
    consiglio = Organo.objects.get(tipo="CONSIGLIO")
    for organo, giorni, assenti in (
        (eg, -70, ("Rossi", "Esposito")),
        (lc, -70, ("Romano",)),
        (eg, -42, ("Esposito",)),
        (lc, -42, ("Ricci",)),
        (lc, -14, ()),
        (consiglio, -30, ("Conti",)),
    ):
        titolo = "Consiglio di Zona" if organo == consiglio else "Riunione di pattuglia"
        _riunione(segreteria, organo, giorni, titolo, assenti=assenti)
    svolta = _riunione(segreteria, eg, -14, assenti=("Russo",))
    prossima = _riunione(segreteria, eg, 20, "Verso San Giorgio")
    _riunione(segreteria, consiglio, 30, "Consiglio di Zona")
    primo, secondo = svolta.punti.all()
    verbale = verbali.salva_bozza(
        segreteria,
        svolta,
        {
            primo.pk: ContenutoPunto(
                "Buona partecipazione. La logistica dei pasti va rivista.",
                "Due turni per i pasti il prossimo anno.",
                "",
            ),
            secondo.pk: ContenutoPunto(
                "Due ambientazioni proposte.", "", "Marco Rossi organizza il sopralluogo."
            ),
        },
        ora_apertura=datetime.time(20),
        ora_chiusura=datetime.time(22),
        varie_ed_eventuali="Prossima riunione online.",
    )
    avvisi_email.invia_convocazione(segreteria, prossima)

    foto = Fotografo(browser, live_server.url)

    def scatta(nome, vista=None, args=(), query="", cartella=MANUALE, **kwargs):
        if vista:
            foto.apri(reverse(f"pattuglie:{vista}", args=args) + query)
            time.sleep(0.6)  # il menu finisce di aprirsi
        foto.scatta(cartella, nome, **kwargs)
        larghezza = browser.execute_script(
            "return document.documentElement.scrollWidth - window.innerWidth"
        )
        assert larghezza <= 0, f"{nome}: la pagina esce dallo schermo di {larghezza}px"

    foto.accedi(segreteria)
    scatta("panoramica", "panoramica")
    scatta("organigramma", "organigramma")
    scatta("incarico", "incarico", [incarico.pk])
    membro = capi["Giordano"]
    richiesta = _richiesta(segreteria)
    persone.aggiungi_mandato(
        richiesta,
        membro,
        "RDZ",
        oggi - datetime.timedelta(days=80 + 2 * 365),
        oggi - datetime.timedelta(days=90),
    )
    persone.assegna_tutor(richiesta, membro, Gruppo.objects.get(pk=GRUPPI[0][0]), oggi)
    scatta("persona", "persona", [membro.pk])
    scatta("revisione", "revisione")
    _tutor(browser, foto, scatta, membro, tmp_path)
    _nuova_delega(browser, scatta, membro, tmp_path)
    _fine_proposta(browser, foto, membro)
    scatta("pattuglie", "pattuglie")
    scatta("pattuglia", "organo", [eg.pk])
    scatta("componenti", "componenti", [incarico.organo_id])
    scatta("consiglio", "consiglio")
    scatta("calendario", "calendario")
    foto.apri(reverse("pattuglie:appuntamento_crea", args=[consiglio.pk, "riunione"]))
    _apri_riquadro(browser, "Altre opzioni")
    time.sleep(0.6)  # il menu finisce di aprirsi
    scatta("riunione-nuova")
    scatta("riunione-convocata", "appuntamento", [prossima.pk])
    scatta("presenze-verbale", "appuntamento", [svolta.pk])
    scatta("verbale-scrivi", "verbale", [svolta.pk])
    scatta("cruscotto-zona", "cruscotto")
    scatta("cruscotto-gruppo", "cruscotto", query="?gruppo=E9101")
    foto.apri(reverse("pattuglie:modelli"))
    _apri_riquadro(browser, "Sostituisci il modello")
    _apri_riquadro(browser, "Consiglio di Zona")
    time.sleep(0.6)  # il menu finisce di aprirsi
    scatta("modelli")
    scatta("calendario-link", "calendario_link")

    # Mailing list, con un Google finto.
    monkeypatch.setattr(google_gruppi, "ClientGruppi", GoogleInMemoria())
    settings.GRUPPI_SERVICE_ACCOUNT_JSON = "{}"
    ImpostazioniPiattaforma.objects.update(
        mailing_list_dominio="example.org", mailing_list_proprietario="segreteria@example.org"
    )
    mailing_list.assicura_liste()
    lista = MailingList.objects.get(organo=eg)
    scatta("mailing-list-conferma", "mailing_list_conferma", [lista.pk])
    mailing_list.accendi(_richiesta(segreteria), lista, mailing_list.anteprima(lista).firma)
    scatta("mailing-list", "mailing_list")
    scatta("mailing-list-accesa", "mailing_list_lista", [lista.pk])

    # «Segna tutti presenti» riempie davvero il modulo.
    foto.apri(reverse("pattuglie:appuntamento", args=[svolta.pk]))
    browser.execute_script("document.querySelector('[data-tutti-presenti]').click()")
    assenti = browser.execute_script(
        "return document.querySelectorAll('input[type=radio][value=A]:checked').length"
    )
    assert assenti == 0

    verbali.pubblica(_richiesta(segreteria), verbale)
    account_gruppo = _persona("gruppo", "borgo1@campania.agesci.it", "Borgo", "Esempio 1")
    Ruolo.objects.create(utente=account_gruppo, tipo=Ruolo.Tipo.CG, gruppo_id="E9101")
    foto.accedi(account_gruppo)
    scatta("pattuglie-cruscotto", "cruscotto", cartella=GUIDA)
    scatta("pattuglie-verbale", "appuntamento", [svolta.pk], cartella=GUIDA)
    scatta("pattuglie-calendario", "calendario", cartella=GUIDA)

    componente = _persona("marco", "marco.rossi@example.org", "Marco", "Rossi")
    capo = capi["Rossi"]
    capo.utente = componente
    capo.save()
    foto.accedi(componente)
    scatta("telefono-pattuglia", "organo", [eg.pk], dimensioni=TELEFONO)
    scatta("telefono-presenze", "mie_presenze", dimensioni=TELEFONO)
    scatta("telefono-verbale", "appuntamento", [svolta.pk], dimensioni=TELEFONO)
    browser.delete_all_cookies()
    foto.apri(reverse("accounts:registrazione_capo"))
    scatta("registrazione")
