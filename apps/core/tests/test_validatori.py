"""Controlli di formato dei form, lettura dei valori mandati a mano e messaggi
accanto al campo."""

import pytest
from django import forms
from django.core.exceptions import ValidationError
from django.http import Http404

from apps.assemblee.forms import (
    AssembleaCreaForm,
    PosizioneForm,
    VariazioneRappresentanteForm,
    VotazioneForm,
)
from apps.assemblee.models import Assemblea, TipoAssemblea, VariazioneRappresentante
from apps.contributi.forms import CampagnaForm
from apps.core.messaggi import errori_form
from apps.core.richiesta import (
    ID_MASSIMO,
    id_o_404,
    interi_validi,
    intero_o_nulla,
    verifica_testo,
)
from apps.core.validatori import valida_cap, valida_codice_fiscale, valida_provincia
from apps.note_spese.forms import EventoForm, RigaSpesaAutoForm
from apps.note_spese.models import NotaSpese
from apps.organizzazione.forms import GruppoModificaForm
from apps.organizzazione.models import Gruppo

IBAN_ERRATO = "IT61X0542811101000000123456"


@pytest.mark.parametrize(
    ("controllo", "validi", "errati"),
    [
        (valida_cap, ["83100"], ["8310", "831000", "8310A", "٨٣١٠٠", "83100\n"]),
        (valida_provincia, ["AV", "av"], ["A", "AVE", "A1", "Avellino"]),
        (
            valida_codice_fiscale,
            ["RSSMRA80A01A509X", "rssmra80a01a509x", "92012345678"],
            ["RSSMRA80A01A509", "9201234567", "RSSMRA 80A01A509X", "RSSMRA80A01A50é9"],
        ),
    ],
)
def test_formati(controllo, validi, errati):
    for valore in validi:
        controllo(valore)
    for valore in errati:
        with pytest.raises(ValidationError):
            controllo(valore)


class TestSoloSeCambiato:
    def _form(self, gruppo, **dati):
        base = {n: getattr(gruppo, n) for n in GruppoModificaForm.base_fields}
        return GruppoModificaForm(base | dati, instance=gruppo)

    def test_un_vecchio_dato_fuori_formato_non_blocca_la_scheda(self):
        gruppo = Gruppo(codice="E0133", nome="AVELLINO 1", cap="831", provincia="Avell")
        form = self._form(gruppo, comune="Avellino")
        assert form.is_valid(), form.errors
        assert form.cleaned_data["cap"] == "831"  # nessuna correzione automatica

    def test_lo_stesso_dato_cambiato_viene_controllato(self):
        gruppo = Gruppo(codice="E0133", nome="AVELLINO 1", cap="831")
        form = self._form(gruppo, cap="8310")
        assert list(form.errors) == ["cap"]
        assert "5 cifre" in form.errors["cap"][0]

    def test_un_campo_vuoto_va_bene(self):
        gruppo = Gruppo(codice="E0133", nome="AVELLINO 1", cap="831")
        assert self._form(gruppo, cap="").is_valid()

    def test_variazione_del_rappresentante(self):
        form = VariazioneRappresentanteForm(
            {
                "codice_fiscale": "RSSMRA",
                "provincia_nascita": "Avellino"[:2],
                "cap": "8310A",
                "provincia_residenza": "1A",
                "sede_cap": "83100",
                "sede_provincia": "A",
            },
            instance=VariazioneRappresentante(),
        )
        controllati = {"codice_fiscale", "cap", "provincia_residenza", "sede_provincia"}
        assert controllati <= set(form.errors)
        assert not {"provincia_nascita", "sede_cap"} & set(form.errors)


class TestRichiesta:
    @pytest.mark.parametrize("valore", [None, "", "abc", "²", "٣", "-1", "1.5", "\x00", "9" * 30])
    def test_non_e_un_id(self, valore):
        assert intero_o_nulla(valore) is None
        with pytest.raises(Http404):
            id_o_404(valore)

    def test_id(self):
        assert id_o_404("12") == 12
        assert intero_o_nulla(str(ID_MASSIMO)) == ID_MASSIMO
        assert intero_o_nulla(str(ID_MASSIMO + 1)) is None
        assert interi_validi(["1", "x", "3"]) == [1, 3]

    def test_testo(self):
        verifica_testo("x" * 10, 10, campo="Nome")
        for testo in ("x" * 11, "segreto\x00"):
            with pytest.raises(ValidationError) as errore:
                verifica_testo(testo, 10, campo="Nome")
            assert testo not in errore.value.messages[0]


class TestMessaggiAccantoAlCampo:
    def test_anni_e_importi_impossibili(self):
        dati = {"anno": "20000", "budget": "-5", "tetto_per_partecipazione": "NaN"}
        errori = CampagnaForm(dati).errors
        assert set(dati) <= set(errori)

    @pytest.mark.django_db
    def test_anno_dell_assemblea(self):
        assert "anno_scout" in AssembleaCreaForm({"anno_scout": "20000"}).errors

    @pytest.mark.django_db
    def test_posti(self):
        assemblea = Assemblea.objects.create(tipo=TipoAssemblea.AUTUNNALE, anno_scout=2027)
        dati = {"incarico": "X", "posti_maschili": "9" * 30}
        form = PosizioneForm(dati, assemblea=assemblea)
        assert "posti_maschili" in form.errors

    @pytest.mark.django_db
    def test_altri_candidati_riga_per_riga(self):
        assemblea = Assemblea.objects.create(tipo=TipoAssemblea.AUTUNNALE, anno_scout=2027)
        form = VotazioneForm({"altri_candidati": "Pia Neri\n" + "x" * 201}, assemblea=assemblea)
        assert form.errors["altri_candidati"][0].startswith("Riga 2: al massimo 200")

    def test_passeggeri(self):
        form = RigaSpesaAutoForm({"passeggeri_nomi_liberi": "Pia Neri, " + "x" * 151})
        assert "150" in form.errors["passeggeri_nomi_liberi"][0]

    @pytest.mark.django_db
    def test_evento_senza_data_di_inizio(self):
        form = EventoForm({"nome": "Campo", "data_inizio": "2026-02-30", "data_fine": "2026-03-01"})
        assert "data_inizio" in form.errors

    def test_iban_mai_nel_messaggio(self):
        with pytest.raises(ValidationError) as errore:
            NotaSpese(iban=IBAN_ERRATO).clean()
        assert IBAN_ERRATO not in str(errore.value)
        assert "iban" in errore.value.message_dict

    def test_errori_form_con_l_etichetta(self):
        class Prova(forms.Form):
            anno = forms.IntegerField(label="Anno")

        assert errori_form(Prova({"anno": "x"})).startswith("Anno: ")
