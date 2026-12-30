"""La pagina unica delle impostazioni: una sezione per modulo, ognuna con il suo form,
i suoi permessi e il suo «Salva»."""

import datetime
import re

import pytest
from allauth.mfa.models import Authenticator

from apps.accounts.models import Delega, Ruolo, StatoUtente, TipoUtente, Utente
from apps.core.impostazioni import SEZIONI
from apps.core.menu import sezioni_menu
from apps.core.models import ImpostazioniPiattaforma
from apps.note_spese.models import AutorizzazioneRdzConfig, ImpostazioniNoteSpese

pytestmark = pytest.mark.django_db

PAGINA = "/impostazioni/"
TUTTE = ["generale", "email", "contributo-foca", "nota-spese", "assemblee", "organi-di-zona"]
NUOVA = {"causale_bonifico_default": "Nuova"}
DATI = {
    "generale": {"durata_inattivita_minuti": 30},
    "email": {"prefisso_oggetto_email": "Prova"},
    "contributo-foca": {"modulo_contributo_attivo": "on", "causale_bonifico_default": "Prova"},
    "nota-spese": {
        "modulo_note_spese_attivo": "on",
        "autorizzazione_rdz": AutorizzazioneRdzConfig.SINGOLA,
    },
    "assemblee": {"modulo_assemblee_attivo": "on"},
    "organi-di-zona": {},
}


def _persona(nome: str, ruolo: str | None = None) -> Utente:
    utente = Utente.objects.create(
        username=nome,
        email=f"{nome}@campania.agesci.it",
        tipo=TipoUtente.PERSONA,
        stato=StatoUtente.ATTIVO,
    )
    if ruolo:
        Ruolo.objects.create(utente=utente, tipo=ruolo)
    Authenticator.objects.create(user=utente, type=Authenticator.Type.TOTP, data={"secret": "x"})
    return utente


def _delegato(ruolo: str) -> Utente:
    delegante, delegato = _persona("delegante", ruolo), _persona("delegato")
    Delega.objects.create(
        delegante=delegante,
        delegato=delegato,
        ruolo=delegante.ruoli.get(),
        data_fine=datetime.date.today() + datetime.timedelta(days=30),
    )
    return delegato


def _mostrate(html: str) -> list[str]:
    return re.findall(r'<details class="accordion-item" id="([^"]+)"', html)


def _aperte(html: str) -> list[str]:
    return re.findall(r'<details class="accordion-item" id="([^"]+)" open>', html)


def _stato(html: str, codice: str) -> str:
    blocco = html[html.index(f'id="{codice}"') :]
    return re.findall(r'<span class="badge [^"]+">[^<]+<', blocco)[0]


def _voci_impostazioni(utente: Utente) -> list[str]:
    return [
        v.etichetta for s in sezioni_menu(utente) for v in s.voci if "mpostazioni" in v.etichetta
    ]


@pytest.mark.parametrize(
    ("ruolo", "delega", "attese"),
    [
        (Ruolo.Tipo.ADMIN, False, TUTTE),
        (Ruolo.Tipo.RDZ, False, TUTTE),
        (Ruolo.Tipo.SEGRETERIA, False, TUTTE),
        # Per delega solo la Nota Spese, e solo da chi la può modificare.
        (Ruolo.Tipo.RDZ, True, ["nota-spese"]),
        (Ruolo.Tipo.SEGRETERIA, True, []),
        (Ruolo.Tipo.MCZ, False, []),
    ],
)
def test_ognuno_vede_e_salva_solo_le_sue(client, ruolo, delega, attese):
    utente = _delegato(ruolo) if delega else _persona("diretto", ruolo)
    client.force_login(utente)
    pagina = client.get(PAGINA)
    assert pagina.status_code == (200 if attese else 403)
    assert _mostrate(pagina.text) == attese
    assert _voci_impostazioni(utente) == (["Impostazioni"] if attese else [])
    for sezione in SEZIONI:
        risposta = client.post(PAGINA, {"sezione": sezione.codice, **DATI[sezione.codice]})
        assert risposta.status_code == (302 if sezione.codice in attese else 403), sezione.codice


def test_chi_ha_una_sola_sezione_la_trova_aperta(client):
    client.force_login(_delegato(Ruolo.Tipo.RDZ))
    assert _aperte(client.get(PAGINA).text) == ["nota-spese"]


class TestSalvataggio:
    @pytest.fixture(autouse=True)
    def _accesso(self, client):
        client.force_login(_persona("admin", Ruolo.Tipo.ADMIN))

    def test_salvare_una_sezione_non_tocca_le_altre(self, client):
        ImpostazioniPiattaforma.objects.update_or_create(
            pk=1,
            defaults={
                "causale_bonifico_default": "Causale",
                "firma_html": "<p>Firma</p>",
                "email_su_mailpit": True,
                "branca_tema_default": "eg",
                "modulo_pattuglie_attivo": True,
                "mailing_list_caselle": "UNO@example.org",
            },
        )
        ImpostazioniNoteSpese.objects.update_or_create(
            pk=1, defaults={"report_ultimo_invio": datetime.date(2026, 1, 5)}
        )
        prima = ImpostazioniPiattaforma.objects.values().get()
        client.post(PAGINA, {"sezione": "contributo-foca", **DATI["contributo-foca"]} | NUOVA)
        dopo = ImpostazioniPiattaforma.objects.values().get()
        assert dopo == prima | NUOVA

        client.post(PAGINA, {"sezione": "nota-spese", **DATI["nota-spese"]})
        note = ImpostazioniNoteSpese.corrente()
        assert note.autorizzazione_rdz == "SINGOLA"
        assert note.report_ultimo_invio == datetime.date(2026, 1, 5)
        assert ImpostazioniPiattaforma.objects.values().get() == dopo

    def test_un_problema_nelle_mailing_list_non_blocca_le_altre(self, client):
        ImpostazioniPiattaforma.objects.update_or_create(
            pk=1, defaults={"mailing_list_proprietario": "x@altrove.example"}
        )
        risposta = client.post(PAGINA, {"sezione": "generale", "durata_inattivita_minuti": 30})
        assert risposta.status_code == 302
        assert ImpostazioniPiattaforma.corrente().durata_inattivita_minuti == 30

    def test_si_torna_alla_sezione_aperta_con_il_messaggio(self, client):
        risposta = client.post(
            PAGINA, {"sezione": "contributo-foca", **DATI["contributo-foca"]} | NUOVA
        )
        assert risposta.url == "/impostazioni/?sezione=contributo-foca#contributo-foca"
        html = client.get(risposta.url).text
        assert _aperte(html) == ["contributo-foca"]
        messaggio = "Impostazioni salvate: Contributo Fo.Ca."
        assert html.count(messaggio) == 1
        assert html.index('id="contributo-foca"') < html.index(messaggio)

    def test_con_un_errore_si_riapre_solo_quella(self, client):
        risposta = client.post(PAGINA, {"sezione": "generale", "durata_inattivita_minuti": 1})
        assert risposta.status_code == 200
        html = risposta.text
        assert _aperte(html) == ["generale"]
        assert html.count('id="id_durata_inattivita_minuti_error"') == 1
        assert html.index('_minuti_error"') < html.index('id="email"')
        # Il riassunto resta quello dei valori salvati.
        assert "Inattività: 60 minuti" in _stato(html, "generale")

    @pytest.mark.parametrize("codice", ["", "inventata", "\x00", "Generale"])
    def test_sezione_sconosciuta(self, client, codice):
        assert client.post(PAGINA, {"sezione": codice}).status_code == 404
        assert _aperte(client.get(PAGINA, {"sezione": codice}).text) == []


class TestRiassunti:
    @pytest.fixture(autouse=True)
    def _accesso(self, client):
        client.force_login(_persona("admin", Ruolo.Tipo.ADMIN))

    def test_modulo_e_mailpit(self, client):
        ImpostazioniPiattaforma.corrente()
        html = client.get(PAGINA).text
        assert "Spento" in _stato(html, "organi-di-zona") and "danger" not in _stato(html, "email")
        assert "mailing_list_proprietario" not in html
        ImpostazioniPiattaforma.objects.update(modulo_pattuglie_attivo=True, email_su_mailpit=True)
        html = client.get(PAGINA).text
        assert "Attivo" in _stato(html, "organi-di-zona")
        assert "theme-danger" in _stato(html, "email") and "Mailpit acceso" in html
        assert "mailing_list_proprietario" in html

    @pytest.mark.parametrize(
        ("giorni", "destinatari", "atteso"),
        [
            ([], True, "Report spento"),
            ([3], True, "Report giovedì alle 09:00"),
            ([3, 0], True, "Report lunedì e giovedì alle 09:00"),
            ([0, 2, 4], True, "Report lunedì, mercoledì e venerdì alle 09:00"),
            # Senza destinatari non parte nulla: dirlo acceso sarebbe falso.
            ([0], False, "Report senza destinatari"),
        ],
    )
    def test_report_della_nota_spese(self, client, giorni, destinatari, atteso):
        ImpostazioniNoteSpese.objects.update_or_create(
            pk=1,
            defaults={
                "report_giorni_settimana": giorni,
                "report_orario": datetime.time(9),
                "report_destinatari_rdz": destinatari,
            },
        )
        assert f">{atteso}<" in _stato(client.get(PAGINA).text, "nota-spese")


def test_nessuno_script_nella_pagina(client):
    client.force_login(_persona("admin", Ruolo.Tipo.ADMIN))
    html = client.get(PAGINA).text
    assert "tinymce.init" not in html
    assert "js/editor-email.js" in html and "js/impostazioni.js" in html
