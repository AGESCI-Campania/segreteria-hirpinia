"""Incarichi, copia dell'anno, ricerca e pagine dell'organigramma (D-72)."""

import datetime

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.urls import reverse

from apps.accounts.models import Ruolo
from apps.accounts.permessi import ruoli_effettivi
from apps.anagrafica.models import CensimentoCapo
from apps.organizzazione.models import AnnoAssociativo
from apps.pattuglie import nomine, organigramma
from apps.pattuglie.models import (
    AreaIncarico,
    IncaricoZona,
    NominaZona,
    PattugliaIncarico,
    RuoloInZona,
)
from apps.pattuglie.ricerca import cerca_capi

from .conftest import ANNO, crea_capo, crea_comitato, crea_incarico, persona, richiesta

pytestmark = pytest.mark.django_db


class TestIncarico:
    @pytest.mark.parametrize(
        ("dati", "campo"),
        [
            ({"ruolo_tipo": RuoloInZona.MCZ, "ruolo_branca": ""}, "ruolo_tipo"),
            ({"ruolo_branca": ""}, "ruolo_branca"),
            ({"area": AreaIncarico.SETTORI, "ruolo_tipo": "ISZ", "ruolo_branca": ""}, "settore"),
            (
                {
                    "ruolo_tipo": "",
                    "ruolo_branca": "",
                    "pattuglia": PattugliaIncarico.AUTORIZZAZIONI,
                },
                "pattuglia",
            ),
        ],
    )
    def test_combinazioni_non_valide(self, dati, campo):
        with pytest.raises(ValidationError) as exc:
            crea_incarico(**dati)
        assert any(campo in chiave for chiave in exc.value.message_dict)

    def test_il_comitato_ha_sempre_il_livello_5(self, segreteria):
        """Anche un incarico di Comitato nato prima di quelli fissi, che resta modificabile."""
        incarico = crea_comitato()
        incarico.livello_foca_minimo = 2
        organigramma.salva_incarico(richiesta(segreteria), incarico)
        assert incarico.livello_foca_minimo == 5

    def test_nel_comitato_non_se_ne_creano_altri(self, segreteria):
        nuovo = IncaricoZona(anno_scout=ANNO, nome="X", area=AreaIncarico.COMITATO)
        spostato = crea_incarico(ruolo_tipo="", ruolo_branca="")
        spostato.area = AreaIncarico.COMITATO
        for incarico in (nuovo, spostato):
            with pytest.raises(ValidationError, match="un'altra area"):
                organigramma.salva_incarico(richiesta(segreteria), incarico)
        assert list(IncaricoZona.objects.values_list("area", flat=True)) == ["BRANCHE"]

    def test_con_qualcuno_in_carica(self, nomina, segreteria):
        utente = persona("l@example.it", codice_socio="1")
        incarico = crea_incarico()
        nomina(incarico, crea_capo("1", "Luca", livello=4))

        incarico.diarchia = False
        with pytest.raises(ValidationError, match="cessa prima"):
            organigramma.salva_incarico(richiesta(segreteria), incarico)

        comitato = crea_comitato()
        nomina(comitato, crea_capo("2", "Marco"))
        NominaZona.objects.filter(incarico=comitato).update(livello_foca_alla_nomina=4)
        with pytest.raises(ValidationError, match="Marco Prova"):
            organigramma.salva_incarico(richiesta(segreteria), comitato)

        incarico.refresh_from_db()
        incarico.ruolo_branca = "LC"
        organigramma.salva_incarico(richiesta(segreteria), incarico)
        assert [r.branca for r in ruoli_effettivi(utente)] == ["LC"]

    def test_si_elimina_solo_se_mai_ricoperto(self, nomina, segreteria):
        vuoto, usato = crea_incarico("Vuoto"), crea_incarico("Usato")
        nomine.cessa(richiesta(segreteria), nomina(usato, crea_capo("1", "Luca")))
        organigramma.elimina_incarico(richiesta(segreteria), vuoto)
        with pytest.raises(ValidationError):
            organigramma.elimina_incarico(richiesta(segreteria), usato)
        assert list(IncaricoZona.objects.all()) == [usato]


class TestDuplicaAnno:
    def test_copia_gli_incarichi_e_solo_i_mandati_che_continuano(self, nomina, segreteria):
        utente = persona("l@example.it", codice_socio="1")
        dopo = AnnoAssociativo(anno=ANNO + 1).data_inizio + datetime.timedelta(days=80)
        lungo = nomina(crea_comitato("Lungo"), crea_capo("1", "Luca"), data_fine=dopo)
        nomina(crea_incarico("Breve"), crea_capo("2", "Marco"))

        assert organigramma.duplica_anno(richiesta(segreteria), ANNO + 1) == 2

        riportata = NominaZona.objects.get(incarico__anno_scout=ANNO + 1)
        assert (riportata.riportata_da, riportata.data_fine) == (lungo, dopo)
        assert IncaricoZona.objects.filter(anno_scout=ANNO).count() == 2
        with pytest.raises(ValidationError):
            organigramma.duplica_anno(richiesta(segreteria), ANNO + 1)

        # Un solo mandato: cessarlo da una parte lo chiude ovunque.
        nomine.cessa(richiesta(segreteria), lungo)
        riportata.refresh_from_db()
        assert riportata.cessata_il is not None
        assert ruoli_effettivi(utente) == []

    def test_impersonificazione(self, segreteria):
        crea_incarico()
        with pytest.raises(PermissionDenied):
            organigramma.duplica_anno(richiesta(segreteria, impersonata=True), ANNO + 1)


class TestRicerca:
    def test_ultimo_censimento_una_riga_per_capo_senza_recapiti(self):
        capo = crea_capo("1", "Luca", anno=ANNO - 1, email="luca@example.it")
        CensimentoCapo.objects.create(capo=capo, anno_scout=ANNO - 2, gruppo_id="E0133")
        crea_capo("2", "Lucia", "F", gruppo="E9001")
        spento = crea_capo("3", "Lucio")
        spento.attivo = False
        spento.save()

        risultati = cerca_capi("luc", ANNO)
        assert [r["codice_socio"] for r in risultati] == ["1", "2"]
        assert set(risultati[0]) == {
            "codice_socio",
            "nome",
            "cognome",
            "gruppo",
            "gruppo_codice",
        }
        assert cerca_capi("l", ANNO) == []


class TestPagine:
    def test_chi_vede_e_chi_no(self, client):
        url = reverse("pattuglie:organigramma")
        assert client.get(url).status_code == 302
        client.force_login(persona("nessuno@example.it"))
        assert client.get(url).status_code == 403

        capo = crea_capo("1", "Luca")
        collegato = persona("capo@example.it")
        capo.utente = collegato
        capo.save()
        client.force_login(collegato)
        assert client.get(url).status_code == 200

    def test_chi_legge_non_gestisce_e_non_vede_il_livello(self, client, nomina):
        incarico = crea_incarico()
        fatta = nomina(incarico, crea_capo("1", "Luca", livello=2), motivo="Motivo riservato")
        client.force_login(persona("m@campania.agesci.it", Ruolo.Tipo.MCZ))
        pagina = client.get(reverse("pattuglie:organigramma")).content.decode()
        assert "Luca Prova" in pagina
        assert "Motivo riservato" not in pagina and "Tirocinio" not in pagina
        for nome, args in [
            ("incarico", [incarico.pk]),
            ("incarico_modifica", [incarico.pk]),
            ("nomina", [incarico.pk, "F"]),
            ("cerca_capi", [incarico.pk]),
            ("incarico_crea", []),
        ]:
            assert client.get(reverse(f"pattuglie:{nome}", args=args)).status_code == 403
        for nome, args in [
            ("nomina_cessa", [fatta.pk]),
            ("nomina_accesso", [fatta.pk]),
            ("incarico_elimina", [incarico.pk]),
            ("anno_duplica", []),
        ]:
            assert client.post(reverse(f"pattuglie:{nome}", args=args)).status_code == 403

    def test_crea_un_incarico(self, client, segreteria):
        client.force_login(segreteria)
        risposta = client.post(
            reverse("pattuglie:incarico_crea") + f"?anno={ANNO}",
            {
                "nome": "Protezione Civile",
                "area": "SETTORI",
                "livello_foca_minimo": "3",
                "quante_persone": "DIARCHIA",
                "ruolo_tipo": "ISZ",
                "ruolo_settore": "PC",
                "pattuglia": "MANUALE",
                "partecipa_comitato": "NO",
                "partecipa_consiglio": "SENZA_VOTO",
                "ordine": "1",
            },
        )
        incarico = IncaricoZona.objects.get()
        assert risposta.url == reverse("pattuglie:incarico", args=[incarico.pk])
        assert incarico.nome_pattuglia == "Pattuglia Protezione Civile"
        assert client.get(risposta.url).status_code == 200

    def test_nome_doppio_e_un_errore_nel_form(self, client, segreteria):
        crea_incarico("Doppio")
        client.force_login(segreteria)
        risposta = client.post(
            reverse("pattuglie:incarico_crea") + f"?anno={ANNO}",
            {
                "nome": "Doppio",
                "area": "SUPPORTO",
                "invitato_allargato": "False",
                "quante_persone": "UNA",
                "livello_foca_minimo": "3",
                "pattuglia": "NESSUNA",
                "partecipa_comitato": "NO",
                "partecipa_consiglio": "NO",
                "ordine": "0",
            },
        )
        assert risposta.status_code == 200
        assert "già un incarico con questo nome" in risposta.content.decode()

    def test_nomina_in_due_passi(self, client, segreteria):
        incarico, capo = crea_comitato(), crea_capo("1", "Luca")
        utente = persona("luca@example.it", codice_socio="1")
        client.force_login(segreteria)
        url = reverse("pattuglie:nomina", args=[incarico.pk, "M"])
        assert client.get(url).status_code == 200
        dati = {
            "codice_socio": capo.pk,
            "data_inizio": datetime.date.today().isoformat(),
            "data_fine": nomine.fine_anno(incarico).isoformat(),
        }
        pagina = client.post(url, dati).content.decode()
        assert "Valutazione delle partecipazioni" in pagina and "luca@example.it" in pagina
        assert not NominaZona.objects.exists()

        assert client.post(url, {**dati, "conferma": "1"}).status_code == 302
        assert NominaZona.objects.get().capo == capo
        assert [r.tipo for r in ruoli_effettivi(utente)] == ["MCZ"]
        assert (
            client.get(reverse("pattuglie:nomina", args=[incarico.pk, "UNICO"])).status_code == 404
        )

    def test_senza_motivo_non_si_scrive(self, client, segreteria):
        incarico, capo = crea_incarico(), crea_capo("1", "Luca", livello=2)
        client.force_login(segreteria)
        risposta = client.post(
            reverse("pattuglie:nomina", args=[incarico.pk, "M"]),
            {
                "codice_socio": capo.pk,
                "data_inizio": datetime.date.today().isoformat(),
                "data_fine": nomine.fine_anno(incarico).isoformat(),
                "conferma": "1",
            },
        )
        assert "serve un motivo" in risposta.content.decode()
        assert not NominaZona.objects.exists()

    def test_nessun_nome_del_progetto_ne_codici_interni(self, client, segreteria):
        """Nell'interfaccia del modulo la piattaforma non si chiama Catello."""
        import pathlib
        import re

        for file in pathlib.Path("templates/pattuglie").glob("*.html"):
            testo = file.read_text()
            assert "Catello" not in testo, file
            assert not re.search(r"\b[DM]-\d+", testo), file
