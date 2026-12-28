"""Verbali, allegati e documenti Word (D-72)."""

import datetime
import io

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from docx import Document
from pypdf import PdfReader

from apps.accounts.models import Ruolo
from apps.pattuglie import documenti, presenze, riunioni, verbali
from apps.pattuglie.models import ModelloDocumento, Organo, TipoDocumento, Verbale
from apps.pattuglie.verbali import ContenutoPunto

from .conftest import persona, richiesta
from .test_riunioni import (  # noqa: F401  (fixture)
    DOMANI,
    capi,
    composizione_da_ieri,
    crea_riunione,
    eg,
)

pytestmark = pytest.mark.django_db
ORE = {"ora_apertura": datetime.time(21), "ora_chiusura": datetime.time(23)}


def leggi(word: bytes) -> str:
    return "\n".join(p.text for p in Document(io.BytesIO(word)).paragraphs)


def leggi_pdf(pdf: bytes) -> str:
    """Il testo su una riga sola: gli a capo dipendono dall'impaginazione."""
    pagine = PdfReader(io.BytesIO(pdf)).pages
    return " ".join(" ".join(p.extract_text() for p in pagine).split())


def modello(*paragrafi: str) -> bytes:
    documento = Document()
    for paragrafo in paragrafi:
        documento.add_paragraph(paragrafo)
    uscita = io.BytesIO()
    documento.save(uscita)
    return uscita.getvalue()


@pytest.fixture(autouse=True)
def cartella_media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


@pytest.fixture
def svolta(segreteria, eg, capi):  # noqa: F811
    r = crea_riunione(segreteria, eg)
    presenze.segna(segreteria, r, {"1": "P", "2": "A"})
    r.refresh_from_db()
    return r


@pytest.fixture
def bozza(segreteria, svolta):
    primo = svolta.punti.first()
    return verbali.salva_bozza(
        segreteria,
        svolta,
        {primo.pk: ContenutoPunto("Parlato <di> tutto & altro", "Si va", "Ada: prenota")},
        premessa="Si comincia.",
        varie_ed_eventuali="",
        **ORE,
    )


class TestCiclo:
    def test_solo_dopo_le_presenze(self, segreteria, eg):  # noqa: F811
        with pytest.raises(ValidationError):
            verbali.salva_bozza(segreteria, crea_riunione(segreteria, eg), {}, **ORE)

    def test_solo_chi_gestisce(self, svolta, capi):  # noqa: F811
        with pytest.raises(PermissionDenied):
            verbali.salva_bozza(capi[0].utente, svolta, {}, **ORE)

    def test_vuoto_non_si_pubblica(self, segreteria, svolta):
        vuoto = verbali.salva_bozza(segreteria, svolta, {}, **ORE)
        with pytest.raises(ValidationError):
            verbali.pubblica(richiesta(segreteria), vuoto)

    def test_pubblicato_blocca_tutto_il_resto(self, segreteria, svolta, bozza):
        verbali.pubblica(richiesta(segreteria), bozza)
        bozza.refresh_from_db()
        for azione in (
            lambda: verbali.salva_bozza(segreteria, svolta, {}, **ORE),
            lambda: riunioni.salva(segreteria, svolta, ["Uno", "Due"]),
            lambda: riunioni.annulla(segreteria, svolta),
            lambda: presenze.segna(segreteria, svolta, {"1": "A", "2": "A"}),
            lambda: verbali.allega(segreteria, bozza, SimpleUploadedFile("a.pdf", b"x")),
        ):
            with pytest.raises(ValidationError):
                azione()
        verbali.riporta_in_bozza(richiesta(segreteria), bozza)
        riunioni.salva(segreteria, svolta, ["Uno", "Due"])

    def test_chi_vede_la_bozza(self, segreteria, bozza, capi):  # noqa: F811
        mcz = persona("mcz@campania.agesci.it", Ruolo.Tipo.MCZ)
        estraneo = persona("x@example.org")
        assert verbali.puo_vedere_verbale(segreteria, bozza)
        assert not verbali.puo_vedere_verbale(mcz, bozza)
        assert not verbali.puo_vedere_verbale(capi[0].utente, bozza)
        verbali.pubblica(richiesta(segreteria), bozza)
        bozza.refresh_from_db()
        assert verbali.puo_vedere_verbale(mcz, bozza)
        assert verbali.puo_vedere_verbale(capi[0].utente, bozza)
        assert not verbali.puo_vedere_verbale(estraneo, bozza)

    def test_allegati(self, segreteria, bozza):
        with pytest.raises(ValidationError, match="Formato"):
            verbali.allega(segreteria, bozza, SimpleUploadedFile("a.html", b"x"))
        allegato = verbali.allega(segreteria, bozza, SimpleUploadedFile("a.PDF", b"x"))
        assert "a.PDF" in documenti.contesto_verbale(bozza)["allegati"]
        verbali.togli_allegato(segreteria, allegato)
        assert not bozza.allegati.exists()


class TestDocumenti:
    def test_verbale_di_pattuglia(self, bozza):
        contenuto = leggi(documenti.verbale_word(bozza))
        assert "VERBALE PATTUGLIA E/G" in contenuto
        assert "Presenti (1 su 2)" in contenuto and "Bea Prova" in contenuto
        assert "Parlato <di> tutto & altro" in contenuto and "Ada: prenota" in contenuto
        assert "{{" not in contenuto and "{%" not in contenuto

    @pytest.mark.parametrize("tipo", ["CONSIGLIO", "COMITATO", "ALLARGATO"])
    def test_convocazione(self, segreteria, tipo):
        r = crea_riunione(
            segreteria, Organo.objects.get(tipo=tipo), DOMANI, link="https://meet.example.org/a"
        )
        contenuto = leggi(documenti.convocazione_word(r))
        assert "presso Sede e online, all'indirizzo https://meet.example.org/a" in contenuto
        assert "alle ore 20:00" in contenuto and "Uno;" in contenuto
        assert "sede legale" not in contenuto and "MODELLO" not in contenuto
        r.luogo = "Via Episcopio, Avellino"
        r.link = ""
        assert "presso la sede legale sita in" in leggi(documenti.convocazione_word(r))

    def test_i_modelli_forniti_sono_validi(self):
        for tipo in TipoDocumento.values:
            documenti.controlla_modello(tipo, documenti.modello_fornito(tipo))

    @pytest.mark.parametrize(
        ("paragrafi", "errore"),
        [
            (["{{ quando }} {{ dove }}"], "mancano: punti"),
            (["{{ quando }} {{ dove }} {{ punti }} {{ iban }}"], "non riconosciuti: iban"),
            (["{{ quando }"], "Non riesco"),
            (
                ["{{ quando }} {{ dove }} {{ punti }} {{ quando.__class__.__mro__ }}"],
                "non si riesce a compilare",
            ),
        ],
    )
    def test_modello_sbagliato(self, segreteria, paragrafi, errore):
        with pytest.raises(ValidationError, match=errore):
            documenti.salva_modello(
                segreteria, TipoDocumento.CONVOCAZIONE_CONSIGLIO, modello(*paragrafi)
            )
        assert not ModelloDocumento.objects.exists()

    def test_file_che_non_e_word(self, segreteria):
        with pytest.raises(ValidationError, match="Non riesco"):
            documenti.salva_modello(segreteria, TipoDocumento.VERBALE_CONSIGLIO, b"ciao")

    def test_il_modello_caricato_sostituisce_quello_fornito(self, segreteria):
        tipo = TipoDocumento.CONVOCAZIONE_CONSIGLIO
        documenti.salva_modello(
            segreteria, tipo, modello("Nuovo {{ quando }} {{ dove }} {{ punti[0].titolo }}")
        )
        r = crea_riunione(segreteria, Organo.objects.get(tipo="CONSIGLIO"), DOMANI)
        assert leggi(documenti.convocazione_word(r)).startswith("Nuovo ")

    def test_solo_segreteria_e_rdz(self):
        with pytest.raises(PermissionDenied):
            documenti.salva_modello(
                persona("mcz@campania.agesci.it", Ruolo.Tipo.MCZ),
                TipoDocumento.CONVOCAZIONE_CONSIGLIO,
                modello("{{ quando }} {{ dove }} {{ punti }}"),
            )

    def test_verbale_di_pattuglia_in_pdf(self, bozza):
        contenuto = leggi_pdf(documenti.verbale_pdf(bozza))
        assert "Verbale Pattuglia E/G" in contenuto and "Presenti (1 su 2)" in contenuto
        assert "Parlato <di> tutto & altro" in contenuto and "Ada: prenota" in contenuto
        assert "Bea Prova" in contenuto and "Responsabile di Zona" not in contenuto

    @pytest.mark.parametrize("tipo", ["CONSIGLIO", "COMITATO", "ALLARGATO"])
    def test_pdf_con_gli_stessi_testi_del_modello_word(self, segreteria, tipo):
        """I testi fissi stanno nel modello Word e nel template: non divergano."""
        r = crea_riunione(segreteria, Organo.objects.get(tipo=tipo))
        verbale = Verbale.objects.create(appuntamento=r, **ORE)
        for word, pdf in (
            (documenti.verbale_word(verbale), documenti.verbale_pdf(verbale)),
            (documenti.convocazione_word(r), documenti.convocazione_pdf(r)),
        ):
            nel_pdf = leggi_pdf(pdf).lower()
            # I paragrafi lunghi sono i testi di legge; le firme sono impaginate a parte.
            lunghi = [p for p in leggi(word).lower().split("\n") if len(p) > 60 and "__" not in p]
            assert lunghi
            for paragrafo in lunghi:
                assert " ".join(paragrafo.split()) in nel_pdf


class TestPagine:
    def test_dalla_bozza_alla_pubblicazione(self, client, segreteria, svolta, capi):  # noqa: F811
        url = reverse("pattuglie:verbale", args=[svolta.pk])
        dettaglio = reverse("pattuglie:appuntamento", args=[svolta.pk])
        client.force_login(segreteria)
        assert client.get(url).status_code == 200
        primo = svolta.punti.first()
        client.post(
            url,
            {"ora_apertura": "21:00", "ora_chiusura": "23:00", f"testo_{primo.pk}": "Discusso"},
        )
        client.post(
            reverse("pattuglie:allegato_aggiungi", args=[svolta.pk]),
            {"file": SimpleUploadedFile("volantino.pdf", b"ciao")},
        )
        assert "Discusso" in client.get(dettaglio).content.decode()
        word = reverse("pattuglie:verbale_scarica", args=[svolta.pk, "word"])
        assert "bozza-verbale" in client.get(word)["Content-Disposition"]
        allegato = reverse("pattuglie:allegato", args=[svolta.pk, svolta.verbale.allegati.get().pk])

        client.force_login(capi[0].utente)
        assert "Discusso" not in client.get(dettaglio).content.decode()
        assert client.get(word).status_code == 404
        assert client.get(allegato).status_code == 404
        assert client.get(url).status_code == 403

        client.force_login(segreteria)
        client.post(reverse("pattuglie:verbale_pubblica", args=[svolta.pk]))
        client.force_login(capi[0].utente)
        pagina = client.get(dettaglio).content.decode()
        # Il verbale pubblicato riporta i nomi di tutti, anche a un componente.
        assert "Discusso" in pagina and "Bea Prova" in pagina
        assert client.get(word).status_code == 200
        assert b"".join(client.get(allegato)) == b"ciao"

    def test_verbale_in_pdf(self, client, segreteria, svolta, bozza):
        client.force_login(segreteria)
        r = client.get(reverse("pattuglie:verbale_scarica", args=[svolta.pk, "pdf"]))
        assert r.content.startswith(b"%PDF") and ".pdf" in r["Content-Disposition"]

    def test_modelli(self, client, segreteria):
        client.force_login(segreteria)
        url = reverse("pattuglie:modelli")
        assert "{{ ora_apertura }}" in client.get(url).content.decode()
        client.post(url, {"tipo": "CONSIGLIO", "punti": "Primo\n\nSecondo"})
        consiglio = Organo.objects.get(tipo="CONSIGLIO")
        assert riunioni.punti_predefiniti(consiglio) == ["Primo", "Secondo"]
        tipo = TipoDocumento.CONVOCAZIONE_CONSIGLIO
        assert client.get(reverse("pattuglie:modello", args=[tipo, "word"])).status_code == 200
        r = client.post(
            reverse("pattuglie:modello", args=[tipo, "word"]),
            {"file": SimpleUploadedFile("m.docx", modello("{{ quando }}"))},
            follow=True,
        )
        assert "mancano" in r.content.decode()
        client.force_login(persona("mcz@campania.agesci.it", Ruolo.Tipo.MCZ))
        assert client.get(url).status_code == 403
