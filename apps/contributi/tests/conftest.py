import datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest
from allauth.mfa.models import Authenticator

from apps.accounts.models import Ruolo, StatoUtente, TipoUtente, Utente
from apps.anagrafica.models import Capo, CensimentoCapo
from apps.contributi.models import Campagna, Partecipazione, StatoCampagna, TipologiaCampo
from apps.organizzazione.models import Gruppo

# Un giorno dentro la finestra di inserimento delle fixture `campagna`
# (2025-10-01 – 2026-09-30, anno scout 2026).
OGGI_IN_FINESTRA = datetime.date(2026, 6, 15)


@pytest.fixture
def finestra_inserimento_aperta(monkeypatch):
    """Fissa a OGGI_IN_FINESTRA la data di riferimento di
    `Campagna.in_finestra_inserimento()` quando non ne riceve una esplicita:
    senza, i test con la finestra fissa dell'anno scout 2026 fallivano appena
    superato il 2026-09-30.

    Si sostituisce solo il default di questo metodo, non
    `timezone.localdate`: `Ruolo.data_inizio`/`Delega.data_inizio` hanno
    `default=timezone.localdate` (la funzione originale) e con una data
    globale fissa i ruoli creati nei test risulterebbero non ancora attivi.
    Il confronto con la finestra resta quello reale."""
    originale = Campagna.in_finestra_inserimento

    def in_finestra_inserimento(self, alla_data=None):
        return originale(self, alla_data or OGGI_IN_FINESTRA)

    monkeypatch.setattr(Campagna, "in_finestra_inserimento", in_finestra_inserimento)


def _utente(nome: str, tipo: str, gruppo: Gruppo | None = None) -> Utente:
    utente = Utente.objects.create(
        username=nome,
        email=f"{nome}@campania.agesci.it",
        tipo=TipoUtente.PERSONA,
        stato=StatoUtente.ATTIVO,
    )
    Ruolo.objects.create(utente=utente, tipo=tipo, gruppo=gruppo)
    Authenticator.objects.create(user=utente, type=Authenticator.Type.TOTP, data={"secret": "x"})
    return utente


@pytest.fixture
def scena(db, settings, tmp_path) -> SimpleNamespace:
    """Una campagna in valutazione con una partecipazione inserita dal capogruppo, e
    chi ci lavora: `cg` del gruppo, `altro_cg` di un altro, Segreteria, membro del
    Comitato. I file caricati finiscono in una cartella temporanea."""
    settings.MEDIA_ROOT = tmp_path
    gruppo = Gruppo.objects.create(codice="E0133", nome="AVELLINO 1")
    altro_gruppo = Gruppo.objects.create(codice="E0199", nome="ALTRO GRUPPO")
    cg = _utente("cg", Ruolo.Tipo.CG, gruppo)
    capo = Capo.objects.create(codice_socio="10001", nome="MARIO", cognome="ROSSI")
    CensimentoCapo.objects.create(capo=capo, anno_scout=2026, gruppo=gruppo)
    # Le tipologie nascono con le migrazioni: dopo un test con il commit vero non ci sono più.
    cfm, _ = TipologiaCampo.objects.get_or_create(codice="CFM", defaults={"nome": "CFM"})
    campagna = Campagna.objects.create(
        anno=2026,
        budget=Decimal("1000.00"),
        tetto_per_partecipazione=Decimal("50.00"),
        data_inizio_inserimento=datetime.date(2025, 10, 1),
        data_fine_inserimento=datetime.date(2026, 9, 30),
    )
    Campagna.objects.filter(pk=campagna.pk).update(stato=StatoCampagna.IN_VALUTAZIONE)
    partecipazione = Partecipazione.objects.create(
        campagna=campagna,
        capo=capo,
        gruppo=gruppo,
        tipologia=cfm,
        data_inizio=datetime.date(2026, 6, 1),
        data_fine=datetime.date(2026, 6, 8),
        luogo="Base scout",
        quota_versata=Decimal("51.50"),
        inserita_da=cg,
    )
    return SimpleNamespace(
        gruppo=gruppo,
        campagna=Campagna.objects.get(pk=campagna.pk),
        partecipazione=Partecipazione.objects.get(pk=partecipazione.pk),
        cg=cg,
        altro_cg=_utente("altro-cg", Ruolo.Tipo.CG, altro_gruppo),
        segreteria=_utente("segreteria", Ruolo.Tipo.SEGRETERIA),
        mcz=_utente("mcz", Ruolo.Tipo.MCZ),
        crea_utente=_utente,
    )
