"""Nessun valore mandato a mano dà una pagina di errore: la prova di
`apps/core/tests/test_valori_ostili.py`, con gli oggetti del modulo."""

import datetime

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.core.tests.test_valori_ostili import LUNGO, NUL, _classe, _legge, _manda, _ostili, _pagine
from apps.organizzazione.models import Gruppo
from apps.pattuglie import mailing_list, persone, presenze
from apps.pattuglie.forms import RiunioneForm, righe
from apps.pattuglie.models import (
    Appuntamento,
    AreaIncarico,
    MailingList,
    MandatoPassato,
    Organo,
    PattugliaIncarico,
    SegretarioOrgano,
    TipoDocumento,
)
from apps.pattuglie.riunioni import punti_predefiniti

from .conftest import ANNO, crea_capo, crea_comitato, crea_incarico, richiesta
from .test_riunioni import DOMANI, capi, composizione_da_ieri, crea_riunione, eg  # noqa: F401

pytestmark = pytest.mark.django_db
OGGI = timezone.localdate()


@pytest.fixture
def mondo(client, segreteria, nomina, eg, capi, settings, tmp_path) -> dict:  # noqa: F811
    settings.MEDIA_ROOT = tmp_path
    client.force_login(segreteria)
    membro = crea_capo("3", "Carla", "F")
    crea_capo("4", "Dario")
    mandato = nomina(crea_comitato(diarchia=True), membro, "F")
    libero = crea_incarico(diarchia=True)
    delega = crea_incarico(
        "Rapporti con gli enti",
        area=AreaIncarico.DELEGHE,
        ruolo_tipo="",
        ruolo_branca="",
        pattuglia=PattugliaIncarico.MANUALE,
    )
    gruppo = Gruppo.objects.get(codice="E0133")
    tutoraggio = persone.assegna_tutor(richiesta(segreteria), membro, gruppo, OGGI)
    passato = MandatoPassato.objects.create(
        capo=membro,
        tipo="MCZ",
        dal=datetime.date(2018, 10, 1),
        al=datetime.date(2020, 9, 30),
    )
    svolta = crea_riunione(segreteria, eg)
    presenze.segna(segreteria, svolta, {"1": "P", "2": "A"})
    futura = crea_riunione(segreteria, eg, DOMANI)
    segretario = SegretarioOrgano.objects.create(organo=eg, capo=capi[0], dal=OGGI)
    mailing_list.assicura_liste()
    lista = MailingList.objects.first()
    return {
        "pk": {
            "organo": eg.pk,
            "incarico": libero.pk,
            "delega": delega.pk,
            "nomina": mandato.pk,
            "svolta": svolta.pk,
            "futura": futura.pk,
            "segretario": segretario.pk,
            "lista": lista.pk if lista else 0,
        },
        "validi": {
            "codice_socio": "4",
            "capo": "4",
            "gruppo": "E0133",
            "gruppo_servizio": "E0200",
            "tipo": "CONSIGLIO",
            "punti": "Uno\nDue",
            "titolo": "Riunione",
            "giorno": DOMANI.isoformat(),
            "ora_inizio": "20:00",
            "ora_fine": "22:00",
            "ora_apertura": "20:00",
            "ora_chiusura": "22:00",
            "ordine_del_giorno": "Uno",
            "nuova_fine": mandato.data_fine.isoformat(),
            "ultimo_giorno": OGGI.isoformat(),
            "data_inizio": OGGI.isoformat(),
            "data_fine": mandato.data_fine.isoformat(),
            "dal": OGGI.isoformat(),
            "al": OGGI.isoformat(),
            "id": str(tutoraggio.pk),
            "mandato": str(passato.pk),
            "delega": f"{delega.pk}:UNICO",
            "gruppi": "E0133",
            "nome": "Nome",
            "area": "SUPPORTO",
            "quante_persone": "UNA",
            "anno": str(ANNO),
            "crea": "ZONA",
        },
    }


def _oggetto(nome: str) -> str:
    """Quale oggetto indica `pk` in una pagina."""
    if nome.startswith("nomina_"):
        return "nomina"
    if nome.startswith("mailing_list"):
        return "lista"
    if nome == "segretario_revoca":
        return "segretario"
    if nome.startswith(("verbale", "presenze", "allegato")):
        return "svolta"
    if nome.startswith(("appuntamento", "convocazione")) and nome != "appuntamento_crea":
        return "futura"
    if nome.startswith("incarico") or nome in ("nomina", "durata", "cerca_capi"):
        return "incarico"
    return "organo"


@pytest.mark.parametrize("nome", sorted(_pagine(("pattuglie",))))
def test_nessun_errore_500(client, mondo, nome):
    classe, argomenti = _classe(nome)
    breve = nome.split(":")[1]
    percorso = {
        "token": "x",
        "allegato_pk": 1,
        "posto": "M",
        "formato": "word",
        "azione": "word",
        "tipo": TipoDocumento.values[0] if breve == "modello" else "riunione",
        "pk": "3" if breve == "persona" else mondo["pk"][_oggetto(breve)],
    }
    url = reverse(nome, kwargs={a: percorso[a] for a in argomenti})
    parametri, campi, _, legge_get = _legge(classe)
    azioni = sorted(getattr(classe, "azioni", {})) or [""]
    validi = {n: v for n, v in mondo["validi"].items() if n in parametri or n in campi}
    prove = [(azione, "", "") for azione in azioni]
    for azione in azioni:
        for campo in sorted(parametri | set(campi) - {"azione"}):
            prove += [(azione, campo, v) for v in _ostili(campi.get(campo))]
    difetti = {}
    for azione, campo, valore in prove:
        dati = validi | ({"azione": azione} if azione else {}) | ({campo: valore} if campo else {})
        for metodo in (client.get, client.post):
            if metodo == client.get and (azione or (campo and not legge_get)):
                continue
            if errore := _manda(metodo, url, dati):
                difetti.setdefault((metodo.__name__, azione, campo, errore), repr(valore[:12]))
    assert not difetti, "\n".join(f"{k} con {v}" for k, v in difetti.items())


def test_la_tabella_dei_tutor(client, mondo):
    url = reverse("pattuglie:revisione")
    base = {"azione": "tutor_salva", "E0133-tutor": "3", "E0133-dal": OGGI.isoformat()}
    for campo in ("tutor", "dal", "visto"):
        for valore in (NUL, LUNGO, "0001-01-01", "9999-12-31"):
            assert _manda(client.post, url, base | {f"E0133-{campo}": valore}) is None


def test_i_testi_del_verbale(client, mondo):
    pk = mondo["pk"]["svolta"]
    url = reverse("pattuglie:verbale", args=[pk])
    punto = Appuntamento.objects.get(pk=pk).punti.first()
    dati = {"ora_apertura": "20:00", "ora_chiusura": "22:00", f"testo_{punto.pk}": NUL}
    assert _manda(client.post, url, dati) is None


def test_un_punto_troppo_lungo_dice_quale():
    form = RiunioneForm({"ordine_del_giorno": "Uno\n" + "x" * 501})
    assert form.errors["ordine_del_giorno"][0].startswith("Punto 2: al massimo 500")
    assert righe("- Uno\n\n• Due") == ["Uno", "Due"]


def test_punti_predefiniti_troppo_lunghi_restano_quelli_di_prima(client, segreteria):
    organo = Organo.objects.get(tipo="CONSIGLIO")
    client.force_login(segreteria)
    risposta = client.post(
        reverse("pattuglie:modelli"), {"tipo": "CONSIGLIO", "punti": "x" * 501}, follow=True
    )
    assert "al massimo 500 caratteri" in risposta.content.decode()
    assert punti_predefiniti(organo)
