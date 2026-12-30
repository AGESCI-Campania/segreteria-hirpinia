"""Nessun valore mandato a mano deve dare una pagina di errore: a ogni pagina si
mandano valori impossibili, un parametro alla volta, con gli altri validi. I
parametri e le azioni si leggono dal codice delle viste, così una pagina nuova è
già compresa; va aggiunto qui solo l'oggetto che le serve, se manca."""

import datetime
import inspect
import re
import sys
from decimal import Decimal

import pytest
from allauth.mfa.models import Authenticator
from django import forms
from django.contrib.auth.hashers import make_password
from django.db import transaction
from django.urls import URLPattern, get_resolver, reverse
from django.utils import timezone

from apps.accounts.models import Delega, InvitoAttivazione, Ruolo, StatoUtente, TipoUtente, Utente
from apps.anagrafica.models import (
    BrancaUnita,
    Capo,
    CensimentoCapo,
    FunzioneIncarico,
    ImportazioneCSV,
    IncaricoEsterno,
    IncaricoUnita,
    OrigineIncarico,
)
from apps.assemblee import candidature, elenco, odg, programma, sedute, votazioni
from apps.assemblee.models import Assemblea, Seduta, SistemaVoto, TipoAssemblea
from apps.assemblee.tests.conftest import sedute_apribili  # noqa: F401
from apps.contributi.models import Campagna, Partecipazione, TipologiaCampo
from apps.core.models import TemplateEmail
from apps.note_spese.models import CategoriaSpesa, Evento, Localita, NotaSpese, TipoCalcolo
from apps.organizzazione.models import AllowlistGruppo, Gruppo, anno_scout_corrente
from apps.voto import codici, postazioni

APP = ("accounts", "anagrafica", "assemblee", "contributi", "core", "note_spese", "organizzazione")
NUL, LUNGO, ENORME = "\x00", "x" * 6000, "9" * 30
# Per i valori letti a mano, senza un form che li controlli. L'anno è uno che la colonna accetta e una data no.
ANNO_IMPOSSIBILE = "20000"
OSTILI = (NUL, "abc", "²", "-1", ANNO_IMPOSSIBILE, ENORME, LUNGO)
# Per i campi dei form bastano i valori che superano il controllo del loro tipo.
OSTILI_PER_TIPO = (
    (forms.DecimalField, ("NaN", "1e400", "-1")),
    (forms.IntegerField, ("-1", ANNO_IMPOSSIBILE, ENORME)),
    (forms.DateField, ("0001-01-01", "9999-12-31", "2026-02-30")),
    (forms.CharField, (NUL, LUNGO)),
    (forms.ModelChoiceField, (NUL, ENORME)),
)
# La nota spese accetta ogni operazione solo in un certo stato.
STATO_NOTA = {
    "note_spese:nota_prendi_in_carico": "INVIATA",
    "note_spese:nota_richiedi_integrazione": "IN_VERIFICA",
    "note_spese:nota_richiedi_conferma": "IN_VERIFICA",
    "note_spese:nota_approva": "IN_VERIFICA",
    "note_spese:nota_respingi": "IN_VERIFICA",
    "note_spese:nota_conferma_integrazione": "DA_INTEGRARE",
    "note_spese:nota_conferma_correzione": "DA_CONFERMARE",
    "note_spese:nota_autorizza_rdz": "APPROVATA",
    "note_spese:nota_liquida": "APPROVATA",
}
PARAMETRO = re.compile(r"""\b(GET|POST)(?:\.get(?:list)?\(\s*|\[)"(\w+)\"""")


def _pagine(applicazioni=(*APP, "voto")):
    for app in applicazioni:
        for chiave in get_resolver().namespace_dict[app][1].reverse_dict:
            if isinstance(chiave, str):
                yield f"{app}:{chiave}"


def _classe(nome: str):
    resolver = get_resolver().namespace_dict[nome.split(":")[0]][1]
    for pattern in resolver.url_patterns:
        if isinstance(pattern, URLPattern) and pattern.name == nome.split(":")[1]:
            return getattr(pattern.callback, "view_class", None), list(
                pattern.pattern.regex.groupindex
            )
    raise AssertionError(nome)


def _legge(classe) -> tuple[set[str], dict[str, forms.Field], set[str], bool]:
    """Parametri letti a mano, campi dei form, azioni riconosciute dalla vista, e
    se la vista legge anche la querystring."""
    parametri: set[str] = set()
    campi: dict[str, forms.Field] = {}
    azioni: set[str] = set()
    legge_get = False
    for base in classe.__mro__:
        if not base.__module__.startswith("apps."):
            continue
        sorgente = inspect.getsource(base)
        parametri |= {nome for _, nome in PARAMETRO.findall(sorgente)}
        legge_get |= "request.GET" in sorgente
        for riga in sorgente.splitlines():
            if re.search(r"\bazione\b", riga):
                azioni |= set(re.findall(r'"([a-z_]+)"', riga))
        modulo = sys.modules[base.__module__]
        azioni |= (
            set(getattr(modulo, "AZIONI_SEDUTA", ())) if "AZIONI_SEDUTA" in sorgente else set()
        )
        for nome_form in set(re.findall(r"\b\w*Form\b", sorgente)):
            campi |= getattr(getattr(modulo, nome_form, None), "base_fields", {})
    return parametri, campi, azioni - {"azione", "conferma"}, legge_get


def _ostili(campo: forms.Field | None) -> tuple[str, ...]:
    if campo is None:
        return OSTILI
    return next((v for tipo, v in OSTILI_PER_TIPO if isinstance(campo, tipo)), ())


@pytest.fixture
def mondo(client) -> dict:
    """Un oggetto di ogni tipo e l'account con cui si vede tutto."""
    anno = anno_scout_corrente()
    gruppo = Gruppo.objects.create(codice="E0133", nome="AVELLINO 1")
    altro = Gruppo.objects.create(codice="E0134", nome="AVELLINO 2")
    for codice, nome, cognome in (
        ("100001", "Mario", "Rossi"),
        ("100002", "Anna", "Bianchi"),
        ("100003", "Luca", "Verdi"),
    ):
        capo = Capo.objects.create(
            codice_socio=codice, nome=nome, cognome=cognome, email=f"{codice}@example.org"
        )
        CensimentoCapo.objects.create(capo=capo, anno_scout=anno, gruppo=gruppo)
    capo = Capo.objects.get(pk="100001")
    utente = Utente.objects.create(
        username="admin",
        email="admin@campania.agesci.it",
        tipo=TipoUtente.PERSONA,
        stato=StatoUtente.ATTIVO,
        codice_socio="100001",
    )
    ruolo = Ruolo.objects.create(utente=utente, tipo=Ruolo.Tipo.ADMIN)
    Authenticator.objects.create(user=utente, type=Authenticator.Type.TOTP, data={})
    client.force_login(utente)

    delegato = Utente.objects.create(
        username="d", email="d@example.org", tipo=TipoUtente.PERSONA, stato=StatoUtente.ATTIVO
    )
    delega = Delega.objects.create(
        delegante=utente,
        delegato=delegato,
        ruolo=ruolo,
        data_fine=timezone.localdate() + datetime.timedelta(days=9),
    )
    InvitoAttivazione.objects.create(
        email="nuovo@example.org", codice_hash=make_password("ABCDEFGH"), creato_da=utente
    )
    esterno = IncaricoEsterno.objects.create(
        capo=capo, anno_scout=anno, gruppo="NAPOLI 3", zona_regione="Napoli", funzione="FORMATORE"
    )
    incarico = IncaricoUnita.objects.create(
        capo=capo,
        anno_scout=anno,
        gruppo_servizio=gruppo,
        codice_unita="R1",
        branca=BrancaUnita.RS,
        funzione=FunzioneIncarico.CAPO_UNITA,
        origine=OrigineIncarico.MANUALE,
    )
    importazione = ImportazioneCSV.objects.create(utente=utente, anno_scout=anno, file="x.csv")
    voce = AllowlistGruppo.objects.create(codice_gruppo="E0133", email="g@example.org")

    oggi = timezone.localdate()
    campagna = Campagna.objects.create(
        anno=anno,
        budget=Decimal("1000"),
        data_inizio_inserimento=oggi - datetime.timedelta(days=5),
        data_fine_inserimento=oggi + datetime.timedelta(days=5),
    )
    tipologia = TipologiaCampo.objects.get(codice="CFM")
    partecipazione = Partecipazione.objects.create(
        campagna=campagna,
        capo=capo,
        gruppo=gruppo,
        tipologia=tipologia,
        data_inizio=campagna.finestra_associativa[0],
        data_fine=campagna.finestra_associativa[0],
        quota_versata=Decimal("50"),
        inserita_da=utente,
    )

    evento = Evento.objects.create(nome="Campo", data_inizio=oggi)
    Evento.objects.create(nome="Uscita", data_inizio=oggi)
    nota = NotaSpese.objects.create(
        beneficiario=capo, gruppo_censimento=gruppo, evento=evento, incarico=incarico
    )
    categoria = CategoriaSpesa.objects.filter(tipo_calcolo=TipoCalcolo.DOCUMENTALE).earliest("pk")
    riga_spesa = nota.righe.create(categoria=categoria, data=oggi, importo=Decimal("10"))
    localita = list(Localita.objects.all()[:2])

    assemblea = Assemblea.objects.create(
        tipo=TipoAssemblea.PRIMAVERILE,
        anno_scout=anno,
        sistema_voto=SistemaVoto.CATELLO,
        di_prova=True,
    )
    elenco.importa_elenco(assemblea, utente)
    aventi = list(assemblea.aventi_diritto.all())
    seduta = Seduta.objects.create(assemblea=assemblea, convocazione=1, data=oggi)
    sedute.apri_seduta(seduta, utente)
    codice = codici.emetti(seduta, aventi[0], utente)
    for avente in aventi:
        client.post(
            reverse("assemblee:presenza", args=[assemblea.pk, seduta.pk, avente.pk]),
            {"next": ""},
        )
    sedute.dichiara_costituita(seduta, utente)
    seduta.refresh_from_db()
    punto = odg.aggiungi_punto(assemblea, utente, "Elezioni")
    sottopunto = odg.aggiungi_sottopunto(punto, utente, "Comitato")
    posizione = candidature.aggiungi_posizione(
        assemblea, utente, incarico="Comitato", posti_indifferenti=2
    )
    candidatura = candidature.aggiungi_candidatura(posizione, utente, avente=aventi[1])
    votazione = votazioni.apri_votazione(
        seduta,
        utente,
        tipo="ELEZIONE",
        oggetto="Elezione",
        incarico="Comitato",
        posti=2,
        candidati=[aventi[1], "Pia Neri"],
    )
    riga = programma.aggiungi_riga(
        seduta, utente, inizio=datetime.time(9), fine=None, attivita="Accoglienza", punti=[]
    )
    postazione, _ = postazioni.crea(seduta, "Seggio 1", utente)

    pk_per_pagina = {
        "accounts:delega_revoca": delega.pk,
        "accounts:ruolo_revoca": ruolo.pk,
        "anagrafica:importazione_dettaglio": importazione.pk,
        "anagrafica:importazione_report": importazione.pk,
        "anagrafica:cessa_incarico": incarico.pk,
        "anagrafica:incarico_esterno_chiudi": esterno.pk,
        "organizzazione:allowlist_elimina": voce.pk,
        "core:template_email_modifica": TemplateEmail.objects.earliest("pk").pk,
    }
    return {
        "pk_per_pagina": pk_per_pagina,
        "percorso": {
            "codice": "E0133",
            "codice_socio": "100001",
            "seduta_pk": seduta.pk,
            "avente_pk": aventi[1].pk,
            "punto_pk": punto.pk,
            "sottopunto_pk": sottopunto.pk,
            "votazione_pk": votazione.pk,
            "riga_pk": {"assemblee": riga.pk, "note_spese": riga_spesa.pk},
            "nota_pk": nota.pk,
            "campagna_id": campagna.pk,
            "operatore_pk": 1,
            "incarico_pk": 1,
            "delega_pk": 1,
            "importazione_pk": 1,
            "path": "x.png",
            "pk": {
                "assemblee": assemblea.pk,
                "voto": assemblea.pk,
                "contributi": campagna.pk,
                "note_spese": nota.pk,
            },
        },
        "evento": evento.pk,
        "partecipazione": partecipazione.pk,
        "validi": {
            "conferma": "1",
            "email": "tizio@example.org",
            "email_delegato": "tizio@example.org",
            "email_istituzionale": "tizio@example.org",
            "data_fine": (oggi + datetime.timedelta(days=30)).isoformat(),
            "ruolo": str(ruolo.pk),
            "utente_id": str(delegato.pk),
            "tipo": "SEGRETERIA",
            "codice_socio": "100002",
            "beneficiario_codice_socio": "100002",
            "gruppo": altro.pk,
            "gruppo_servizio": "E0133",
            "zona_regione": "Zona Napoli",
            "codice_unita": "R2",
            "funzione": "CAPO_UNITA",
            "branca": "RS",
            "anno_scout": str(anno),
            "anno": str(anno + 1),
            "avente": str(aventi[2].pk),
            "posizione": str(posizione.pk),
            "candidatura": str(candidatura.pk),
            "punto": str(punto.pk),
            "sottopunto": str(sottopunto.pk),
            "riga": str(riga.pk),
            "titolo": "Titolo",
            "incarico": "Comitato",
            "incarico_altro": "Altro",
            "nome": "Seggio 2",
            "cognome": "Neri",
            "provenienza": "NON_NOTA",
            "posti": "1",
            "posti_maschili": "1",
            "posti_femminili": "1",
            "posti_indifferenti": "1",
            "oggetto": "Oggetto",
            "inizio": "10:00",
            "tipologia": str(tipologia.pk),
            "data_inizio": campagna.finestra_associativa[0].isoformat(),
            "luogo": "Avellino",
            "quota_versata": "50",
            "motivazione": "Motivo",
            "motivo": "Motivo",
            "causale": "Causale",
            "testo": "Testo",
            "evento": str(evento.pk),
            "categoria": str(categoria.pk),
            "data_spesa": oggi.isoformat(),
            "importo": "10",
            "localita_partenza": str(localita[0].pk) if localita else "",
            "localita_arrivo": str(localita[-1].pk) if localita else "",
            "budget": "100",
            "tetto_per_partecipazione": "50",
            "data_inizio_inserimento": oggi.isoformat(),
            "data_fine_inserimento": oggi.isoformat(),
            "anno_liquidazione": str(oggi.year),
            "data_liquidazione": oggi.isoformat(),
            "riferimento_bonifico": "CRO",
            "modalita_pagamento": "CONTANTI",
            "data_pagamento": oggi.isoformat(),
            "raggruppamento": "NESSUNO",
            "profilo_colonne": "MINIMO",
            "formato": "csv",
            "data_convocazione": oggi.isoformat(),
            "disattiva": str(postazione.pk),
            "codice": codice,
            "password1": "una-Password-lunga-9",
            "password2": "una-Password-lunga-9",
            "richiedente": "PRESIDENTE",
            "votazioni": str(votazione.pk),
            "posizioni": str(posizione.pk),
        },
    }


def _indirizzo(nome: str, argomenti: list[str], mondo: dict) -> str:
    app = nome.split(":")[0]
    kwargs = {}
    for argomento in argomenti:
        valore = mondo["percorso"][argomento]
        if isinstance(valore, dict):
            valore = valore.get(app, 1)
        kwargs[argomento] = valore
    if "pk" in kwargs:
        kwargs["pk"] = mondo["pk_per_pagina"].get(nome, kwargs["pk"])
        if nome.startswith("note_spese:evento"):
            kwargs["pk"] = mondo["evento"]
        if nome.startswith("contributi:partecipazione"):
            kwargs["pk"] = mondo["partecipazione"]
    return reverse(nome, kwargs=kwargs)


def _manda(metodo, url, dati) -> str | None:
    """L'eccezione non gestita, che in produzione è un errore 500. Ogni prova
    si annulla, così la successiva trova gli stessi oggetti."""
    try:
        with transaction.atomic():
            try:
                stato = metodo(url, dati).status_code
            finally:
                transaction.set_rollback(True)
    except Exception as errore:  # ogni eccezione qui è un difetto da elencare
        return f"{type(errore).__name__}: {str(errore)[:120]!r}"
    return f"stato {stato}" if stato >= 500 else None


@pytest.mark.django_db
@pytest.mark.parametrize("nome", sorted(_pagine()))
def test_nessun_errore_500(client, mondo, nome):
    classe, argomenti = _classe(nome)
    if classe is None:
        return
    url = _indirizzo(nome, argomenti, mondo)
    parametri, campi, azioni, legge_get = _legge(classe)
    if nome in STATO_NOTA:
        NotaSpese.objects.update(stato=STATO_NOTA[nome])
    difetti = {}
    validi = {n: v for n, v in mondo["validi"].items() if n in parametri or n in campi}
    prove = [("", "", ""), *((a, "", "") for a in sorted(azioni))]
    for azione in sorted(azioni) or [""]:
        for campo in sorted(parametri | set(campi) - {"azione"}):
            # Dove ci sono più azioni i campi dei form restano gli stessi.
            prove += [(azione, campo, v) for v in _ostili(campi.get(campo))]
    for azione, campo, valore in prove:
        dati = validi | ({"azione": azione} if azione else {}) | ({campo: valore} if campo else {})
        for metodo in (client.get, client.post):
            if metodo == client.get and (azione or (campo and not legge_get)):
                continue
            errore = _manda(metodo, url, dati)
            if errore:
                difetti.setdefault((metodo.__name__, azione, campo, errore), repr(valore[:12]))
    assert not difetti, "\n".join(f"{k} con {v}" for k, v in difetti.items())


@pytest.mark.django_db
@pytest.mark.parametrize("nome", ["account_login", "account_reset_password"])
def test_un_nul_nelle_pagine_di_accesso_e_un_404(client, nome):
    dati = {"login": NUL, "email": NUL, "password": NUL}
    assert client.post(reverse(nome), dati).status_code == 404


@pytest.mark.django_db
@pytest.mark.parametrize(
    "nome", [n for n in sorted(_pagine()) if {"codice", "codice_socio"} & set(_classe(n)[1])]
)
def test_un_nul_nel_percorso_e_un_404(client, mondo, nome):
    _, argomenti = _classe(nome)
    url = _indirizzo(nome, argomenti, mondo)
    for codice in ("E0133", "100001"):
        url = url.replace(f"/{codice}", "/%00")
    assert client.get(url).status_code in (404, 405)
    assert client.post(url).status_code == 404
