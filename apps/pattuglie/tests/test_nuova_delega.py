"""«Nuova delega»: modulo, modifica e scelta preferenziale nel Comitato."""

import importlib

import pytest
from django.apps import apps
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Ruolo
from apps.pattuglie import nomine, organigramma
from apps.pattuglie.models import AreaIncarico, IncaricoZona, RuoloInZona

from .conftest import ANNO, crea_capo, crea_comitato, crea_incarico, persona, richiesta

pytestmark = pytest.mark.django_db
OGGI = timezone.localdate()


def crea_delega(nome="Stampa", **kwargs) -> IncaricoZona:
    dati = {"area": AreaIncarico.DELEGHE, "ruolo_tipo": "", "ruolo_branca": "", "diarchia": False}
    return crea_incarico(nome, **{**dati, **kwargs})


def dati_delega(**kwargs):
    return {
        "nome": "Stampa",
        "delega_tematica": "Comunicati",
        "quante_persone": "UNA",
        "preferenza_comitato": "True",
        "invitato_allargato": "False",
        "partecipa_consiglio": "SENZA_VOTO",
        "pattuglia": "NESSUNA",
        "gestisce_foca": "False",
        "livello_foca_minimo": "3",
        "ordine": "0",
        **kwargs,
    }


@pytest.fixture
def gestore(client, segreteria):
    client.force_login(segreteria)
    return client


class TestCreazione:
    URL = f"/organi-di-zona/organigramma/nuova-delega/?anno={ANNO}"

    def test_i_campi_nell_ordine(self, gestore):
        form = gestore.get(self.URL).context["form"]
        assert [c.name for c in form.principali()] == [
            "nome",
            "delega_tematica",
            "quante_persone",
            "preferenza_comitato",
            "invitato_allargato",
            "partecipa_consiglio",
            "pattuglia",
            "nome_pattuglia",
            "gestisce_foca",
        ]
        assert [c.name for c in form.altre()] == ["livello_foca_minimo", "ordine"]
        assert form["quante_persone"].value() == "UNA"
        assert form["gestisce_foca"].value() is False

    @pytest.mark.parametrize(("quante", "posto"), [("UNA", "UNICO"), ("PIU", "VARI")])
    def test_poi_si_sceglie_la_persona(self, gestore, quante, posto):
        risposta = gestore.post(self.URL, dati_delega(quante_persone=quante))
        delega = IncaricoZona.objects.get(nome="Stampa")
        assert risposta.url == reverse("pattuglie:nomina", args=[delega.pk, posto])
        assert (delega.area, delega.anno_scout, delega.ruolo_tipo) == ("DELEGHE", ANNO, "")
        assert delega.partecipa_comitato == "NO"
        assert delega.preferenza_comitato and not delega.gestisce_foca
        assert delega.delega_tematica == "Comunicati"
        assert gestore.get(risposta.url).status_code == 200

    def test_un_uomo_e_una_donna(self, gestore):
        risposta = gestore.post(self.URL, dati_delega(quante_persone="DIARCHIA"))
        delega = IncaricoZona.objects.get(nome="Stampa")
        assert risposta.url == reverse("pattuglie:incarico", args=[delega.pk])

    def test_con_la_pattuglia(self, gestore):
        gestore.post(self.URL, dati_delega(pattuglia="MANUALE", nome_pattuglia="Redazione"))
        assert IncaricoZona.objects.get(nome="Stampa").organo.nome == "Redazione"
        risposta = gestore.post(self.URL, dati_delega(nome="X", pattuglia="AUTORIZZAZIONI"))
        assert "pattuglia" in risposta.context["form"].errors

    def test_non_da_ne_ruoli_ne_comitato(self, gestore):
        """Un POST costruito a mano non aggiunge ciò che il modulo non ha."""
        dati = dati_delega(area="SETTORI", ruolo_tipo="ISZ", partecipa_comitato="CON_VOTO")
        gestore.post(self.URL, dati)
        delega = IncaricoZona.objects.get(nome="Stampa")
        assert (delega.area, delega.ruolo_tipo) == ("DELEGHE", "")
        assert delega.partecipa_comitato == "NO"

    def test_altre_opzioni_aperte_solo_con_un_errore(self, gestore):
        aperte = '<details class="mb-7" open>'
        assert aperte not in gestore.get(self.URL).text
        assert aperte not in gestore.post(self.URL, dati_delega(nome="")).text
        assert aperte in gestore.post(self.URL, dati_delega(ordine="-1")).text

    def test_solo_i_gestori(self, client):
        client.force_login(persona("mcz@campania.agesci.it", Ruolo.Tipo.MCZ))
        assert client.get(self.URL).status_code == 403
        assert client.post(self.URL, dati_delega()).status_code == 403
        assert not IncaricoZona.objects.filter(nome="Stampa").exists()

    def test_i_due_pulsanti(self, gestore):
        pagina = gestore.get(reverse("pattuglie:organigramma")).text
        for nome in ("incarico_crea", "delega_crea"):
            assert reverse(f"pattuglie:{nome}") + f"?anno={ANNO}" in pagina


class TestModifica:
    def test_non_perde_nulla(self, gestore, segreteria):
        """Salvare senza cambiare niente lascia la delega com'era."""
        delega = crea_delega(
            delega_tematica="Tirocini",
            livello_foca_minimo=4,
            pattuglia="MANUALE",
            nome_pattuglia="Formatori",
            partecipa_consiglio="CON_VOTO",
            invitato_allargato=True,
            gestisce_foca=True,
            preferenza_comitato=True,
            ordine=7,
            piu_persone=True,
        )
        organigramma.salva_incarico(richiesta(segreteria), delega)
        prima = IncaricoZona.objects.filter(pk=delega.pk).values().get()
        url = reverse("pattuglie:incarico_modifica", args=[delega.pk])
        form = gestore.get(url).context["form"]
        dati = {campo.html_name: campo.value() for campo in form}
        assert gestore.post(url, dati).status_code == 302
        assert IncaricoZona.objects.filter(pk=delega.pk).values().get() == prima

    def test_una_delega_resta_una_delega(self, segreteria, gestore):
        delega, altro = crea_delega(), crea_incarico("Sito", area="SUPPORTO", **SENZA_RUOLO)
        for incarico, area in ((delega, "SUPPORTO"), (altro, "DELEGHE")):
            incarico.area = area
            with pytest.raises(ValidationError, match="non diventa una delega"):
                organigramma.salva_incarico(richiesta(segreteria), incarico)
        for url in (
            reverse("pattuglie:incarico_crea"),
            reverse("pattuglie:incarico_modifica", args=[altro.pk]),
        ):
            assert "DELEGHE" not in dict(gestore.get(url).context["form"].fields["area"].choices)

    def test_la_preferenza_passa_all_anno_dopo(self, segreteria):
        crea_delega(preferenza_comitato=True)
        organigramma.duplica_anno(richiesta(segreteria), ANNO + 1)
        assert IncaricoZona.objects.get(nome="Stampa", anno_scout=ANNO + 1).preferenza_comitato


SENZA_RUOLO = {"ruolo_tipo": "", "ruolo_branca": ""}


class TestPreferenza:
    @pytest.fixture
    def membri(self, nomina):
        eletti = crea_comitato("Eletti", diarchia=False, piu_persone=True)
        eletti.partecipa_comitato = "CON_VOTO"
        eletti.save()
        ada = crea_capo("1", "Ada", "F", email="ada@example.org")
        luca = crea_capo("2", "Luca")
        for capo in (ada, luca):
            nomina(eletti, capo, "VARI")
        return ada, luca

    def _pagina(self, client, delega, posto="UNICO"):
        return client.get(reverse("pattuglie:nomina", args=[delega.pk, posto]))

    def test_prima_i_membri_del_comitato(self, gestore, membri):
        crea_capo("3", "Ivo")
        risposta = self._pagina(gestore, crea_delega(preferenza_comitato=True))
        assert risposta.context["membri"] == list(membri)
        assert 'data-codice="1"' in risposta.text and "nomina-comitato.js" in risposta.text
        assert risposta.text.index('data-codice="1"') < risposta.text.index('id="ricerca-socio"')
        assert "ada@example.org" not in risposta.text and "Ivo" not in risposta.text

    def test_senza_preferenza_come_prima(self, gestore, membri):
        pagina = self._pagina(gestore, crea_delega()).text
        assert "data-codice" not in pagina and "nomina-comitato.js" not in pagina
        assert "Cerca per nome, cognome, gruppo o codice socio" in pagina

    def test_solo_chi_puo_stare_in_quel_posto(self, membri):
        ada, luca = membri
        delega = crea_delega(preferenza_comitato=True, diarchia=True)
        assert nomine.membri_da_scegliere(delega, "F") == [ada]
        assert nomine.membri_da_scegliere(delega, "M") == [luca]

    def test_chi_ha_finito_il_mandato_non_si_propone(self, segreteria, membri):
        ada, luca = membri
        nomine.cessa(richiesta(segreteria), ada.nomine_zona.get())
        delega = crea_delega(preferenza_comitato=True)
        assert nomine.membri_da_scegliere(delega, "UNICO") == [luca]

    def test_fuori_dal_comitato_un_avviso(self, nomina, membri):
        delega, ivo = crea_delega(preferenza_comitato=True), crea_capo("3", "Ivo")
        fine = nomine.fine_anno(delega)
        esito = nomine.verifica_nomina(delega, ivo, "UNICO", OGGI, fine)
        assert not esito.blocchi and len(esito.avvisi) == 1
        assert "di preferenza a chi è in Comitato" in esito.avvisi[0]
        assert not nomine.verifica_nomina(delega, membri[0], "UNICO", OGGI, fine).avvisi
        assert nomina(delega, ivo, "UNICO").capo == ivo


def test_la_migrazione_vale_solo_per_le_deleghe_della_formazione_capi():
    foca = crea_delega("Formazione Capi", gestisce_foca=True)
    crea_delega("Stampa")
    crea_incarico(
        "Settore",
        area="SETTORI",
        ruolo_tipo=RuoloInZona.ISZ,
        ruolo_branca="",
        ruolo_settore="PC",
        gestisce_foca=True,
    )
    migrazione = importlib.import_module("apps.pattuglie.migrations.0021_preferenza_comitato")
    migrazione.deleghe_formazione_capi(apps, None)
    assert list(IncaricoZona.objects.filter(preferenza_comitato=True)) == [foca]
