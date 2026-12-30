"""Schermate della guida per note spese e amministrazione (docs-utente/note-spese e
docs-utente/amministrazione). Stesso impianto di `test_schermate.py`: persone, gruppi,
IBAN e impostazioni inventati, database usa e getta."""

from __future__ import annotations

import datetime
import io
import time
from decimal import Decimal

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone
from PIL import Image
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions
from selenium.webdriver.support.ui import Select, WebDriverWait
from test_schermate import Fotografo, _persona, browser  # noqa: F401

from apps.accounts import deleghe, inviti, ruoli
from apps.accounts.models import Ruolo, TipoUtente
from apps.anagrafica.models import (
    BrancaUnita,
    Capo,
    CensimentoCapo,
    FunzioneIncarico,
    IncaricoUnita,
    OrigineIncarico,
)
from apps.core.models import ImpostazioniPiattaforma, TemplateEmail
from apps.note_spese import allegati, calcolo_riga_auto, creazione, transizioni
from apps.note_spese.models import (
    CategoriaSpesa,
    Evento,
    FasciaTariffaChilometrica,
    GiornoSettimana,
    ImpostazioniNoteSpese,
    Localita,
    TariffaChilometrica,
)
from apps.organizzazione.models import AllowlistGruppo, Gruppo, anno_scout_corrente

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

NOTE = "../docs-utente/note-spese"
AMMINISTRAZIONE = "../docs-utente/amministrazione"
IBAN = "IT60X0542811101000000123456"


def _capo(codice, nome, cognome, gruppo) -> Capo:
    anno = anno_scout_corrente()
    capo = Capo.objects.create(
        codice_socio=codice,
        nome=nome,
        cognome=cognome,
        sesso="M",
        email=f"{nome}.{cognome}@example.org".lower(),
    )
    CensimentoCapo.objects.create(capo=capo, anno_scout=anno, gruppo=gruppo, livello_foca=5)
    IncaricoUnita.objects.create(
        capo=capo,
        anno_scout=anno,
        gruppo_servizio=gruppo,
        codice_unita="EG1",
        nome_unita="REPARTO ESEMPIO",
        branca=BrancaUnita.EG,
        funzione=FunzioneIncarico.CAPO_UNITA,
        origine=OrigineIncarico.IMPORT,
    )
    return capo


def _account(username, capo):
    utente = _persona(username, capo.email, capo.nome, capo.cognome)
    utente.codice_socio = capo.codice_socio
    utente.save()
    return utente


def _categoria(nome):
    return CategoriaSpesa.objects.get(nome=nome)


def _scontrino():
    contenuto = io.BytesIO()
    Image.new("RGB", (300, 500), "white").save(contenuto, "JPEG")
    return SimpleUploadedFile("biglietto.jpg", contenuto.getvalue(), "image/jpeg")


def _riga(nota, utente, categoria, data, importo, allegato=True, **extra):
    riga = creazione.aggiungi_riga_documentale(
        nota=nota,
        utente=utente,
        categoria=_categoria(categoria),
        data=data,
        importo=Decimal(importo),
        **extra,
    )
    if allegato:
        allegati.carica_allegato(_scontrino(), [riga], utente)
    return riga


def _nota(utente, capo, evento, incarico_altro=""):
    return creazione.crea_nota_bozza(
        utente=utente,
        beneficiario=capo,
        evento=evento,
        incarico=None if incarico_altro else IncaricoUnita.objects.get(capo=capo),
        incarico_altro=incarico_altro,
        iban=IBAN,
        intestatario_iban=f"{capo.nome} {capo.cognome}",
    )


def test_schermate_gestione_zona(
    live_server, browser, settings, tmp_path, monkeypatch  # noqa: F811
):
    settings.MEDIA_ROOT = tmp_path
    settings.SITE_URL = "https://piattaforma.example.org"
    settings.DOMINI_RUOLI_EFFETTIVI = ["example.org"]
    monkeypatch.setattr(
        calcolo_riga_auto,
        "distanza_km_tra_localita",
        lambda partenza, arrivo: (Decimal("56.0"), "prova"),
    )
    oggi = timezone.localdate()
    for fascia, tariffa in (
        (FasciaTariffaChilometrica.TRE_O_PIU, "0.30"),
        (FasciaTariffaChilometrica.BREVE, "0.25"),
        (FasciaTariffaChilometrica.LUNGA, "0.20"),
    ):
        TariffaChilometrica.objects.create(
            fascia=fascia, importo_km=Decimal(tariffa), valida_dal=datetime.date(2020, 1, 1)
        )

    gruppo, _ = Gruppo.objects.get_or_create(codice="E9101", defaults={"nome": "BORGO ESEMPIO 1"})
    altro, _ = Gruppo.objects.get_or_create(codice="E9102", defaults={"nome": "VALLE ESEMPIO 2"})
    marco = _capo("900001", "Marco", "Rossi", gruppo)
    giulia = _capo("900002", "Giulia", "Bianchi", altro)
    luca = _capo("900003", "Luca", "Esposito", gruppo)
    u_marco, u_giulia = _account("marco", marco), _account("giulia", giulia)
    u_luca = _account("luca", luca)
    segreteria = _persona(
        "segreteria", "segreteria@example.org", "Segreteria", "di Zona", "SEGRETERIA"
    )
    admin = _persona("admin", "admin@example.org", "Anna", "Conti", "ADMIN")

    evento = Evento.objects.create(
        nome="Campo di Zona",
        data_inizio=oggi - datetime.timedelta(days=20),
        data_fine=oggi - datetime.timedelta(days=18),
        validato=True,
    )
    Evento.objects.create(nome="Incontro formatori", data_inizio=oggi - datetime.timedelta(days=9))
    giorno = evento.data_inizio

    # Una bozza, con un treno e un viaggio in auto.
    bozza = _nota(u_marco, marco, evento)
    _riga(bozza, u_marco, "Treno/Nave", giorno, "14.50", tratta_testo="Avellino - Napoli")
    andata = creazione.aggiungi_riga_auto(
        nota=bozza,
        utente=u_marco,
        categoria=_categoria("Auto (andata e ritorno)"),
        data=giorno,
        localita_partenza=Localita.objects.filter(nome="Avellino").first(),
        localita_arrivo=Localita.objects.filter(nome="Benevento").first(),
        targa="AB123CD",
    )
    senza_allegato = _riga(
        bozza,
        u_marco,
        "Vitto",
        giorno,
        "12.00",
        allegato=False,
        descrizione="Pranzo del sabato",
    )

    # Da confermare, in verifica, approvata, liquidata.

    def inviata(utente, capo, importo, descrizione, incarico_altro=""):
        nota = _nota(utente, capo, evento, incarico_altro)
        riga = _riga(nota, utente, "Materiale", giorno, importo, descrizione=descrizione)
        transizioni.invia_nota(nota, utente)
        transizioni.prendi_in_carico(nota, segreteria)
        return nota, riga

    conferma, riga_conferma = inviata(u_marco, marco, "38.00", "Cordini e teli")
    transizioni.richiedi_conferma(
        conferma, segreteria, riga_conferma, "Lo scontrino riporta 36,00 euro: confermi?"
    )
    verifica, riga_verifica = inviata(u_giulia, giulia, "22.40", "Cartelloni", "Staff del campo")
    approvata, _ = inviata(u_luca, luca, "17.90", "Pennarelli")
    transizioni.approva(approvata, segreteria)

    foto = Fotografo(browser, live_server.url)

    def scatta(cartella, nome, percorso=None, **kwargs):
        if percorso:
            foto.apri(percorso)
            time.sleep(0.6)  # il menu finisce di aprirsi
        foto.scatta(cartella, nome, **kwargs)
        larghezza = browser.execute_script(
            "return document.documentElement.scrollWidth - window.innerWidth"
        )
        assert larghezza <= 0, f"{nome}: la pagina esce dallo schermo di {larghezza}px"

    def scrivi(campo_id, valore):
        browser.execute_script(
            "var c=document.getElementById(arguments[0]); c.value=arguments[1];", campo_id, valore
        )

    def scegli(campo_id, testo):
        Select(browser.find_element(By.ID, campo_id)).select_by_visible_text(testo)

    url = reverse

    # --- Chi compila ---
    foto.accedi(u_marco)
    foto.apri(url("note_spese:nota_crea"))
    time.sleep(0.6)
    scegli("id_evento", "Campo di Zona")
    Select(browser.find_element(By.ID, "id_incarico")).select_by_index(1)
    scrivi("id_iban", IBAN)
    scrivi("id_intestatario_iban", "Marco Rossi")
    scatta(NOTE, "nuova-nota")
    scatta(NOTE, "bozza", url("note_spese:nota_dettaglio", args=[bozza.pk]))

    foto.apri(url("note_spese:riga_crea", args=[bozza.pk]))
    time.sleep(0.6)
    scegli("id_categoria", "Vitto")
    scrivi("id_data_spesa", giorno.isoformat())
    scrivi("id_descrizione", "Cena del venerdì")
    scrivi("id_importo", "9.50")
    scatta(NOTE, "riga")

    foto.apri(url("note_spese:riga_auto_crea", args=[bozza.pk]))
    time.sleep(0.6)
    scegli("id_categoria", "Auto (altri spostamenti)")
    scrivi("id_data_spesa", giorno.isoformat())
    for verso, citta in (("partenza", "Avellino"), ("arrivo", "Salerno")):
        browser.find_element(By.ID, f"ricerca-localita-{verso}").send_keys(citta[:6])
        voce = (By.CSS_SELECTOR, f"#ricerca-localita-{verso}-risultati li")
        WebDriverWait(browser, 5).until(expected_conditions.element_to_be_clickable(voce)).click()
    scrivi("id_targa", "AB123CD")
    scrivi("id_passeggeri_codici_socio", "900003")
    scatta(NOTE, "riga-auto")

    scatta(NOTE, "allegato", url("note_spese:allegato_carica", args=[bozza.pk, senza_allegato.pk]))
    scatta(NOTE, "duplica", url("note_spese:riga_duplica", args=[bozza.pk, andata.pk]))
    scatta(NOTE, "rilievo-ricevuto", url("note_spese:nota_dettaglio", args=[conferma.pk]))
    scatta(NOTE, "elenco", url("note_spese:nota_lista"))

    # --- Chi gestisce ---
    foto.accedi(segreteria)
    scatta(NOTE, "verifica", url("note_spese:nota_verifica_lista"))
    scatta(NOTE, "in-verifica", url("note_spese:nota_dettaglio", args=[verifica.pk]))
    scatta(NOTE, "rilievo", url("note_spese:nota_richiedi_conferma", args=[verifica.pk]))
    scatta(NOTE, "respingi", url("note_spese:nota_respingi", args=[verifica.pk]))
    foto.apri(url("note_spese:nota_liquida", args=[approvata.pk]))
    time.sleep(0.6)
    scrivi("id_anno_liquidazione", str(anno_scout_corrente()))
    scegli("id_modalita_pagamento", "Bonifico")
    scrivi("id_data_pagamento", oggi.isoformat())
    scrivi("id_riferimento_tracciabilita", "CRO 0000000000")
    scatta(NOTE, "liquida")
    scatta(NOTE, "eventi", url("note_spese:evento_lista"))
    scatta(NOTE, "esporta", url("note_spese:nota_esporta"))

    transizioni.richiedi_integrazione(
        verifica, segreteria, riga_verifica, "La foto dello scontrino non si legge."
    )
    foto.accedi(u_giulia)
    scatta(NOTE, "da-integrare", url("note_spese:nota_dettaglio", args=[verifica.pk]))

    foto.accedi(admin)
    # --- Ruoli, inviti, allowlist, deleghe, sessioni ---
    inviti.crea_invito(
        email="nuova.segreteria@example.org", creato_da=admin, ruolo_proposto="SEGRETERIA"
    )
    ruoli.crea_ruolo_esplicito(
        utente_assegnante=admin, utente_destinatario=u_giulia, tipo="IABZ", branca="EG"
    )
    cg = _persona("borgo", "borgo1@example.org", "Borgo", "Esempio 1")
    cg.tipo = TipoUtente.GRUPPO
    cg.gruppo = gruppo
    cg.save()
    ruolo_cg = Ruolo.objects.create(utente=cg, tipo=Ruolo.Tipo.CG, gruppo=gruppo)
    for codice, email in (("E9101", "borgo1@example.org"), ("E9102", "valle2@example.org")):
        AllowlistGruppo.objects.create(codice_gruppo=codice, email=email)
    AllowlistGruppo.objects.exclude(email__endswith="@example.org").delete()
    deleghe.crea_delega(
        delegante=cg,
        ruolo=ruolo_cg,
        email_delegato=marco.email,
        data_fine=oggi + datetime.timedelta(days=90),
    )

    scatta(AMMINISTRAZIONE, "ruoli", url("accounts:ruolo_lista"))
    scatta(AMMINISTRAZIONE, "invito", url("accounts:invito_crea"))
    scatta(AMMINISTRAZIONE, "inviti", url("accounts:invito_lista"))
    foto.apri(f"{url('accounts:ruolo_assegna')}?utente_id={u_marco.pk}")
    time.sleep(0.6)
    scegli("id_tipo", "Incaricato alla Branca di Zona")
    scegli("id_branca", "Esploratori/Guide")
    scatta(AMMINISTRAZIONE, "assegna-ruolo")
    scatta(AMMINISTRAZIONE, "allowlist", url("organizzazione:allowlist_lista"))
    scatta(AMMINISTRAZIONE, "deleghe-zona", url("accounts:deleghe_zona"))
    scatta(AMMINISTRAZIONE, "sessioni", url("accounts:sessioni_tutte_lista"))
    foto.apri(url("accounts:impersona_lista") + "?q=marco")
    time.sleep(0.6)
    scatta(AMMINISTRAZIONE, "impersona")
    browser.find_element(By.CSS_SELECTOR, "form[action$='acquire/'] button").click()
    time.sleep(0.6)
    scatta(AMMINISTRAZIONE, "impersonificazione")

    # --- Impostazioni ed email ---
    ImpostazioniPiattaforma.objects.update_or_create(
        pk=1,
        defaults={
            "causale_bonifico_default": "Contributo Fo.Ca. - Zona di esempio",
            "prefisso_oggetto_email": "Zona Esempio",
            "firma_html": "<p>La segreteria di Zona</p>",
            "firma_testo": "La segreteria di Zona",
            "modulo_pattuglie_attivo": True,
            "mailing_list_dominio": "example.org",
            "mailing_list_proprietario": "segreteria@example.org",
            "mailing_list_caselle": "rdz@example.org",
            "mailing_list_caselle_solo_invio": "info@example.org",
        },
    )
    ImpostazioniNoteSpese.objects.update_or_create(
        pk=1,
        defaults={
            "autorizzazione_rdz": "SINGOLA",
            "report_giorni_settimana": [GiornoSettimana.choices[0][0]],
            "report_orario": datetime.time(8, 0),
            "report_destinatari_segreteria": True,
        },
    )
    foto.accedi(admin)
    scatta(AMMINISTRAZIONE, "impostazioni", url("core:impostazioni"))
    foto.apri(url("core:impostazioni") + "?sezione=email")
    time.sleep(1.5)  # l'editor della firma si carica
    scatta(AMMINISTRAZIONE, "email-elenco")
    foto.apri(url("core:impostazioni") + "?sezione=nota-spese")
    time.sleep(0.8)
    scatta(AMMINISTRAZIONE, "impostazioni-nota-spese")
    foto.apri(url("core:impostazioni") + "?sezione=organi-di-zona")
    time.sleep(0.8)
    scatta(AMMINISTRAZIONE, "impostazioni-organi-di-zona")
    modello = TemplateEmail.objects.get(codice="nota_spese_respinta")
    foto.apri(url("core:template_email_modifica", args=[modello.pk]))
    time.sleep(1.5)
    scatta(AMMINISTRAZIONE, "email-modifica")
    browser.find_element(By.CSS_SELECTOR, "button[value=anteprima]").click()
    time.sleep(1.5)
    scatta(AMMINISTRAZIONE, "email-anteprima")
