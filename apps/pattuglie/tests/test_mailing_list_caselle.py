"""Le caselle della Zona, iscritte a tutte le mailing list: alcune ricevono, altre
scrivono soltanto (D-74). Google è finto."""

import pytest
from django.core.exceptions import ValidationError

from apps.core.models import ImpostazioniPiattaforma, elenco_indirizzi
from apps.pattuglie import composizione, mailing_list
from apps.pattuglie.models import EsitoLista

from .conftest import crea_capo
from .test_mailing_list import (  # noqa: F401
    INDIRIZZO_EG,
    PROPRIETARIO,
    accendi,
    dopo,
    esce_dalla_pattuglia,
    google,
    in_eg,
    incarico_eg,
    lista_di,
    pattuglia_eg,
    senza_ora,
)

pytestmark = pytest.mark.django_db

UNO, DUE = "uno@example.net", "due@example.net"
ZONA = "zona@example.net"


def salva(*, ricevono="", solo_invio=""):
    impostazioni = ImpostazioniPiattaforma.corrente()
    impostazioni.mailing_list_caselle = ricevono
    impostazioni.mailing_list_caselle_solo_invio = solo_invio
    impostazioni.full_clean()
    impostazioni.save()


def consegne(google):  # noqa: F811
    gruppo = next(g for g in google.elenco.values() if g.indirizzo == INDIRIZZO_EG)
    return {m.indirizzo: (m.ruolo, m.consegna) for m in google.iscritti[gruppo.id].values()}


def test_elenco_indirizzi():
    assert elenco_indirizzi(" A@x.it,\r\nb@x.it;\n a@x.it ,") == ["a@x.it", "b@x.it"]
    assert elenco_indirizzi(" \n") == []


def test_in_tutte_le_liste(google):  # noqa: F811
    salva(ricevono=f"{UNO}\n{DUE}", solo_invio=ZONA)
    for lista in mailing_list.liste():
        caselle = {
            a.indirizzo: (a.ruolo, a.solo_invio, a.persone)
            for a in mailing_list.membri_attesi(lista).membri
        }
        assert caselle == {
            UNO: ("MEMBER", False, "Casella della Zona"),
            DUE: ("MEMBER", False, "Casella della Zona"),
            ZONA: ("MEMBER", True, "Casella della Zona"),
        }


def test_entrano_in_una_lista_gia_accesa(google, accendi, dopo):  # noqa: F811
    lista = accendi(pattuglia_eg(1))
    dopo(lambda: salva(ricevono=UNO, solo_invio=ZONA))
    assert consegne(google) == {
        PROPRIETARIO: ("OWNER", "NONE"),
        "p1@example.org": ("MEMBER", "ALL_MAIL"),
        UNO: ("MEMBER", "ALL_MAIL"),
        ZONA: ("MEMBER", "NONE"),
    }
    lista.refresh_from_db()
    assert lista.problema == ""
    google.diario.clear()
    assert mailing_list.aggiorna() == 0 and google.diario == []


def test_da_solo_invio_a_ricevere_e_ritorno(google, accendi, dopo):  # noqa: F811
    salva(solo_invio=ZONA)
    accendi(pattuglia_eg(1))
    google.diario.clear()
    dopo(lambda: salva(ricevono=ZONA))
    assert google.scritture == [("modifica", ZONA, "MEMBER", "ALL_MAIL")]
    google.diario.clear()
    dopo(lambda: salva(solo_invio=ZONA))
    assert google.scritture == [("modifica", ZONA, "MEMBER", "NONE")]
    assert consegne(google)[ZONA] == ("MEMBER", "NONE")


def test_di_notte_si_ricontrolla_che_non_riceva(google, accendi, monkeypatch):  # noqa: F811
    salva(solo_invio=ZONA)
    lista = accendi(pattuglia_eg(1))
    zona = google._trova(lista.gruppo_id, ZONA)
    google.modifica(lista.gruppo_id, zona, "MEMBER", "ALL_MAIL")
    senza_ora(monkeypatch)
    google.diario.clear()
    mailing_list.aggiorna_periodico()
    assert google.scritture == [("modifica", ZONA, "MEMBER", "NONE")]


def test_tolte_dalle_impostazioni_escono_senza_conferma(google, accendi, dopo):  # noqa: F811
    """Non contano fra le persone: la protezione guarda solo quelle."""
    salva(ricevono=f"{UNO}\n{DUE}", solo_invio=ZONA)
    lista = accendi(pattuglia_eg(1))
    dopo(salva)
    lista.refresh_from_db()
    assert not lista.da_riconfermare
    assert set(consegne(google)) == {PROPRIETARIO, "p1@example.org"}


def test_non_indeboliscono_la_protezione(google, accendi, dopo):  # noqa: F811
    """Con tre caselle in più, l'uscita di tutte le persone ferma ancora la lista."""
    salva(ricevono=f"{UNO}\n{DUE}", solo_invio=ZONA)
    lista = accendi(pattuglia_eg(1, 2))
    dopo(esce_dalla_pattuglia, 1, 2)
    lista.refresh_from_db()
    assert lista.da_riconfermare and "2 iscritti su 2" in lista.problema
    assert "p1@example.org" in google.membri_di(INDIRIZZO_EG)


def test_usata_anche_da_una_persona_riceve(google, accendi, nomina):  # noqa: F811
    salva(solo_invio=ZONA)
    in_eg(1)
    composizione.ricalcola_tutto()
    nomina(incarico_eg(), crea_capo("2", "Inca", email=ZONA))
    accendi(lista_di(branca="EG"))
    assert consegne(google)[ZONA] == ("MANAGER", "ALL_MAIL")


def test_il_proprietario_precedente_diventa_casella(google, accendi, dopo):  # noqa: F811
    accendi(pattuglia_eg(1))

    def cambia():
        ImpostazioniPiattaforma.objects.update(mailing_list_proprietario="nuova@example.org")
        salva(ricevono=PROPRIETARIO)

    dopo(cambia)
    assert consegne(google)[PROPRIETARIO] == ("MEMBER", "ALL_MAIL")
    assert consegne(google)["nuova@example.org"] == ("OWNER", "NONE")


def test_caselle_non_valide(google, accendi, segreteria):  # noqa: F811
    accendi(pattuglia_eg(1))
    for campi, motivo in (
        ({"ricevono": "non-un-indirizzo"}, "valido"),
        ({"ricevono": ZONA, "solo_invio": ZONA.upper()}, "un solo elenco"),
        ({"solo_invio": PROPRIETARIO}, "proprietario"),
        ({"ricevono": INDIRIZZO_EG}, "mailing list"),
    ):
        with pytest.raises(ValidationError, match=motivo):
            salva(**campi)
    # Gli indirizzi non finiscono negli esiti.
    assert "@" not in "".join(EsitoLista.objects.values_list("messaggio", flat=True))


def test_pagine(client, google, segreteria, accendi):  # noqa: F811
    client.force_login(segreteria)
    risposta = client.post(
        "/impostazioni/",
        {
            "sezione": "organi-di-zona",
            "modulo_pattuglie_attivo": "on",
            "mailing_list_dominio": "example.org",
            "mailing_list_proprietario": PROPRIETARIO,
            "mailing_list_caselle": f"{UNO.upper()}\r\n{DUE}",
            "mailing_list_caselle_solo_invio": ZONA,
        },
    )
    assert risposta.status_code == 302
    assert ImpostazioniPiattaforma.corrente().mailing_list_caselle == f"{UNO}\n{DUE}"
    lista = pattuglia_eg(1)
    pagina = f"/organi-di-zona/mailing-list/{lista.pk}/"
    assert "Scrive, non riceve" in client.get(f"{pagina}conferma/").text
    accendi(lista)
    testo = client.get(pagina).text
    assert "Scrive, non riceve" in testo and "Casella della Zona" in testo
