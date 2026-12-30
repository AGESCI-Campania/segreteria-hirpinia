"""Sidebar (apps/core/menu.py): la voce "Allowlist gruppi" vive sotto
"Amministrazione", non più sotto "Anagrafica" (piano-sviluppo-todo.md M2).
"Assegna incarico" non è più una voce di primo livello: si raggiunge dalla
subview incarichi di "Gestione gruppo" (piano-sviluppo-todo.md M6)."""

import datetime

import pytest
from allauth.mfa.models import Authenticator
from django.urls import reverse

from apps.accounts.models import Delega, Ruolo, StatoUtente, TipoUtente, Utente
from apps.core.menu import (
    SezioneMenu,
    VoceMenu,
    sezione_account,
    sezione_della_pagina,
    sezioni_menu,
)

pytestmark = pytest.mark.django_db


def _persona(email: str, **kwargs) -> Utente:
    n = Utente.objects.count()
    kwargs.setdefault("stato", StatoUtente.ATTIVO)
    return Utente.objects.create(username=f"u{n}", email=email, tipo=TipoUtente.PERSONA, **kwargs)


def _etichette(sezioni, nome_sezione: str) -> list[str]:
    for sezione in sezioni:
        if sezione.etichetta == nome_sezione:
            return [voce.etichetta for voce in sezione.voci]
    return []


def _sezioni(sezioni) -> list[str]:
    return [sezione.etichetta for sezione in sezioni]


class TestAllowlistSottoAmministrazione:
    def test_segreteria_diretta_vede_allowlist_in_amministrazione(self):
        utente = _persona("segreteria@campania.agesci.it")
        Ruolo.objects.create(utente=utente, tipo=Ruolo.Tipo.SEGRETERIA)

        sezioni = sezioni_menu(utente)

        assert "Allowlist gruppi" not in _etichette(sezioni, "Anagrafica")
        assert "Allowlist gruppi" in _etichette(sezioni, "Amministrazione")

    def test_delegato_di_segreteria_vede_comunque_allowlist(self):
        # RUOLI_GESTIONE_GRUPPI ammette le deleghe (a differenza di
        # RUOLI_GESTIONE_IMPOSTAZIONI, solo_diretti=True): lo spostamento sotto
        # Amministrazione non deve restringere questo permesso.
        segreteria = _persona("segreteria@campania.agesci.it")
        ruolo = Ruolo.objects.create(utente=segreteria, tipo=Ruolo.Tipo.SEGRETERIA)
        delegato = _persona("delegato@campania.agesci.it")
        Delega.objects.create(
            delegante=segreteria,
            delegato=delegato,
            ruolo=ruolo,
            data_fine=datetime.date.today() + datetime.timedelta(days=30),
        )

        sezioni = sezioni_menu(delegato)

        assert "Allowlist gruppi" in _etichette(sezioni, "Amministrazione")
        assert "Impostazioni" not in _etichette(sezioni, "Amministrazione")

    def test_cg_non_vede_allowlist_ne_amministrazione(self):
        from apps.organizzazione.models import Gruppo

        utente = _persona("cg@campania.agesci.it")
        gruppo = Gruppo.objects.create(codice="E0133", nome="AVELLINO 1")
        Ruolo.objects.create(utente=utente, tipo=Ruolo.Tipo.CG, gruppo=gruppo)

        sezioni = sezioni_menu(utente)

        assert not any(s.etichetta == "Amministrazione" for s in sezioni)


class TestIlMioGruppo:
    def test_cg_senza_gestione_gruppi_vede_il_mio_gruppo(self):
        from apps.organizzazione.models import Gruppo

        utente = _persona("cg@campania.agesci.it")
        gruppo = Gruppo.objects.create(codice="E0133", nome="AVELLINO 1")
        Ruolo.objects.create(utente=utente, tipo=Ruolo.Tipo.CG, gruppo=gruppo)

        sezioni = sezioni_menu(utente)

        etichette = _etichette(sezioni, "Anagrafica")
        assert "Il mio gruppo" in etichette
        assert "Gruppi" not in etichette

    def test_segreteria_non_vede_il_mio_gruppo(self):
        utente = _persona("segreteria@campania.agesci.it")
        Ruolo.objects.create(utente=utente, tipo=Ruolo.Tipo.SEGRETERIA)

        sezioni = sezioni_menu(utente)

        etichette = _etichette(sezioni, "Anagrafica")
        assert "Il mio gruppo" not in etichette
        assert "Gruppi" in etichette

    def test_cg_senza_gruppo_reale_non_vede_la_voce(self):
        # Caso limite difensivo: nessun ruolo CG con gruppo valorizzato.
        utente = _persona("senza-cg@campania.agesci.it")

        sezioni = sezioni_menu(utente)

        assert "Il mio gruppo" not in _etichette(sezioni, "Anagrafica")

    def test_cg_su_due_gruppi_mostra_una_voce_per_gruppo(self):
        # Caso raro (D-35 lo rende praticamente impossibile in pratica, dato
        # che il CG derivato su E9001 implica sempre RDZ, gia' coperto da
        # RUOLI_GESTIONE_GRUPPI), ma il ramo va comunque verificato: due ruoli
        # CG manuali su gruppi diversi non sono impediti dal modello dati.
        from apps.organizzazione.models import Gruppo

        utente = _persona("cg-doppio@campania.agesci.it")
        gruppo1 = Gruppo.objects.create(codice="E0133", nome="AVELLINO 1")
        gruppo2 = Gruppo.objects.create(codice="E0134", nome="AVELLINO 2")
        Ruolo.objects.create(utente=utente, tipo=Ruolo.Tipo.CG, gruppo=gruppo1)
        Ruolo.objects.create(utente=utente, tipo=Ruolo.Tipo.CG, gruppo=gruppo2)

        sezioni = sezioni_menu(utente)

        etichette = _etichette(sezioni, "Anagrafica")
        assert "Il mio gruppo — AVELLINO 1" in etichette
        assert "Il mio gruppo — AVELLINO 2" in etichette


class TestNoteSpeseInMenu:
    """D-65: la voce compare per un capo qualsiasi, non solo per chi ha un
    ruolo di gestione — a differenza delle altre, non passa da
    `consentito()`."""

    def test_capo_qualsiasi_vede_solo_la_voce_nota_spese(self):
        utente = _persona("mario.rossi@example.it", codice_socio="123456A")

        sezioni = sezioni_menu(utente)

        assert _etichette(sezioni, "Nota Spese") == ["Note spese"]

    def test_account_di_gruppo_senza_ruoli_non_vede_la_voce(self):
        utente = _persona("account.gruppo@example.it")

        sezioni = sezioni_menu(utente)

        assert "Nota Spese" not in _sezioni(sezioni)

    def test_segreteria_vede_la_voce_anche_senza_codice_socio(self):
        utente = _persona("segreteria@campania.agesci.it")
        Ruolo.objects.create(utente=utente, tipo=Ruolo.Tipo.SEGRETERIA)

        sezioni = sezioni_menu(utente)

        assert "Nota Spese" in _sezioni(sezioni)

    def test_capo_semplice_non_vede_le_funzioni_di_gestione(self):
        utente = _persona("mario.rossi@example.it", codice_socio="123456A")

        sezioni = sezioni_menu(utente)

        voci = _etichette(sezioni, "Nota Spese")
        assert "Verifica note spese" not in voci
        assert "Eventi" not in voci
        assert "Esporta note spese" not in voci

    def test_segreteria_vede_tutte_le_funzioni(self):
        utente = _persona("segreteria@campania.agesci.it")
        Ruolo.objects.create(utente=utente, tipo=Ruolo.Tipo.SEGRETERIA)

        sezioni = sezioni_menu(utente)

        voci = _etichette(sezioni, "Nota Spese")
        assert voci == [
            "Note spese",
            "Verifica note spese",
            "Eventi",
            "Esporta note spese",
        ]


class TestAssegnaIncaricoNonPiuInMenu:
    def test_cg_non_vede_piu_assegna_incarico(self):
        from apps.organizzazione.models import Gruppo

        utente = _persona("cg@campania.agesci.it")
        gruppo = Gruppo.objects.create(codice="E0133", nome="AVELLINO 1")
        Ruolo.objects.create(utente=utente, tipo=Ruolo.Tipo.CG, gruppo=gruppo)

        sezioni = sezioni_menu(utente)

        assert "Assegna incarico" not in _etichette(sezioni, "Anagrafica")

    def test_segreteria_non_vede_piu_assegna_incarico(self):
        utente = _persona("segreteria@campania.agesci.it")
        Ruolo.objects.create(utente=utente, tipo=Ruolo.Tipo.SEGRETERIA)

        sezioni = sezioni_menu(utente)

        assert "Assegna incarico" not in _etichette(sezioni, "Anagrafica")


class TestModuli:
    """Ogni modulo è una voce principale, senza una sezione «Moduli» che li contiene."""

    def test_segreteria(self):
        utente = _persona("segreteria@campania.agesci.it")
        Ruolo.objects.create(utente=utente, tipo=Ruolo.Tipo.SEGRETERIA)
        sezioni = sezioni_menu(utente)
        assert _sezioni(sezioni) == [
            "Anagrafica",
            "Formazione Capi",
            "Nota Spese",
            "Assemblee",
            "Amministrazione",
        ]
        assert _etichette(sezioni, "Formazione Capi") == ["Contributo Fo.Ca.", "Tirocinanti"]
        assert not any(s.link_diretto for s in sezioni)

    def test_una_sola_funzione_e_un_link_diretto(self):
        contributo = VoceMenu("Contributo", "/contributi/", "x")
        assert SezioneMenu("F", "x", [contributo], modulo=True).link_diretto == "/contributi/"
        assert SezioneMenu("F", "x", [contributo] * 2, modulo=True).link_diretto == ""
        assert SezioneMenu("Anagrafica", "x", [contributo]).link_diretto == ""


class TestSezioneDellaPagina:
    """Prefisso di URL più lungo, su un menu costruito a mano (senza database)."""

    FOCA = SezioneMenu("Formazione Capi", "x", [VoceMenu("C", "/contributi/campagne/", "x")])
    NOTA_SPESE = SezioneMenu(
        "Nota Spese", "x", [VoceMenu("Elenco", "/note-spese/elenco/", "x")], "/note-spese/"
    )
    AMMINISTRAZIONE = SezioneMenu(
        "Amministrazione", "x", [VoceMenu("I", "/note-spese/impostazioni/", "x")]
    )
    SEZIONI = [FOCA, NOTA_SPESE, AMMINISTRAZIONE]

    @pytest.mark.parametrize(
        ("percorso", "attesa"),
        [
            ("/contributi/campagne/", FOCA),
            ("/contributi/campagne/7/", FOCA),
            ("/note-spese/", NOTA_SPESE),
            ("/note-spese/elenco/", NOTA_SPESE),
            ("/note-spese/12/", NOTA_SPESE),
            ("/note-spese/impostazioni/", AMMINISTRAZIONE),
            ("/", None),
            ("/anagrafica/", None),
        ],
    )
    def test_prefisso_piu_lungo(self, percorso, attesa):
        assert sezione_della_pagina(self.SEZIONI, percorso) is attesa


class TestAccount:
    """Le voci sul proprio account stanno nel menu dell'avatar."""

    def test_non_e_nella_sidebar(self):
        utente = _persona("uno@example.it")
        assert "Account" not in [s.etichetta for s in sezioni_menu(utente)]
        assert [v.etichetta for v in sezione_account(utente).voci] == [
            "Le mie deleghe",
            "Le mie sessioni",
            "Sicurezza account",
        ]

    def test_deleghe_di_zona_solo_con_un_ruolo_diretto(self):
        diretto = _persona("segreteria@campania.agesci.it")
        ruolo = Ruolo.objects.create(utente=diretto, tipo=Ruolo.Tipo.SEGRETERIA)
        delegato = _persona("due@example.it")
        Delega.objects.create(
            delegante=diretto,
            delegato=delegato,
            ruolo=ruolo,
            data_fine=datetime.date.today() + datetime.timedelta(days=5),
        )
        assert sezione_account(diretto).voci[-1].etichetta == "Deleghe di Zona"
        assert sezione_account(delegato).voci[-1].etichetta == "Sicurezza account"

    def test_menu_e_breadcrumb_nella_pagina(self, client):
        client.force_login(_persona("uno@example.it"))
        risposta = client.get(reverse("accounts:sessioni_lista"))
        testo = risposta.content.decode()
        assert testo.count(">Le mie sessioni</a>") == 1
        assert "Account" in str(risposta.context["breadcrumb_items"])


class TestPaginaIniziale:
    """Il nome del modulo apre la sua pagina, una freccia a parte apre le voci."""

    def _pagina(self, client, percorso):
        utente = _persona("segreteria@campania.agesci.it")
        Ruolo.objects.create(utente=utente, tipo=Ruolo.Tipo.SEGRETERIA)
        Authenticator.objects.create(
            user=utente, type=Authenticator.Type.TOTP, data={"secret": "x"}
        )
        client.force_login(utente)
        return client.get(percorso).text

    def test_nome_e_freccia(self, client):
        html = self._pagina(client, reverse("note_spese:panoramica"))
        nome = 'class="ag-sidebar__nav-link flex-grow-1 active" title="Nota Spese"'
        assert f'<a href="/note-spese/" {nome} aria-current="page">' in html
        assert 'aria-label="Voci di Nota Spese"' in html
        assert "Panoramica</a>" not in html
        # Senza una pagina iniziale il nome apre e chiude le voci.
        assert 'aria-label="Voci di Anagrafica"' not in html

    def test_la_home_porta_alla_pagina_iniziale(self, client):
        html = self._pagina(client, "/")
        assert '<a href="/note-spese/">Nota Spese</a>' in html
        assert ">Assemblee</a>" not in html
