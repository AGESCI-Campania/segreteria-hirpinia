"""Interruttori dei moduli Assemblee, Nota Spese e Contributo Fo.Ca. (D-79)."""

import datetime
from decimal import Decimal
from io import StringIO

import pytest
from allauth.mfa.models import Authenticator
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.test import RequestFactory
from django.urls import NoReverseMatch, get_resolver, reverse
from django.utils import timezone

from apps.accounts.inviti import crea_invito
from apps.accounts.models import Delega, Ruolo, StatoUtente, TipoUtente, Utente
from apps.anagrafica.models import Capo
from apps.assemblee.models import Assemblea, Seduta, TipoVotazione, Votazione
from apps.contributi.models import Campagna, StatoCampagna
from apps.core import moduli
from apps.core.da_fare import _assemblee, _contributo, _note_spese
from apps.core.impostazioni import template_email_in_uso
from apps.core.menu import sezioni_menu
from apps.core.models import ImpostazioniPiattaforma
from apps.note_spese.models import Evento, NotaSpese, StatoNota
from apps.organizzazione.models import Gruppo

pytestmark = pytest.mark.django_db

PAGINA = "/impostazioni/"
SEZIONI = {
    moduli.ASSEMBLEE: "assemblee",
    moduli.NOTE_SPESE: "nota-spese",
    moduli.CONTRIBUTO: "contributo-foca",
}
tutti = pytest.mark.parametrize("modulo", moduli.MODULI, ids=lambda m: m.titolo)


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


@pytest.fixture
def segreteria():
    return _persona("segreteria", Ruolo.Tipo.SEGRETERIA)


def _richiesta(utente):
    richiesta = RequestFactory().post(PAGINA)
    richiesta.user = utente
    return richiesta


def _spegni(modulo):
    ImpostazioniPiattaforma.corrente()
    ImpostazioniPiattaforma.objects.update(**{modulo.campo: False})


def _voci(utente):
    return {v.etichetta for s in sezioni_menu(utente) for v in s.voci} | {
        s.etichetta for s in sezioni_menu(utente)
    }


def _campagna(stato=StatoCampagna.APERTA):
    return Campagna.objects.create(
        anno=2026,
        budget=Decimal("1000.00"),
        tetto_per_partecipazione=Decimal("50.00"),
        data_inizio_inserimento=datetime.date(2025, 10, 1),
        data_fine_inserimento=datetime.date(2026, 9, 30),
        stato=stato,
    )


def _nota(stato, **altri):
    return NotaSpese.objects.create(
        beneficiario=Capo.objects.get_or_create(
            codice_socio="1", defaults={"nome": "Ada", "cognome": "Prova"}
        )[0],
        gruppo_censimento=Gruppo.objects.get_or_create(codice="E0133", nome="PROVA 1")[0],
        evento=Evento.objects.get_or_create(
            nome="Uscita", defaults={"data_inizio": datetime.date(2026, 5, 1)}
        )[0],
        incarico_altro="Cuoco",
        stato=stato,
        **altri,
    )


def _seduta():
    assemblea = Assemblea.objects.create(titolo="Prova", tipo="PRIMAVERILE", anno_scout=2027)
    return Seduta.objects.create(
        assemblea=assemblea, convocazione=1, data=datetime.date(2026, 11, 22)
    )


@tutti
def test_nascono_accesi(modulo):
    assert modulo.attivo()
    assert getattr(ImpostazioniPiattaforma.corrente(), modulo.campo)


@pytest.mark.parametrize("namespace", ["assemblee", "voto", "note_spese", "contributi"])
def test_da_spento_nessuna_pagina_risponde(client, segreteria, namespace):
    modulo = moduli.delle_pagine(namespace)
    _spegni(modulo)
    client.force_login(segreteria)
    esempi = {"formato": "pdf"}
    provate = 0
    for url in get_resolver(f"apps.{namespace}.urls").url_patterns:
        nomi = [*url.pattern.converters, *url.pattern.regex.groupindex]
        argomenti = {nome: esempi.get(nome, 1) for nome in nomi}
        try:
            indirizzo = reverse(f"{namespace}:{url.name}", kwargs=argomenti)
        except NoReverseMatch:
            continue
        assert client.get(indirizzo).status_code == 404, url.name
        provate += 1
    assert provate > 5


def test_menu_da_fare_e_testi_delle_email(segreteria):
    _campagna()
    prima = template_email_in_uso().count()
    assert {"Assemblee", "Nota Spese", "Contributo Fo.Ca."} <= _voci(segreteria)
    for modulo in moduli.MODULI:
        _spegni(modulo)
    # Tirocinanti non ha un interruttore.
    voci = _voci(segreteria)
    assert not {"Assemblee", "Nota Spese", "Contributo Fo.Ca."} & voci and "Tirocinanti" in voci
    assert _assemblee(segreteria) == _note_spese(segreteria) == _contributo(segreteria) == []
    assert template_email_in_uso().count() == prima - 10


def test_un_modulo_spento_non_tocca_gli_altri(client, segreteria):
    _spegni(moduli.ASSEMBLEE)
    client.force_login(segreteria)
    assert client.get(reverse("assemblee:assemblea_lista")).status_code == 404
    for pagina in ("note_spese:panoramica", "contributi:campagna_lista", "core:home"):
        assert client.get(reverse(pagina)).status_code == 200


class TestInSospeso:
    def _rifiuta(self, modulo, segreteria, testo):
        with pytest.raises(ValidationError, match=testo):
            moduli.imposta(_richiesta(segreteria), modulo, acceso=False)
        assert modulo.attivo()

    def _spegne(self, modulo, segreteria):
        moduli.imposta(_richiesta(segreteria), modulo, acceso=False)
        assert not modulo.attivo()

    def test_assemblee(self, segreteria):
        seduta = _seduta()
        seduta.aperta_il = timezone.now()
        seduta.save()
        self._rifiuta(moduli.ASSEMBLEE, segreteria, "1 seduta con i lavori aperti")
        seduta.chiusa_il = timezone.now()
        seduta.save()
        votazione = Votazione.objects.create(
            seduta=seduta, tipo=TipoVotazione.MOZIONE, oggetto="X", presenti=1, aventi_diritto=1
        )
        self._rifiuta(moduli.ASSEMBLEE, segreteria, "1 votazione aperta")
        votazione.chiusa_il = timezone.now()
        votazione.save()
        self._spegne(moduli.ASSEMBLEE, segreteria)
        assert Votazione.objects.count() == 1

    @pytest.mark.parametrize("stato", StatoNota.values)
    def test_note_spese(self, segreteria, stato):
        _nota(stato)
        if stato in {"BOZZA", "LIQUIDATA", "RESPINTA", "ANNULLATA", "DECADUTA"}:
            self._spegne(moduli.NOTE_SPESE, segreteria)
        else:
            self._rifiuta(moduli.NOTE_SPESE, segreteria, "1 nota spese ancora da chiudere")
        assert NotaSpese.objects.count() == 1

    @pytest.mark.parametrize("stato", StatoCampagna.values)
    def test_contributo(self, segreteria, stato):
        _campagna(stato)
        if stato == StatoCampagna.LIQUIDATA:
            self._spegne(moduli.CONTRIBUTO, segreteria)
        else:
            self._rifiuta(moduli.CONTRIBUTO, segreteria, "1 campagna non ancora liquidata")


class TestImpostazioni:
    def _salva(self, client, modulo, **dati):
        return client.post(PAGINA, {"sezione": SEZIONI[modulo], **dati})

    @tutti
    def test_si_spegne_e_si_riaccende(self, client, segreteria, modulo):
        client.force_login(segreteria)
        assert self._salva(client, modulo).status_code == 302
        assert not modulo.attivo()
        assert "Spento" in client.get(PAGINA).text
        assert self._salva(client, modulo, **{modulo.campo: "on"}).status_code == 302
        assert modulo.attivo()

    def test_con_qualcosa_in_sospeso_non_salva_nulla(self, client, segreteria):
        _campagna()
        client.force_login(segreteria)
        # Detto anche prima di provarci.
        assert "1 campagna non ancora liquidata" in client.get(PAGINA).text
        risposta = self._salva(client, moduli.CONTRIBUTO, causale_bonifico_default="Nuova")
        assert risposta.status_code == 200
        assert "Non si può spegnere" in risposta.text
        assert moduli.CONTRIBUTO.attivo()
        assert ImpostazioniPiattaforma.corrente().causale_bonifico_default != "Nuova"

    def test_le_bozze_si_dicono(self, client, segreteria):
        _nota(StatoNota.BOZZA)
        client.force_login(segreteria)
        assert "Le note spese in bozza (1)" in client.get(PAGINA).text

    def test_la_segreteria_vede_solo_l_interruttore_della_nota_spese(self, client, segreteria):
        client.force_login(segreteria)
        html = client.get(PAGINA).text
        assert "modulo_note_spese_attivo" in html and "autorizzazione_rdz" not in html

    def test_per_delega_non_si_tocca_l_interruttore(self, client):
        rdz, delegato = _persona("rdz", Ruolo.Tipo.RDZ), _persona("delegato")
        Delega.objects.create(
            delegante=rdz,
            delegato=delegato,
            ruolo=rdz.ruoli.get(),
            data_fine=datetime.date.today() + datetime.timedelta(days=30),
        )
        client.force_login(delegato)
        html = client.get(PAGINA).text
        assert "modulo_note_spese_attivo" not in html and "autorizzazione_rdz" in html
        self._salva(client, moduli.NOTE_SPESE, autorizzazione_rdz="SINGOLA")
        assert moduli.NOTE_SPESE.attivo()
        with pytest.raises(PermissionDenied):
            moduli.imposta(_richiesta(delegato), moduli.NOTE_SPESE, acceso=False)


def test_i_comandi_periodici_si_fermano(monkeypatch):
    _spegni(moduli.NOTE_SPESE)

    def mai(*args, **kwargs):
        raise AssertionError("a modulo spento non deve partire nulla")

    monkeypatch.setattr("apps.note_spese.promemoria.e_giorno_di_promemoria", mai)
    monkeypatch.setattr("apps.note_spese.report_gestori._e_ora_di_inviare", mai)
    monkeypatch.setattr("apps.note_spese.drive_replica.replica_configurata", mai)
    for comando in ("promemoria", "report_gestori", "drive_riconcilia"):
        call_command(f"note_spese_{comando}", stdout=StringIO())


@pytest.mark.parametrize("acceso", [True, False])
def test_l_invito_non_rimanda_a_un_modulo_spento(mailoutbox, segreteria, acceso):
    if not acceso:
        _spegni(moduli.CONTRIBUTO)
    gruppo = Gruppo.objects.create(codice="E0133", nome="PROVA 1")
    crea_invito(email="nuovo@campania.agesci.it", creato_da=segreteria, gruppo=gruppo)
    assert (reverse("contributi:campagna_lista") in mailoutbox[-1].body) is acceso
