"""Interfaccia da telefono e conferme delle pagine di assemblee e voto."""

import datetime
import re

import pytest
from allauth.mfa.models import Authenticator
from django.conf import settings
from django.test import override_settings

from apps.accounts.models import Ruolo, StatoUtente, TipoUtente, Utente
from apps.assemblee import candidature, odg, sedute, votazioni
from apps.assemblee.models import (
    Assemblea,
    AventeDiritto,
    ModalitaVoto,
    OperatoreVoto,
    OrigineAvente,
    Provenienza,
    Seduta,
    SistemaVoto,
    TipoAssemblea,
)
from apps.organizzazione.models import Gruppo
from apps.voto import codici, postazioni

TEMPLATE = settings.BASE_DIR / "templates"
PAGINE = [
    p
    for cartella in ("assemblee", "voto")
    for p in sorted((TEMPLATE / cartella).glob("*.html"))
    if "pdf" not in p.name and "proiettore" not in p.name
]


def conferma_di(html: str, pulsante: str) -> str | None:
    """Il testo di conferma del primo pulsante con quella scritta, None se non ne chiede."""
    for attributi, testo in re.findall(r"<button([^>]*)>([^<]*)</button>", html):
        if testo.strip() == pulsante:
            trovato = re.search(r'data-conferma="([^"]*)"', attributi)
            return trovato.group(1) if trovato else None
    raise AssertionError(f"Pulsante «{pulsante}» non trovato")


@pytest.fixture
def scena(db, client):
    utente = Utente.objects.create(
        username="segreteria",
        email="segreteria@example.it",
        tipo=TipoUtente.PERSONA,
        stato=StatoUtente.ATTIVO,
    )
    Ruolo.objects.create(utente=utente, tipo=Ruolo.Tipo.SEGRETERIA)
    Authenticator.objects.create(user=utente, type=Authenticator.Type.TOTP, data={})
    gruppo = Gruppo.objects.create(codice="E9101", nome="BORGO ESEMPIO 1")
    assemblea = Assemblea.objects.create(
        tipo=TipoAssemblea.PRIMAVERILE,
        anno_scout=2027,
        sistema_voto=SistemaVoto.CATELLO,
        modalita_voto=ModalitaVoto.PERSONALE_E_SEGGIO,
    )
    aventi = [
        AventeDiritto.objects.create(
            assemblea=assemblea,
            nome="Nome",
            cognome=f"Capo{i}",
            email=f"capo{i}@example.it",
            sesso="F",
            gruppo=gruppo,
            origine=OrigineAvente.MANUALE,
            provenienza=Provenienza.NON_NOTA,
            anno_censimento=2027,
            vota_in_app=True,
        )
        for i in range(3)
    ]
    seduta = Seduta.objects.create(
        assemblea=assemblea, convocazione=1, data=datetime.date(2027, 4, 10)
    )
    client.force_login(utente)
    return utente, assemblea, seduta, aventi


def test_le_tabelle_scorrono_nel_loro_contenitore_e_hanno_solo_td():
    problemi = []
    for pagina in PAGINE:
        testo = pagina.read_text()
        if testo.count("<table") > testo.count('class="table-responsive'):
            problemi.append(f"{pagina.name}: tabella senza table-responsive")
        for tabella in re.findall(r"<table.*?</table>", testo, re.S):
            intestazione = re.search(r"<thead>.*?</thead>", tabella, re.S)
            colonne = len(re.findall(r"<th\b", intestazione.group())) if intestazione else 0
            if colonne > 3 and "sm:table-stacked" not in tabella:
                problemi.append(f"{pagina.name}: {colonne} colonne e nessuna resa a schede")
            if "sm:table-stacked" in tabella:
                corpo = tabella.replace(intestazione.group(), "") if intestazione else tabella
                # Bootstrap impila solo i <td> dentro <tbody>; con rowspan le etichette slittano.
                if re.search(r"<th\b|<tfoot|rowspan", corpo):
                    problemi.append(f"{pagina.name}: th, tfoot o rowspan in una tabella a schede")
    assert problemi == []


def test_nessuno_script_scritto_nelle_pagine():
    colpevoli = [
        p.name for p in PAGINE if re.search(r"<script(?![^>]*\bsrc=)|\son[a-z]+=\"", p.read_text())
    ]
    assert colpevoli == []


def test_le_pagine_pubbliche_del_voto_non_caricano_le_conferme():
    for pagina in (TEMPLATE / "voto").glob("*.html"):
        testo = pagina.read_text()
        if 'extends "voto/base_voto.html"' in testo or pagina.name == "base_voto.html":
            assert "conferma.js" not in testo and "data-conferma" not in testo, pagina.name


def test_elenco_elimina_con_conferma_e_dice_che_si_torna_indietro(scena, client):
    _, assemblea, _, _ = scena
    html = client.get(f"/assemblee/{assemblea.pk}/elenco/").text
    assert "Ripristina" in (conferma_di(html, "Elimina i selezionati") or "")
    assert "non vale più" in (conferma_di(html, "Passa a carta") or "")
    # «Seleziona tutti» sta fuori dalla tabella: sul telefono l'intestazione non si vede.
    assert html.index('id="seleziona-tutti"') < html.index("<table")


def test_presenze_senza_conferme_ma_un_codice_valido_non_si_sostituisce_per_sbaglio(scena, client):
    utente, assemblea, seduta, aventi = scena
    sedute.apri_seduta(seduta, utente)
    sedute.registra_presenza(seduta, aventi[0], utente)
    indirizzo = f"/assemblee/{assemblea.pk}/sedute/{seduta.pk}/presenze/"
    html = client.get(indirizzo).text
    # Nessun codice attivo: non c'è nulla da perdere, quindi nessuna domanda.
    assert "data-conferma" not in html
    codici.emetti(seduta, aventi[0], utente)
    html = client.get(indirizzo).text
    assert conferma_di(html, "Presente") is None
    assert conferma_di(html, "Togli la presenza") is None
    for pulsante in ("Rigenera e mostra", "Invia di nuovo il codice"):
        assert "non vale più" in (conferma_di(html, pulsante) or "")


def test_candidature_punti_e_comitato_chiedono_conferma(scena, client):
    utente, assemblea, _, aventi = scena
    posizione = candidature.aggiungi_posizione(
        assemblea, utente, incarico="Incarico di prova", posti_indifferenti=1
    )
    candidature.aggiungi_candidatura(posizione, utente, avente=aventi[0])
    html = client.get(f"/assemblee/{assemblea.pk}/elezioni/").text
    assert "Capo0 Nome" in (conferma_di(html, "Togli") or "")
    assert "candidature (1)" in (
        conferma_di(html, "Elimina la posizione e le sue candidature") or ""
    )

    punto = odg.aggiungi_punto(assemblea, utente, "Punto di prova")
    odg.aggiungi_sottopunto(punto, utente, "Sottopunto di prova")
    html = client.get(f"/assemblee/{assemblea.pk}/odg/").text
    assert html.count("Non si può tornare indietro.") == 2
    assert "Le votazioni collegate restano" in html

    OperatoreVoto.objects.create(assemblea=assemblea, avente=aventi[1])
    html = client.get(f"/assemblee/{assemblea.pk}/").text
    assert "Si può aggiungere di nuovo" in (conferma_di(html, "Rimuovi") or "")
    assert "Parte un'email" in (conferma_di(html, "Crea account e invia invito") or "")


@override_settings(EMAIL_MAILPIT_HOST="mailpit")
def test_email_vere_di_un_assemblea_di_prova_chiedono_conferma(scena, client):
    _, assemblea, _, _ = scena
    Assemblea.objects.filter(pk=assemblea.pk).update(di_prova=True, email_solo_mailpit=True)
    html = client.get(f"/assemblee/{assemblea.pk}/").text
    assert "arrivano davvero" in (conferma_di(html, "Invia le email davvero ai destinatari") or "")


def test_seggi_e_risultati_chiedono_conferma(scena, client):
    utente, assemblea, seduta, aventi = scena
    postazioni.crea(seduta, "Seggio 1", utente)
    html = client.get(f"/voto/gestione/{assemblea.pk}/sedute/{seduta.pk}/seggi/").text
    assert "Seggio 1" in (conferma_di(html, "Disattiva") or "")
    assert "Da attivare" in html

    sedute.apri_seduta(seduta, utente)
    for avente in aventi:
        sedute.registra_presenza(seduta, avente, utente)
    sedute.dichiara_costituita(seduta, utente)
    mozione = votazioni.apri_votazione(seduta, utente, tipo="MOZIONE", oggetto="Mozione di prova")
    html = client.get(f"/assemblee/{assemblea.pk}/sedute/{seduta.pk}/votazioni/{mozione.pk}/").text
    assert "non si può annullare" in (conferma_di(html, "Registra e chiudi la votazione") or "")
    assert "Non si può tornare indietro" in (conferma_di(html, "Palese") or "")
