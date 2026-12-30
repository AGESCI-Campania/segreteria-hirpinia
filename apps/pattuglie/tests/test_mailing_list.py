"""Mailing list (D-74): chi ne fa parte, accensione, aggiornamenti, protezioni,
concorrenza, agganci e privacy. Google è finto, le persone inventate."""

import datetime
import logging

import pytest
from auditlog.models import LogEntry
from django.contrib.contenttypes.models import ContentType
from django.core import mail
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Ruolo
from apps.anagrafica.models import BrancaUnita, Capo, FunzioneIncarico, IncaricoUnita
from apps.core.models import ImpostazioniPiattaforma
from apps.pattuglie import composizione, google_gruppi, mailing_list, modulo, nomine, organigramma
from apps.pattuglie.google_gruppi import ErroreGoogle, GruppoSparito
from apps.pattuglie.models import (
    AssistenteInLista,
    EsitoLista,
    IscrittoLista,
    MailingList,
    NominaZona,
    Organo,
    Partecipazione,
    PattugliaIncarico,
    TipoLista,
    TurnoAggiornamento,
)

from .conftest import crea_capo, crea_comitato, crea_incarico, persona, richiesta
from .google_in_memoria import GoogleInMemoria
from .test_composizione import in_unita

pytestmark = pytest.mark.django_db

PROPRIETARIO = "liste@example.org"
INDIRIZZO_EG = "pattuglia.eg@example.org"
IERI = timezone.localdate() - datetime.timedelta(days=1)


@pytest.fixture
def google(monkeypatch, settings):
    finto = GoogleInMemoria()
    monkeypatch.setattr(google_gruppi, "ClientGruppi", finto)
    monkeypatch.setattr(mailing_list, "ATTESE_RILETTURA", (0,))
    settings.GRUPPI_SERVICE_ACCOUNT_JSON = "{}"
    ImpostazioniPiattaforma.objects.filter(pk=1).update(
        mailing_list_dominio="example.org", mailing_list_proprietario=PROPRIETARIO
    )
    mailing_list.assicura_liste()
    return finto


@pytest.fixture
def dopo(django_capture_on_commit_callbacks):
    """Esegue un'azione e ciò che parte dopo la transazione."""

    def _dopo(azione, *args):
        with django_capture_on_commit_callbacks(execute=True):
            return azione(*args)

    return _dopo


@pytest.fixture
def accendi(segreteria, dopo):
    def _accendi(lista):
        vista = mailing_list.anteprima(lista)
        dopo(mailing_list.accendi, richiesta(segreteria), lista, vista.firma)
        lista.refresh_from_db()
        return lista

    return _accendi


def lista_di(**filtro) -> MailingList:
    return MailingList.objects.get(organo=Organo.objects.get(**filtro))


def lista_capigruppo() -> MailingList:
    return MailingList.objects.get(tipo=TipoLista.CAPIGRUPPO)


def in_eg(numero, email=None):
    """Una persona in pattuglia E/G."""
    codice = str(numero)
    email = f"p{codice}@example.org" if email is None else email
    capo = crea_capo(codice, f"P{codice}", email=email)
    in_unita(capo, BrancaUnita.EG)
    return capo


def pattuglia_eg(*numeri) -> MailingList:
    for numero in numeri:
        in_eg(numero)
    composizione.ricalcola_tutto()
    return lista_di(branca="EG")


def esce_dalla_pattuglia(*numeri):
    capi = [str(n) for n in numeri]
    IncaricoUnita.objects.filter(capo__in=capi).update(cessato_il=timezone.now())
    composizione.ricalcola_tutto()


def incarico_eg():
    """L'incarico legato alla pattuglia E/G: chi lo ricopre ne è incaricato."""
    return crea_incarico(
        pattuglia=PattugliaIncarico.AUTORIZZAZIONI, organo=Organo.objects.get(branca="EG")
    )


def lista_capo(codice) -> Capo:
    return Capo.objects.get(pk=codice)


def ruoli(lista) -> dict[str, str]:
    return {a.indirizzo: a.ruolo for a in mailing_list.membri_attesi(lista).membri}


def senza_ora(monkeypatch):
    """Il controllo completo è dovuto a qualunque ora, anche se quello di ieri c'è."""
    monkeypatch.setattr(mailing_list, "ORA_CONTROLLO", 0)
    MailingList.objects.update(controllata_il=IERI)


# --- Chi ne fa parte --------------------------------------------------------


class TestChiNeFaParte:
    def test_pattuglia_con_incaricati_gestori(self, google, nomina):
        lista = pattuglia_eg(1, 2)
        assert mailing_list.membri_attesi(lista).gestori == []
        nomina(incarico_eg(), crea_capo("3", "Inca", email="inca@example.org"))
        assert ruoli(lista) == {
            "p1@example.org": "MEMBER",
            "p2@example.org": "MEMBER",
            "inca@example.org": "MANAGER",
        }

    def test_comitato_allargato_consiglio(self, google, nomina):
        voto = Partecipazione.CON_VOTO
        rdz = crea_comitato(
            "Responsabile", ruolo_tipo="RDZ", partecipa_comitato=voto, partecipa_consiglio=voto
        )
        nomina(rdz, crea_capo("1", "Rdz", email="rdz@example.org"))
        senza_voto = crea_comitato("Osservatore", partecipa_comitato=Partecipazione.SENZA_VOTO)
        nomina(senza_voto, crea_capo("2", "Oss", email="oss@example.org"))
        invitato = crea_incarico("Settore", invitato_allargato=True, ruolo_tipo="", ruolo_branca="")
        nomina(invitato, crea_capo("3", "Inv", email="inv@example.org"))
        comitato = {"rdz@example.org": "MANAGER", "oss@example.org": "MEMBER"}
        assert ruoli(lista_di(tipo="COMITATO")) == comitato
        assert ruoli(lista_di(tipo="ALLARGATO")) == comitato | {"inv@example.org": "MEMBER"}
        # L'RdZ approva anche dove non sarebbe componente.
        assert ruoli(lista_capigruppo()) == {"rdz@example.org": "MANAGER"}
        assert ruoli(lista_di(tipo="CONSIGLIO"))["rdz@example.org"] == "MANAGER"

    def _con_assistente(self):
        capogruppo = crea_capo("1", "Cg", email="cg@example.org")
        in_unita(capogruppo, BrancaUnita.ADULTI, funzione=FunzioneIncarico.CAPO_GRUPPO)
        ae = crea_capo("2", "Ae", email="ae@example.org")
        in_unita(ae, BrancaUnita.ADULTI, funzione=FunzioneIncarico.AE_GRUPPO)
        composizione.ricalcola_tutto()
        return ae

    def test_assistenti_di_gruppo_uno_per_uno(self, google, segreteria):
        self._con_assistente()
        consiglio = lista_di(tipo="CONSIGLIO")
        assert ruoli(consiglio) == ruoli(lista_capigruppo()) == {"cg@example.org": "MEMBER"}
        assert [aggiunto for _, aggiunto in mailing_list.assistenti_di_gruppo()] == [False]

        mailing_list.aggiungi_assistente(richiesta(segreteria), "2")
        mailing_list.aggiungi_assistente(richiesta(segreteria), "2")
        assert AssistenteInLista.objects.count() == 1
        assert "ae@example.org" in ruoli(consiglio)
        assert "ae@example.org" not in ruoli(lista_capigruppo())

        mailing_list.togli_assistente(richiesta(segreteria), "2")
        assert "ae@example.org" not in ruoli(consiglio)
        with pytest.raises(ValidationError):
            mailing_list.togli_assistente(richiesta(segreteria), "2")
        with pytest.raises(ValidationError):  # non è un Assistente
            mailing_list.aggiungi_assistente(richiesta(segreteria), "1")

    def test_assistente_in_consiglio_per_altro(self, google, nomina):
        ae = self._con_assistente()
        nomina(crea_incarico(partecipa_consiglio=Partecipazione.CON_VOTO), ae)
        assert "ae@example.org" in ruoli(lista_di(tipo="CONSIGLIO"))
        assert mailing_list.assistenti_di_gruppo() == []

    def test_indirizzi_doppi_mancanti_e_del_proprietario(self, google, nomina):
        in_eg(1, "Casa@Example.org")
        in_eg(2, "")
        in_eg(3, PROPRIETARIO.upper())
        lista = pattuglia_eg()
        nomina(incarico_eg(), crea_capo("4", "Inca", email="casa@example.org"))
        attesi = mailing_list.membri_attesi(lista)
        (unico,) = attesi.membri
        assert (unico.indirizzo, unico.ruolo) == ("casa@example.org", "MANAGER")
        assert {c.pk for c in unico.capi} == {"1", "4"}
        assert [c.pk for c in attesi.senza_email] == ["2"]
        assert attesi.proprietario.indirizzo == PROPRIETARIO

    def test_non_dipende_dal_ruolo_in_uso(self, google):
        lista = pattuglia_eg(1)
        assert ruoli(lista) == {"p1@example.org": "MEMBER"}


# --- Indirizzi e impostazioni ------------------------------------------------


class TestIndirizziEImpostazioni:
    def test_indirizzi_proposti(self, google):
        proposti = {mailing_list.indirizzo_di(x) for x in mailing_list.liste()}
        attesi = "comitato comitato.allargato consiglio capigruppo pattuglia.lc pattuglia.eg"
        assert proposti == {f"{n}@example.org" for n in (*attesi.split(), "pattuglia.rs")}

    @pytest.mark.parametrize(
        ("nome", "atteso"),
        [("Pattuglia Metodo è Vita", "pattuglia.metodo-e-vita"), ("Nautica", "pattuglia.nautica")],
    )
    def test_pattuglia_di_incarico(self, google, nome, atteso):
        organo = Organo(tipo="INCARICO", nome=nome)
        assert mailing_list.indirizzo_proposto(MailingList(organo=organo)) == atteso

    def test_si_sceglie_solo_prima(self, google, segreteria, accendi):
        lista, r = pattuglia_eg(1), richiesta(segreteria)
        for sbagliato in ("", "con spazio", "città", ".a", "postmaster", "liste", "consiglio"):
            with pytest.raises(ValidationError):
                mailing_list.imposta_indirizzo(r, lista, sbagliato)
        mailing_list.imposta_indirizzo(r, lista, " EG.Zona ")
        assert lista.indirizzo == "eg.zona@example.org"
        accendi(lista)
        with pytest.raises(ValidationError, match="prima di accendere"):
            mailing_list.imposta_indirizzo(r, lista, "altra")

    def test_dominio_e_proprietario(self, google, accendi):
        def valida(**campi):
            impostazioni = ImpostazioniPiattaforma.corrente()
            for nome, valore in campi.items():
                setattr(impostazioni, nome, valore)
            impostazioni.full_clean()

        for sbagliato in ("x@example.invalid", "x@sotto.example.org"):
            with pytest.raises(ValidationError):
                valida(mailing_list_proprietario=sbagliato)
        valida(
            mailing_list_dominio="example.invalid", mailing_list_proprietario="x@example.invalid"
        )
        accendi(pattuglia_eg(1))
        for campi in (
            {
                "mailing_list_dominio": "example.invalid",
                "mailing_list_proprietario": "x@example.invalid",
            },
            {"mailing_list_proprietario": ""},
            {"mailing_list_proprietario": INDIRIZZO_EG},
        ):
            with pytest.raises(ValidationError):
                valida(**campi)
        valida(mailing_list_proprietario="nuova@example.org")


# --- Accensione --------------------------------------------------------------


class TestAccensione:
    def test_impostazioni_prima_di_ogni_membro(self, google, accendi):
        lista = accendi(pattuglia_eg(1, 2))
        assert [c[0] for c in google.scritture] == ["crea", "imposta"] + ["aggiungi"] * 3
        assert google.scritture[2][1:] == (PROPRIETARIO, "OWNER", "NONE")
        assert google.valori[INDIRIZZO_EG].items() >= mailing_list.IMPOSTAZIONI_GRUPPO.items()
        assert google.membri_di(INDIRIZZO_EG) == {
            PROPRIETARIO: "OWNER",
            "p1@example.org": "MEMBER",
            "p2@example.org": "MEMBER",
        }
        assert lista.accesa and lista.problema == "" and lista.in_attesa_dal is None
        esito = lista.esiti.get()
        assert (esito.riuscito, esito.entrati) == (True, 3)

    def test_l_anteprima_non_scrive(self, google):
        lista = pattuglia_eg(1)
        vista = mailing_list.anteprima(lista)
        assert vista.stato == mailing_list.LIBERO and [a.indirizzo for a in vista.entrano] == [
            "p1@example.org"
        ]
        assert google.scritture == [] and google.elenco == {}

    def test_un_gruppo_fatto_a_mano_non_si_tocca(self, google, segreteria, accendi):
        a_mano = google.crea(INDIRIZZO_EG, "A mano", "di prima")
        google.metti(a_mano.id, "qualcuno@example.org")
        google.diario.clear()
        lista = pattuglia_eg(1)
        vista = mailing_list.anteprima(lista)
        assert vista.stato == mailing_list.OCCUPATO and not vista.confermabile
        with pytest.raises(ValidationError, match="già usato"):
            mailing_list.accendi(richiesta(segreteria), lista, vista.firma)
        assert google.scritture == [] and list(google.membri_di(INDIRIZZO_EG)) == [
            "qualcuno@example.org"
        ]
        mailing_list.imposta_indirizzo(richiesta(segreteria), lista, "eg.zona")
        assert accendi(lista).accesa

    def test_indirizzo_di_una_persona(self, google, accendi):
        """Google non dice di chi è: lo si scopre creando, e la lista torna spenta."""
        google.persone.add(INDIRIZZO_EG)
        lista = pattuglia_eg(1)
        assert mailing_list.anteprima(lista).stato == mailing_list.INCERTO
        accendi(lista)
        assert not lista.accesa and "scegline un altro" in lista.problema
        assert lista.gruppo_id == "" and google.elenco == {}

    @pytest.mark.parametrize("guasto", ["imposta", "aggiungi"])
    def test_interrotta_poi_ripresa(self, google, accendi, guasto):
        google.guasti[guasto] = ErroreGoogle("Google non risponde.")
        lista = accendi(pattuglia_eg(1))
        assert lista.accesa and lista.gruppo_id and lista.problema == "Google non risponde."
        assert google.membri_di(INDIRIZZO_EG) == {}
        assert (lista.impostazioni_applicate_il is None) == (guasto == "imposta")

        google.guasti.clear()
        google.diario.clear()
        assert mailing_list.aggiorna() == 1
        metodi = [c[0] for c in google.scritture]
        assert metodi == (["imposta"] if guasto == "imposta" else []) + ["aggiungi"] * 2
        assert len(google.elenco) == 1

    def test_creato_ma_la_risposta_si_perde(self, google, accendi):
        lista = pattuglia_eg(1)

        def perde(indirizzo):
            google.guasti.clear()
            segno = MailingList.objects.get(pk=lista.pk).segno
            google.crea(indirizzo, "x", f"Gestita ({segno})")
            raise ErroreGoogle("Google non risponde.")

        google.guasti["crea"] = perde
        accendi(lista)
        assert lista.gruppo_id == ""
        assert mailing_list.aggiorna() == 1
        lista.refresh_from_db()
        assert lista.gruppo_id in google.elenco and len(google.elenco) == 1
        assert "p1@example.org" in google.membri_di(INDIRIZZO_EG)

    def test_conferma_non_piu_valida(self, google, segreteria):
        lista = pattuglia_eg(1)
        firma = mailing_list.anteprima(lista).firma
        pattuglia_eg(2)
        with pytest.raises(ValidationError, match="cambiato"):
            mailing_list.accendi(richiesta(segreteria), lista, firma)
        assert google.scritture == []

    def test_senza_chiave_o_proprietario(self, google, segreteria, settings):
        lista = pattuglia_eg(1)
        ImpostazioniPiattaforma.objects.update(mailing_list_proprietario="")
        settings.GRUPPI_SERVICE_ACCOUNT_JSON = ""
        assert len(mailing_list.mancanze()) == 2
        with pytest.raises(ValidationError):
            mailing_list.anteprima(lista)
        with pytest.raises(ValidationError):
            mailing_list.accendi(richiesta(segreteria), lista, "x")
        assert google.diario == []

    def test_spegnere_e_riaccendere(self, google, segreteria, accendi, dopo):
        lista = accendi(pattuglia_eg(1, 2, 3))
        dopo(mailing_list.spegni, richiesta(segreteria), lista)
        google.diario.clear()
        dopo(esce_dalla_pattuglia, 1)
        assert google.diario == [] and "p1@example.org" in google.membri_di(INDIRIZZO_EG)

        lista.refresh_from_db()
        vista = mailing_list.anteprima(lista)
        assert vista.stato == mailing_list.ESISTE and vista.entrano == []
        assert vista.escono == [("P1 Prova", "p1@example.org")]
        accendi(lista)
        assert "p1@example.org" not in google.membri_di(INDIRIZZO_EG)
        assert "crea" not in {c[0] for c in google.scritture}

    def test_spenta_a_meta(self, google, segreteria, accendi):
        lista = pattuglia_eg(1, 2)
        google.guasti["aggiungi"] = lambda *dati: MailingList.objects.update(accesa=False)
        accendi(lista)
        assert list(google.membri_di(INDIRIZZO_EG)) == [PROPRIETARIO]
        assert not lista.accesa


# --- Aggiornamento -----------------------------------------------------------


class TestAggiornamento:
    def test_senza_differenze_non_chiama_google(self, google, accendi):
        accendi(pattuglia_eg(1, 2))
        google.diario.clear()
        assert mailing_list.aggiorna() == 0 and google.diario == []

    def test_adesso_senza_differenze_legge_e_basta(self, google, accendi, segreteria, dopo):
        lista = accendi(pattuglia_eg(1, 2))
        google.diario.clear()
        dopo(mailing_list.aggiorna_adesso, richiesta(segreteria), lista)
        assert google.diario and google.scritture == []

    def test_uscite_per_ultime(self, google, accendi, nomina, dopo):
        accendi(pattuglia_eg(1, 2, 3))
        google.diario.clear()

        def cambia():
            in_eg(4)
            nomina(incarico_eg(), lista_capo("2"))
            esce_dalla_pattuglia(1)

        dopo(cambia)
        assert [c[:2] for c in google.scritture] == [
            ("aggiungi", "p4@example.org"),
            ("modifica", "p2@example.org"),
            ("togli", "p1@example.org"),
        ]
        assert google.membri_di(INDIRIZZO_EG)["p2@example.org"] == "MANAGER"

    def test_controllo_notturno(self, google, accendi, monkeypatch):
        """Chi è aggiunto a mano esce, chi esce rientra, le impostazioni tornano."""
        lista = accendi(pattuglia_eg(1, 2, 3))
        google.metti(lista.gruppo_id, "intruso@example.org")
        google.esce(lista.gruppo_id, "p1@example.org")
        google.valori[INDIRIZZO_EG]["replyTo"] = "REPLY_TO_SENDER"
        google.diario.clear()
        assert mailing_list.aggiorna_periodico() == 0 and google.diario == []

        senza_ora(monkeypatch)
        assert mailing_list.aggiorna_periodico() == 1
        assert [c[:2] for c in google.scritture] == [
            ("imposta", INDIRIZZO_EG),
            ("aggiungi", "p1@example.org"),
            ("togli", "intruso@example.org"),
        ]
        assert google.scritture[0][2] == {"replyTo": "REPLY_TO_LIST"}
        assert set(google.membri_di(INDIRIZZO_EG)) == {
            PROPRIETARIO,
            *(f"p{n}@example.org" for n in (1, 2, 3)),
        }
        assert mailing_list.aggiorna_periodico() == 0  # una volta per notte

    def test_prima_delle_tre_no(self, google, accendi, monkeypatch):
        accendi(pattuglia_eg(1))
        senza_ora(monkeypatch)
        monkeypatch.setattr(mailing_list, "ORA_CONTROLLO", 25)
        google.diario.clear()
        assert mailing_list.aggiorna_periodico() == 0 and google.diario == []

    def test_nuovo_proprietario_prima_che_esca_il_vecchio(self, google, accendi, dopo):
        accendi(pattuglia_eg(1))
        google.diario.clear()
        impostazioni = ImpostazioniPiattaforma.corrente()
        impostazioni.mailing_list_proprietario = "nuova@example.org"
        dopo(impostazioni.save)
        assert google.scritture == [
            ("aggiungi", "nuova@example.org", "OWNER", "NONE"),
            ("togli", PROPRIETARIO),
        ]

    def test_indirizzo_rifiutato(self, google, accendi):
        google.rifiutati.add("p1@example.org")
        lista = accendi(pattuglia_eg(1, 2))
        assert lista.problema == "" and lista.esiti.get().rifiutati == 1
        assert "p2@example.org" in google.membri_di(INDIRIZZO_EG)
        stati = {
            r.atteso.indirizzo: r.rifiutato
            for r in mailing_list.righe_iscritti(lista, mailing_list.membri_attesi(lista))
        }
        assert stati == {"p1@example.org": True, "p2@example.org": False}
        google.diario.clear()
        assert mailing_list.aggiorna() == 0 and google.diario == []

    def test_proprietario_rifiutato(self, google, accendi):
        google.rifiutati.add(PROPRIETARIO)
        lista = accendi(pattuglia_eg(1))
        assert "proprietario" in lista.problema and google.membri_di(INDIRIZZO_EG) == {}

    def test_email_cambiata(self, google, accendi, dopo):
        accendi(pattuglia_eg(1, 2, 3))
        capo = lista_capo("1")
        capo.email = "nuova.p1@example.org"
        google.diario.clear()
        dopo(capo.save)
        assert [c[:2] for c in google.scritture] == [
            ("aggiungi", "nuova.p1@example.org"),
            ("togli", "p1@example.org"),
        ]


class TestAliasGmail:
    """`a.d.a@` e `ada@` sono la stessa casella: la persona deve restare."""

    def test_cambia_grafia(self, google, accendi, dopo):
        in_eg(1, "a.d.a@gmail.example.org")
        lista = accendi(pattuglia_eg(2, 3))
        capo = lista_capo("1")
        capo.email = "ada@gmail.example.org"
        google.diario.clear()
        dopo(capo.save)
        assert "togli" not in {c[0] for c in google.scritture}
        assert "a.d.a@gmail.example.org" in google.membri_di(INDIRIZZO_EG)
        lista.refresh_from_db()
        assert lista.problema == ""
        google.diario.clear()
        assert mailing_list.aggiorna() == 0 and google.diario == []

    def test_gia_presente_con_un_altra_grafia(self, google, accendi, monkeypatch):
        lista = accendi(pattuglia_eg(1, 2))
        google.metti(lista.gruppo_id, "a.d.a@gmail.example.org")
        in_eg(3, "ada@gmail.example.org")
        pattuglia_eg()
        assert mailing_list.aggiorna() == 1
        assert "a.d.a@gmail.example.org" in google.membri_di(INDIRIZZO_EG)
        senza_ora(monkeypatch)
        mailing_list.aggiorna_periodico()
        assert "a.d.a@gmail.example.org" in google.membri_di(INDIRIZZO_EG)

    def test_due_grafie_due_persone(self, google, accendi):
        in_eg(1, "a.d.a@gmail.example.org")
        in_eg(2, "ada@gmail.example.org")
        lista = accendi(pattuglia_eg())
        assert len(google.membri_di(INDIRIZZO_EG)) == 2 and lista.problema == ""
        assert mailing_list.aggiorna() == 0

    def test_se_l_id_non_si_riconosce_non_esce_nessuno(self, google, accendi):
        lista = accendi(pattuglia_eg(1, 2))
        google.metti(lista.gruppo_id, "a.d.a@gmail.example.org")
        google.guasti["membro"] = google_gruppi.IndirizzoRifiutato("x")
        in_eg(3, "ada@gmail.example.org")
        pattuglia_eg()
        mailing_list.aggiorna()
        lista.refresh_from_db()
        assert "non è stato tolto nessuno" in lista.problema
        assert "a.d.a@gmail.example.org" in google.membri_di(INDIRIZZO_EG)


# --- Protezioni --------------------------------------------------------------


class TestProtezioni:
    CASI = [
        (1, 1, True),
        (2, 1, False),
        (2, 2, True),
        (3, 1, False),
        (3, 2, True),
        (20, 10, False),
        (20, 11, True),
        (20, 20, True),
    ]

    @pytest.mark.parametrize(("quanti", "escono", "ferma"), CASI)
    def test_uscite(self, google, segreteria, accendi, quanti, escono, ferma):
        lista = accendi(pattuglia_eg(*range(1, quanti + 1)))
        google.diario.clear()
        esce_dalla_pattuglia(*range(1, escono + 1))
        for _ in range(3):
            mailing_list.aggiorna()
        lista.refresh_from_db()
        assert lista.da_riconfermare == ferma
        assert len(google.membri_di(INDIRIZZO_EG)) == 1 + quanti - (0 if ferma else escono)
        assert len(mail.outbox) == (1 if ferma else 0)
        if ferma:
            assert google.scritture == []
            assert mail.outbox[0].to == [segreteria.email]
            assert "@example.org" not in mail.outbox[0].body
            assert f"/mailing-list/{lista.pk}/" in mail.outbox[0].body
            assert lista.esiti.filter(riuscito=False).count() == 1
            accendi(lista)  # confermato
            assert len(google.membri_di(INDIRIZZO_EG)) == 1 + quanti - escono
            assert not lista.da_riconfermare and lista.avvisata_il is None

    @pytest.mark.parametrize(("quanti", "spariti", "ferma"), CASI)
    def test_spariti_da_google(self, google, accendi, monkeypatch, quanti, spariti, ferma):
        lista = accendi(pattuglia_eg(*range(1, quanti + 1)))
        for n in range(1, spariti + 1):
            google.esce(lista.gruppo_id, f"p{n}@example.org")
        senza_ora(monkeypatch)
        mailing_list.aggiorna_periodico()
        lista.refresh_from_db()
        assert lista.da_riconfermare == ferma
        assert len(google.membri_di(INDIRIZZO_EG)) == 1 + quanti - (spariti if ferma else 0)
        if ferma:
            accendi(lista)
            assert len(google.membri_di(INDIRIZZO_EG)) == 1 + quanti

    def test_la_conferma_vale_solo_per_chi_si_e_visto(self, google, segreteria, accendi, dopo):
        lista = accendi(pattuglia_eg(1, 2, 3, 4))
        esce_dalla_pattuglia(1, 2, 3)
        mailing_list.aggiorna()
        lista.refresh_from_db()
        firma = mailing_list.anteprima(lista).firma
        mailing_list.accendi(richiesta(segreteria), lista, firma)
        # Prima dell'aggiornamento se ne va anche l'ultimo.
        esce_dalla_pattuglia(4)
        mailing_list.aggiorna()
        lista.refresh_from_db()
        assert lista.da_riconfermare and len(google.membri_di(INDIRIZZO_EG)) == 5

    def test_gruppo_sparito(self, google, accendi, monkeypatch):
        lista = accendi(pattuglia_eg(1, 2))
        google.elimina_gruppo(lista.gruppo_id)
        for _ in range(2):
            senza_ora(monkeypatch)
            mailing_list.aggiorna_periodico()
        lista.refresh_from_db()
        assert google.elenco == {} and lista.problema == str(GruppoSparito())
        assert len(mail.outbox) == 1

    def test_gruppo_sparito_rifatto_a_mano(self, google, accendi, segreteria, monkeypatch):
        lista = accendi(pattuglia_eg(1, 2))
        google.elimina_gruppo(lista.gruppo_id)
        mailing_list.spegni(richiesta(segreteria), lista)
        lista.refresh_from_db()
        assert mailing_list.anteprima(lista).stato == mailing_list.SPARITO
        accendi(lista)
        assert len(google.membri_di(INDIRIZZO_EG)) == 3 and lista.problema == ""

    def test_senza_segreteria_avvisa_il_proprietario(self, google, segreteria, accendi):
        accendi(pattuglia_eg(1))
        Ruolo.objects.filter(utente=segreteria).update(attivo=False)
        esce_dalla_pattuglia(1)
        mailing_list.aggiorna()
        assert [m.to for m in mail.outbox] == [[PROPRIETARIO]]


# --- Concorrenza ---------------------------------------------------------------


class TestConcorrenza:
    def test_uno_solo_alla_volta(self, google, accendi):
        """Un secondo avvio durante il primo lascia il lavoro a chi ha il turno."""
        lista = accendi(pattuglia_eg(1, 2, 3))
        secondi = []

        def altro_avvio(*dati):
            google.guasti.clear()
            in_eg(5)
            composizione.ricalcola_tutto()
            secondi.append(mailing_list.aggiorna())

        in_eg(4)
        composizione.ricalcola_tutto()
        google.guasti["aggiungi"] = altro_avvio
        google.diario.clear()
        assert mailing_list.aggiorna() == 2
        assert secondi == [0]
        aggiunti = [c[1] for c in google.scritture]
        assert aggiunti == ["p4@example.org", "p5@example.org"]
        lista.refresh_from_db()
        assert lista.in_attesa_dal is None
        assert TurnoAggiornamento.objects.get().fino_al is None

    def test_prenotazione_scaduta(self, google, accendi):
        lista = accendi(pattuglia_eg(1, 2))
        in_eg(3)
        composizione.ricalcola_tutto()
        fra_poco = timezone.now() + datetime.timedelta(minutes=5)
        TurnoAggiornamento.objects.update(preso_da="altro", fino_al=fra_poco)
        assert mailing_list.aggiorna() == 0
        lista.refresh_from_db()
        assert lista.in_attesa_dal is not None

        TurnoAggiornamento.objects.update(fino_al=timezone.now())
        assert mailing_list.aggiorna_periodico() == 1
        assert "p3@example.org" in google.membri_di(INDIRIZZO_EG)

    def test_chi_perde_il_turno_si_ferma(self, google, accendi):
        lista = accendi(pattuglia_eg(1, 2))
        in_eg(3)
        in_eg(4)
        composizione.ricalcola_tutto()
        google.guasti["aggiungi"] = lambda *dati: TurnoAggiornamento.objects.update(
            preso_da="altro"
        )
        mailing_list.aggiorna()
        assert len(google.membri_di(INDIRIZZO_EG)) == 4  # solo il primo dei due
        lista.refresh_from_db()
        assert lista.in_attesa_dal is not None


# --- Agganci --------------------------------------------------------------------


class TestAgganci:
    @pytest.fixture
    def accesa(self, google, accendi):
        lista = accendi(pattuglia_eg(1, 2, 3))
        google.diario.clear()
        return lista

    def test_import_e_cessazione(self, google, accesa, dopo):
        dopo(pattuglia_eg, 4)
        assert "p4@example.org" in google.membri_di(INDIRIZZO_EG)
        dopo(esce_dalla_pattuglia, 4)
        assert "p4@example.org" not in google.membri_di(INDIRIZZO_EG)

    def test_nomina_e_cessazione(self, google, accesa, nomina, segreteria, dopo):
        capo = crea_capo("9", "Inca", email="inca@example.org")
        dopo(nomina, incarico_eg(), capo)
        assert google.membri_di(INDIRIZZO_EG)["inca@example.org"] == "MANAGER"
        dopo(nomine.cessa, richiesta(segreteria), NominaZona.objects.get())
        assert "inca@example.org" not in google.membri_di(INDIRIZZO_EG)

    def test_componente_a_mano(self, google, segreteria, accendi, dopo, nomina):
        incarico = crea_comitato("Nautica", pattuglia=PattugliaIncarico.MANUALE)
        incarico.nome_pattuglia = "Nautica"
        organigramma.salva_incarico(richiesta(segreteria), incarico)
        mailing_list.assicura_liste()
        dopo(nomina, incarico, crea_capo("8", "Inca", email="inca@example.org"))
        lista = accendi(lista_di(pk=incarico.organo_id))
        ada = crea_capo("9", "Ada", email="ada@example.org")
        dopo(composizione.aggiungi, segreteria, incarico.organo, ada)
        assert google.membri_di(lista.indirizzo)["ada@example.org"] == "MEMBER"
        dopo(composizione.togli, segreteria, incarico.organo, ada)
        assert "ada@example.org" not in google.membri_di(lista.indirizzo)

        # Pattuglia non più in attività: la lista resta com'è.
        Organo.objects.filter(pk=incarico.organo_id).update(attivo=False)
        google.diario.clear()
        MailingList.objects.update(in_attesa_dal=timezone.now())
        assert mailing_list.aggiorna_periodico() == 0 and google.diario == []

    def test_nomina_che_inizia_e_finisce_da_sola(self, google, accesa, nomina, capsys):
        nomina(incarico_eg(), crea_capo("9", "Inca", email="inca@example.org"))
        mailing_list.aggiorna()
        riga = NominaZona.objects.all()
        domani = timezone.localdate() + datetime.timedelta(days=1)
        riga.update(data_inizio=domani)
        call_command("pattuglie_periodico")
        assert "inca@example.org" not in google.membri_di(INDIRIZZO_EG)
        riga.update(data_inizio=timezone.localdate())
        call_command("pattuglie_periodico")
        assert "inca@example.org" in google.membri_di(INDIRIZZO_EG)
        assert "Mailing list aggiornate: 1" in capsys.readouterr().out

    def test_una_volta_per_transazione(self, google, accesa, dopo, monkeypatch):
        partenze = []
        monkeypatch.setattr(mailing_list, "aggiorna", lambda: partenze.append(1))
        dopo(pattuglia_eg, 4, 5, 6)
        assert partenze == [1]
        dopo(pattuglia_eg, 7)
        assert partenze == [1, 1]

    def test_transazione_annullata(self, google, accesa, dopo):
        def annulla():
            with pytest.raises(RuntimeError), transaction.atomic():
                pattuglia_eg(4)
                raise RuntimeError

        dopo(annulla)
        assert google.diario == []

    def test_l_accesso_di_un_utente_non_conta(self, google, accesa, segreteria, dopo, monkeypatch):
        partenze = []
        monkeypatch.setattr(mailing_list, "aggiorna", lambda: partenze.append(1))
        dopo(lambda: segreteria.save(update_fields=["last_login"]))
        assert partenze == []

    def test_un_errore_non_ferma_gli_altri_passi(self, google, accesa, monkeypatch, caplog):
        def guasto(**kwargs):
            raise RuntimeError("p1@example.org")

        monkeypatch.setattr(mailing_list, "aggiorna", guasto)
        with pytest.raises(BaseException):  # noqa: B017  (il comando esce con un errore)
            call_command("pattuglie_periodico")
        assert "p1@example.org" not in caplog.text

    def test_a_modulo_spento(self, google, accesa, segreteria, dopo):
        dopo(lambda: modulo.imposta(richiesta(segreteria), acceso=False))
        in_eg(4)
        google.diario.clear()
        assert mailing_list.aggiorna_periodico() == 0 and google.diario == []

    def test_senza_chiave_non_parte_nulla(self, settings, monkeypatch, dopo):
        def mai(*args):
            raise AssertionError("Nessuna chiamata a Google.")

        monkeypatch.setattr(google_gruppi, "ClientGruppi", mai)
        dopo(pattuglia_senza_liste)
        assert mailing_list.aggiorna_periodico() == 0


def pattuglia_senza_liste():
    in_eg(1)
    composizione.ricalcola_tutto()


# --- Permessi e privacy ----------------------------------------------------------


class TestPermessi:
    def _azioni(self, lista):
        return [
            lambda r: mailing_list.accendi(r, lista, "x"),
            lambda r: mailing_list.spegni(r, lista),
            lambda r: mailing_list.aggiungi_assistente(r, "1"),
            lambda r: mailing_list.togli_assistente(r, "1"),
        ]

    def test_solo_chi_gestisce_tutto(self, google):
        lista = pattuglia_eg(1)
        mcz = richiesta(persona("mcz@example.org", Ruolo.Tipo.MCZ))
        for azione in (
            *self._azioni(lista),
            lambda r: mailing_list.imposta_indirizzo(r, lista, "x"),
            lambda r: mailing_list.aggiorna_adesso(r, lista),
            mailing_list.controlla_collegamento,
        ):
            with pytest.raises(PermissionDenied):
                azione(mcz)
        assert google.diario == []

    def test_mai_impersonando(self, google, segreteria):
        r = richiesta(segreteria, impersonata=True)
        for azione in (
            *self._azioni(pattuglia_eg(1)),
            mailing_list.verifica_cambio_impostazioni,
        ):
            with pytest.raises(PermissionDenied):
                azione(r)
        assert google.diario == []


@pytest.mark.parametrize(
    "guasto",
    [
        ErroreGoogle("Google non risponde."),
        GruppoSparito(),
        RuntimeError("https://admin.googleapis.com/members/p1@example.org token-segreto"),
    ],
)
@pytest.mark.parametrize("metodo", ["cerca", "crea", "imposta", "aggiungi", "modifica", "togli"])
def test_nessun_indirizzo_in_log_esiti_e_audit(
    google, accendi, caplog, guasto, metodo, monkeypatch, nomina
):
    caplog.set_level(logging.DEBUG)
    lista = pattuglia_eg(1, 2, 3)
    if metodo in ("crea", "imposta", "aggiungi"):
        google.guasti[metodo] = guasto
        accendi(lista)
    else:
        accendi(lista)
        google.metti(lista.gruppo_id, "p99@example.org")
        nomina(incarico_eg(), lista_capo("2"))
        google.guasti[metodo] = guasto
        senza_ora(monkeypatch)
        mailing_list.aggiorna_periodico()
    lista.refresh_from_db()
    assert lista.problema

    tipi = ContentType.objects.get_for_models(MailingList, AssistenteInLista, IscrittoLista)
    testi = [caplog.text, lista.problema, *EsitoLista.objects.values_list("messaggio", flat=True)]
    testi += [f"{m.subject}{m.body}" for m in mail.outbox]
    voci = LogEntry.objects.filter(content_type__in=tipi.values())
    testi += [f"{v.object_repr} {v.changes}" for v in voci]
    for testo in testi:
        assert "p1@" not in testo and "p2@" not in testo and "p99@" not in testo
        assert "token-segreto" not in testo
    assert not voci.filter(content_type=tipi[IscrittoLista]).exists()


def test_auditlog_solo_le_decisioni(google, accendi):
    lista = accendi(pattuglia_eg(1))
    tipo = ContentType.objects.get_for_model(MailingList)
    voci = LogEntry.objects.filter(content_type=tipo, object_pk=str(lista.pk))
    campi = {campo for v in voci.exclude(action=LogEntry.Action.CREATE) for campo in v.changes}
    assert campi == {"accesa", "accesa_da", "accesa_il", "indirizzo"}


class TestIndirizziEsterni:
    """Google aggiunge gli indirizzi esterni al dominio senza dirne l'id."""

    def test_il_client_accetta_un_membro_senza_id(self):
        membro = google_gruppi._membro({"email": "Uno@Example.com", "role": "MEMBER"})
        assert membro.id == "" and membro.indirizzo == "uno@example.com"

    def test_entrano_tutti_al_primo_giro(self, google, accendi):
        for n in range(3):
            in_eg(50 + n, email=f"capo{n}@example.com")
        eg = accendi(pattuglia_eg())
        righe = eg.iscritti.filter(indirizzo__startswith="capo")
        assert righe.count() == 3 and all(r.google_id for r in righe)

    def test_se_google_non_li_mostra_nessuno_esce(self, google, accendi, monkeypatch):
        eg = accendi(pattuglia_eg(1))
        google.iscritti[eg.gruppo_id]["estraneo"] = google_gruppi.Membro(
            "estraneo", "vecchio@example.com", "MEMBER"
        )
        in_eg(51, email="nuovo@example.com")
        composizione.ricalcola_tutto()
        monkeypatch.setattr(mailing_list._Aggiornamento, "_rileggi", _mai_visti)
        mailing_list.aggiorna(notturno=True)
        indirizzi = {m.indirizzo for m in google.membri(eg.gruppo_id)}
        assert {"nuovo@example.com", "vecchio@example.com"} <= indirizzi


def _mai_visti(giro):
    giro.non_riconosciuti += len(giro.da_rileggere)


class TestEsclusi:
    @pytest.fixture
    def eg(self, google):
        in_eg(51, email="uscito@example.com")
        return pattuglia_eg(1)

    def _dentro(self, google, eg):
        return "uscito@example.com" in {m.indirizzo for m in google.membri(eg.gruppo_id)}

    def test_esce_resta_fuori_e_rientra(self, google, accendi, dopo, segreteria, eg):
        accendi(eg)
        assert self._dentro(google, eg)
        dopo(mailing_list.escludi, richiesta(segreteria), eg, "51")
        assert not self._dentro(google, eg)
        dopo(composizione.ricalcola_tutto)
        mailing_list.aggiorna(notturno=True)
        assert not self._dentro(google, eg)
        dopo(mailing_list.riammetti, richiesta(segreteria), eg, "51")
        assert self._dentro(google, eg)
        assert eg.esclusi.get().riammesso_da == segreteria

    def test_vale_solo_per_quella_lista(self, google, segreteria, eg):
        mailing_list.escludi(richiesta(segreteria), eg, "51")
        altre = MailingList.objects.exclude(pk=eg.pk)
        assert not any(altra.esclusi.exists() for altra in altre)
        with pytest.raises(ValidationError, match="non fa parte"):
            mailing_list.escludi(richiesta(segreteria), eg, "51")

    def test_permessi(self, google, segreteria, eg):
        with pytest.raises(PermissionDenied):
            mailing_list.escludi(richiesta(segreteria, impersonata=True), eg, "51")
        with pytest.raises(PermissionDenied):
            mailing_list.escludi(richiesta(persona("altro@example.it")), eg, "51")

    def test_dalla_pagina(self, google, client, segreteria, eg):
        client.force_login(segreteria)
        url = f"/organi-di-zona/mailing-list/{eg.pk}/"
        client.post(f"{url}esclusi/", {"codice_socio": "51"})
        assert "Esclusi su richiesta" in client.get(url).content.decode()
        client.post(f"{url}esclusi/", {"codice_socio": "51", "azione": "riammetti"})
        assert "Esclusi su richiesta" not in client.get(url).content.decode()
