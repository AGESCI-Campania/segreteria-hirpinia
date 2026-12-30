"""Le pagine delle mailing list (D-74): permessi, contenuto e pulsanti."""

import datetime

import pytest
import requests
from allauth.mfa.models import Authenticator
from django.core.exceptions import PermissionDenied
from django.urls import reverse

from apps.accounts.models import Delega, Ruolo
from apps.core.menu import sezioni_menu
from apps.core.models import ImpostazioniPiattaforma
from apps.organizzazione.models import Gruppo
from apps.pattuglie import composizione, documenti, mailing_list, modulo
from apps.pattuglie.google_gruppi import ErroreGoogle
from apps.pattuglie.models import MailingList

from .conftest import crea_capo, persona, richiesta
from .test_mailing_list import (  # noqa: F401  (fixture)
    INDIRIZZO_EG,
    PROPRIETARIO,
    accendi,
    dopo,
    esce_dalla_pattuglia,
    google,
    incarico_eg,
    lista_capigruppo,
    lista_capo,
    lista_di,
    pattuglia_eg,
)
from .test_ruolo_in_uso import passa_a

pytestmark = pytest.mark.django_db
Tipo = Ruolo.Tipo
IMPOSTAZIONI = reverse("core:impostazioni")


def pagine(lista) -> dict[str, tuple[str, str]]:
    """Nome → metodo e indirizzo."""
    nomi = {
        "mailing_list_lista": "get",
        "mailing_list_conferma": "get",
        "mailing_list_indirizzo": "post",
        "mailing_list_spegni": "post",
        "mailing_list_aggiorna": "post",
        "mailing_list_assistenti": "post",
    }
    elenco = {n: (m, reverse(f"pattuglie:{n}", args=[lista.pk])) for n, m in nomi.items()}
    elenco["conferma"] = ("post", elenco["mailing_list_conferma"][1])
    elenco["mailing_list"] = ("get", reverse("pattuglie:mailing_list"))
    elenco["collegamento"] = ("post", reverse("pattuglie:mailing_list_collegamento"))
    return elenco


def stati(client, lista) -> set[int]:
    return {getattr(client, m)(url).status_code for m, url in pagine(lista).values()}


def con_ruolo(tipo):
    campi = {}
    if tipo == Tipo.CG:
        campi["gruppo"] = Gruppo.objects.get_or_create(codice="E0133")[0]
    if tipo == Tipo.IABZ:
        campi["branca"] = "EG"
    if tipo == Tipo.ISZ:
        campi["settore"] = "PC"
    utente = persona("prova@campania.agesci.it")
    Ruolo.objects.create(utente=utente, tipo=tipo, **campi)
    Authenticator.objects.create(user=utente, type=Authenticator.Type.TOTP, data={})
    return utente


class TestPermessi:
    @pytest.mark.parametrize("tipo", list(Tipo))
    def test_ogni_ruolo_su_ogni_pagina(self, client, google, tipo):  # noqa: F811
        lista = pattuglia_eg(1)
        client.force_login(con_ruolo(tipo))
        if tipo in (Tipo.ADMIN, Tipo.SEGRETERIA, Tipo.RDZ):
            assert stati(client, lista) == {200, 302}
        else:
            assert stati(client, lista) == {403}
            assert google.diario == []

    def test_anonimo(self, client, google):  # noqa: F811
        for metodo, url in pagine(lista_capigruppo()).values():
            risposta = getattr(client, metodo)(url)
            assert risposta.status_code == 302 and "login" in risposta["Location"]

    def test_conta_il_ruolo_in_uso(self, client, google):  # noqa: F811
        utente = con_ruolo(Tipo.SEGRETERIA)
        Ruolo.objects.create(
            utente=utente, tipo=Tipo.CG, gruppo=Gruppo.objects.get_or_create(codice="E0133")[0]
        )
        client.force_login(utente)
        pagina = reverse("pattuglie:mailing_list")
        assert client.get(pagina).status_code == 200
        passa_a(client, utente, Tipo.CG)
        assert client.get(pagina).status_code == 403

    def test_modulo_spento(self, client, google, segreteria):  # noqa: F811
        lista = lista_capigruppo()
        modulo.imposta(richiesta(segreteria), acceso=False)
        client.force_login(segreteria)
        assert stati(client, lista) == {404}

    def test_impersonando_non_si_accende(self, client, google, segreteria):  # noqa: F811
        lista = pattuglia_eg(1)
        firma = mailing_list.anteprima(lista).firma
        client.force_login(segreteria)
        sessione = client.session
        sessione["hijack_history"] = [str(con_ruolo(Tipo.ADMIN).pk)]
        sessione.save()
        url = pagine(lista)["conferma"][1]
        assert "preclusa" in client.post(url, {"firma": firma}, follow=True).text
        lista.refresh_from_db()
        assert not lista.accesa and google.scritture == []

    def test_non_per_delega(self, client, google, segreteria):  # noqa: F811
        lista = pattuglia_eg(1)
        delegato = persona("delegato@campania.agesci.it")
        Delega.objects.create(
            delegante=segreteria,
            delegato=delegato,
            ruolo=segreteria.ruoli.get(),
            data_fine=datetime.date.today() + datetime.timedelta(days=30),
        )
        client.force_login(delegato)
        assert client.get(reverse("pattuglie:panoramica")).status_code == 200
        assert stati(client, lista) == {403}
        assert client.get(reverse("pattuglie:modelli")).status_code == 403
        with pytest.raises(PermissionDenied):
            documenti.salva_modello(delegato, "VERBALE", b"")

    def test_si_aprono_da_impostazioni(self, client, google, segreteria):  # noqa: F811
        lista = pattuglia_eg(1)
        MailingList.objects.filter(pk=lista.pk).update(accesa=True, problema="X")
        assert not {"Mailing list", "Modelli", "Panoramica"} & {
            v.etichetta for s in sezioni_menu(segreteria) for v in s.voci
        }
        client.force_login(segreteria)
        impostazioni = client.get(reverse("core:impostazioni")).text
        assert "Attive: 1." in impostazioni and "Con un problema: 1." in impostazioni
        for nome, argomenti in (
            ("mailing_list", []),
            ("modelli", []),
            ("mailing_list_lista", [lista.pk]),
        ):
            indirizzo = reverse(f"pattuglie:{nome}", args=argomenti)
            pagina = client.get(indirizzo)
            etichette = [v["label"] for v in pagina.context["breadcrumb_items"]]
            assert "Amministrazione" in etichette and "Impostazioni" in etichette, nome
            assert pagina.context["sezione_menu_aperta"] == "Amministrazione"
            if not argomenti:
                assert indirizzo in impostazioni


class TestPagine:
    def test_dall_elenco_all_accensione(
        self, client, google, segreteria, django_capture_on_commit_callbacks  # noqa: F811
    ):
        lista = pattuglia_eg(1, 2)
        client.force_login(segreteria)
        elenco = client.get(reverse("pattuglie:mailing_list")).text
        assert "Spenta" in elenco and INDIRIZZO_EG in elenco and "p1@example.org" not in elenco

        url = pagine(lista)
        client.post(url["mailing_list_indirizzo"][1], {"nome": "eg.zona"})
        pagina = client.get(url["mailing_list_lista"][1]).text
        assert "eg.zona@example.org" in pagina and "p1@example.org" in pagina
        assert "non ha incaricati" in pagina

        anteprima = client.get(url["conferma"][1])
        assert "Entrano (2)" in anteprima.text and google.scritture == []
        with django_capture_on_commit_callbacks(execute=True):
            client.post(url["conferma"][1], {"firma": anteprima.context["vista"].firma})
        assert len(google.membri_di("eg.zona@example.org")) == 3
        pagina = client.get(url["mailing_list_lista"][1]).text
        assert "Accesa" in pagina and "Aggiorna adesso" in pagina and "Riuscito" in pagina
        assert "p1@example.org" not in client.get(reverse("pattuglie:mailing_list")).text

        pagina = client.post(url["mailing_list_spegni"][1], follow=True).text
        assert "resta su Google" in pagina and "Riaccendi" in pagina

    def test_lista_ferma(self, client, google, accendi, segreteria):  # noqa: F811
        lista = accendi(pattuglia_eg(1))
        esce_dalla_pattuglia(1)
        mailing_list.aggiorna()
        client.force_login(segreteria)
        assert "Controlla e conferma" in client.get(pagine(lista)["mailing_list_lista"][1]).text
        assert "Escono (1)" in client.get(pagine(lista)["mailing_list_conferma"][1]).text

    def test_senza_chiave(self, client, segreteria):
        mailing_list.assicura_liste()
        lista = lista_di(branca="EG")
        client.force_login(segreteria)
        testo = client.get(reverse("pattuglie:mailing_list"), follow=True).text
        assert "manca la chiave" in testo and "manca il proprietario" in testo
        assert "Accendi…" not in client.get(pagine(lista)["mailing_list_lista"][1]).text
        for nome in ("conferma", "mailing_list_aggiorna", "collegamento"):
            assert "manca la chiave" in client.post(pagine(lista)[nome][1], follow=True).text
        assert not MailingList.objects.filter(accesa=True).exists()

    def test_errori_di_google(self, client, google, segreteria, monkeypatch):  # noqa: F811
        lista = pattuglia_eg(1)
        client.force_login(segreteria)
        google.guasti["cerca"] = ErroreGoogle("Google non risponde.")
        for metodo in ("get", "post"):
            risposta = getattr(client, metodo)(pagine(lista)["conferma"][1], follow=True)
            assert risposta.status_code == 200 and "Google non risponde." in risposta.text
        collegamento = pagine(lista)["collegamento"][1]
        assert "funziona" in client.post(collegamento, follow=True).text
        google.guasti["controlla"] = RuntimeError("p1@example.org")
        assert "imprevisto" in client.post(collegamento, follow=True).text

    def test_assistenti(self, client, google, segreteria):  # noqa: F811
        from apps.anagrafica.models import BrancaUnita, FunzioneIncarico

        from .test_composizione import in_unita

        ae = crea_capo("7", "Pio", email="pio@example.org")
        in_unita(ae, BrancaUnita.ADULTI, funzione=FunzioneIncarico.AE_GRUPPO)
        composizione.ricalcola_tutto()
        url = pagine(lista_di(tipo="CONSIGLIO"))
        client.force_login(segreteria)
        dati = {"codice_socio": "7", "azione": "aggiungi"}
        pagina = client.post(url["mailing_list_assistenti"][1], dati, follow=True).text
        assert "Pio Prova è nella lista" in pagina and "pio@example.org" in pagina
        pagina = client.post(
            url["mailing_list_assistenti"][1], {**dati, "azione": "togli"}, follow=True
        ).text
        assert "non è più nella lista" in pagina and "pio@example.org" not in pagina


class TestPaginaDellaPattuglia:
    def test_chi_vede_che_cosa(self, client, google, accendi, nomina, segreteria):  # noqa: F811
        lista = pattuglia_eg(1, 2)
        inca, ada = persona("inca@example.org"), persona("ada@example.org")
        capo = crea_capo("9", "Inca", email="inca@example.org")
        capo.utente = inca
        capo.save()
        nomina(incarico_eg(), capo)
        componente = lista_capo("1")
        componente.utente = ada
        componente.save()
        pagina = reverse("pattuglie:organo", args=[lista.organo_id])
        client.force_login(segreteria)
        assert INDIRIZZO_EG not in client.get(pagina).text  # ancora spenta
        accendi(lista)

        for utente, iscritti in ((segreteria, True), (inca, True), (ada, False)):
            client.force_login(utente)
            testo = client.get(pagina).text
            assert INDIRIZZO_EG in testo
            assert ("Mostra gli iscritti" in testo) == iscritti
            assert "p2@example.org" not in testo
        client.force_login(con_ruolo(Tipo.MCZ))
        assert INDIRIZZO_EG not in client.get(pagina).text


class TestImpostazioni:
    def _dati(self, **altri):
        return {
            "sezione": "organi-di-zona",
            "modulo_pattuglie_attivo": "on",
            "mailing_list_dominio": "example.org",
            "mailing_list_proprietario": PROPRIETARIO,
            **altri,
        }

    def test_si_salvano(self, client, google, segreteria):  # noqa: F811
        client.force_login(segreteria)
        dati = self._dati(mailing_list_proprietario="Nuova@example.org")
        assert client.post(IMPOSTAZIONI, dati).status_code == 302
        assert ImpostazioniPiattaforma.corrente().mailing_list_proprietario == "nuova@example.org"
        risposta = client.post(IMPOSTAZIONI, self._dati(mailing_list_proprietario="x@example.net"))
        assert risposta.status_code == 200 and "Deve essere una casella" in risposta.text

    def test_impersonando_non_si_cambia_il_proprietario(
        self, client, google, segreteria  # noqa: F811
    ):
        client.force_login(segreteria)
        sessione = client.session
        sessione["hijack_history"] = [str(con_ruolo(Tipo.ADMIN).pk)]
        sessione.save()
        dati = self._dati(mailing_list_proprietario="nuova@example.org")
        assert client.post(IMPOSTAZIONI, dati).status_code == 403
        assert ImpostazioniPiattaforma.corrente().mailing_list_proprietario == PROPRIETARIO


def test_google_e_irraggiungibile():
    """La fixture automatica di `conftest.py` vale per tutto il modulo."""
    with pytest.raises(AssertionError, match="Google"):
        requests.get("https://admin.googleapis.com/", timeout=1)
