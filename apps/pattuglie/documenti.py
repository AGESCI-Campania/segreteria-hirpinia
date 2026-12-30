"""Verbali e convocazioni in Word e PDF, sui modelli della Zona (D-72). Il Word si
compila dal modello, che la Segreteria può sostituire; il PDF ha i testi ufficiali
nei template, con la carta intestata comune. Stesso contenuto, due impaginazioni.

I modelli Word possono arrivare dall'interfaccia, quindi si compilano in un ambiente
Jinja protetto (sandbox) e con i soli segnaposto di `SEGNAPOSTO`."""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path
from typing import Any

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.base import ContentFile
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.text import slugify
from docxtpl import DocxTemplate
from jinja2.sandbox import SandboxedEnvironment

from apps.accounts.models import Utente
from apps.core.pdf import ZONA, contesto_carta_intestata

from . import presenze
from .models import (
    Appuntamento,
    ModelloDocumento,
    NominaZona,
    Organo,
    Posto,
    RuoloInZona,
    TipoDocumento,
    TipoOrgano,
    Verbale,
)

CARTELLA_MODELLI = Path(__file__).parent / "modelli_word"
DIMENSIONE_MASSIMA = 5 * 1024 * 1024

TIPO_WORD = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
TIPO_PDF = "application/pdf"

_VERBALE = {
    "titolo": "Titolo della riunione",
    "data_riunione": "Giorno della riunione",
    "ora_apertura": "Ora di apertura",
    "ora_chiusura": "Ora di chiusura",
    "luogo": "Luogo, o «collegamento online»",
    "punti": "Punti all'ordine del giorno, da ripetere: ogni punto ha titolo, testo, "
    "decisioni e compiti",
    "premessa": "Premessa",
    "varie_ed_eventuali": "Varie ed eventuali",
    "allegati": "Nomi degli allegati, uno per riga",
}
_FIRME = {
    "luogo_e_data": "Luogo e data della riunione",
    "responsabile_donna": "Nome della Responsabile di Zona",
    "responsabile_uomo": "Nome del Responsabile di Zona",
    "intervallo_punti": "Per esempio «da 1 a 5»",
    "zona": "Nome della Zona",
    "codice_fiscale": "Codice fiscale della Zona",
}
_PRESENZE = {
    "pattuglia": "Nome della pattuglia",
    "presenti": "Presenti, uno per riga",
    "assenti": "Assenti, uno per riga",
    "numero_presenti": "Numero dei presenti",
    "numero_convocati": "Numero dei convocati",
}
_CONVOCAZIONE = {
    "data_convocazione": "Giorno in cui si scarica la convocazione",
    "quando": "Giorno e ora della riunione",
    "dove": "Luogo della riunione, con la preposizione",
    "punti": "Punti all'ordine del giorno, da ripetere: ogni punto ha un titolo",
    "zona": "Nome della Zona",
    "codice_fiscale": "Codice fiscale della Zona",
}
# Segnaposto ammessi in ogni modello, con la spiegazione per chi lo prepara.
SEGNAPOSTO: dict[str, dict[str, str]] = {
    TipoDocumento.VERBALE_PATTUGLIA: {**_VERBALE, **_PRESENZE},
    TipoDocumento.VERBALE_CONSIGLIO: {**_VERBALE, **_FIRME},
    TipoDocumento.VERBALE_COMITATO: {**_VERBALE, **_FIRME},
    TipoDocumento.CONVOCAZIONE_CONSIGLIO: _CONVOCAZIONE,
    TipoDocumento.CONVOCAZIONE_COMITATO: _CONVOCAZIONE,
    TipoDocumento.VERBALE_ALLARGATO: _VERBALE | _FIRME,
    TipoDocumento.CONVOCAZIONE_ALLARGATO: _CONVOCAZIONE,
}
# Senza questi il documento perderebbe quello che si è scritto.
OBBLIGATORI: dict[str, set[str]] = {
    TipoDocumento.VERBALE_PATTUGLIA: {
        "pattuglia",
        "data_riunione",
        "presenti",
        "assenti",
        "punti",
        "varie_ed_eventuali",
    },
    TipoDocumento.VERBALE_CONSIGLIO: {
        "ora_apertura",
        "ora_chiusura",
        "luogo",
        "punti",
        "varie_ed_eventuali",
        "luogo_e_data",
    },
    TipoDocumento.CONVOCAZIONE_CONSIGLIO: {"quando", "dove", "punti"},
}
OBBLIGATORI[TipoDocumento.VERBALE_COMITATO] = OBBLIGATORI[TipoDocumento.VERBALE_CONSIGLIO]
OBBLIGATORI[TipoDocumento.CONVOCAZIONE_COMITATO] = OBBLIGATORI[TipoDocumento.CONVOCAZIONE_CONSIGLIO]
OBBLIGATORI[TipoDocumento.VERBALE_ALLARGATO] = OBBLIGATORI[TipoDocumento.VERBALE_COMITATO]
OBBLIGATORI[TipoDocumento.CONVOCAZIONE_ALLARGATO] = OBBLIGATORI[TipoDocumento.CONVOCAZIONE_COMITATO]

_TIPO_VERBALE = {
    TipoOrgano.CONSIGLIO: TipoDocumento.VERBALE_CONSIGLIO,
    TipoOrgano.COMITATO: TipoDocumento.VERBALE_COMITATO,
    TipoOrgano.ALLARGATO: TipoDocumento.VERBALE_ALLARGATO,
}
_TIPO_CONVOCAZIONE = {
    TipoOrgano.CONSIGLIO: TipoDocumento.CONVOCAZIONE_CONSIGLIO,
    TipoOrgano.COMITATO: TipoDocumento.CONVOCAZIONE_COMITATO,
    TipoOrgano.ALLARGATO: TipoDocumento.CONVOCAZIONE_ALLARGATO,
}


# --- Contenuto -------------------------------------------------------------


def _responsabile(giorno, posto: str) -> str:
    nomina = (
        NominaZona.objects.alla(giorno)
        .filter(incarico__ruolo_tipo=RuoloInZona.RDZ, posto=posto)
        .select_related("capo")
        .first()
    )
    return f"{nomina.capo.nome} {nomina.capo.cognome}" if nomina else "_" * 30


def _punti(riunione: Appuntamento) -> list[dict[str, str]]:
    return [
        {
            # Il modello mette da sé la punteggiatura dell'elenco.
            "titolo": p.titolo.rstrip(" ;."),
            "testo": p.testo,
            "decisioni": p.decisioni,
            "compiti": p.compiti,
        }
        for p in riunione.punti.all()
    ]


def _della_zona() -> dict[str, str]:
    return {
        "zona": ZONA["nome"].removeprefix("Zona "),
        "codice_fiscale": ZONA["codice_fiscale"],
    }


def contesto_verbale(verbale: Verbale) -> dict[str, Any]:
    riunione = verbale.appuntamento
    data = date_format(riunione.giorno, "j F Y").lower()
    punti = _punti(riunione)
    contesto: dict[str, Any] = {
        "titolo": riunione.titolo,
        "data_riunione": data,
        "ora_apertura": f"{verbale.ora_apertura:%H:%M}",
        "ora_chiusura": f"{verbale.ora_chiusura:%H:%M}",
        "luogo": riunione.luogo or "collegamento online",
        "punti": punti,
        "premessa": verbale.premessa,
        "varie_ed_eventuali": verbale.varie_ed_eventuali or "Nessuna.",
        "allegati": "\n".join(a.nome for a in verbale.allegati.all()),
    }
    if riunione.organo.e_pattuglia:
        esiti = presenze.effettive(riunione.presenze.select_related("capo", "appuntamento__organo"))

        def nomi(presenti: bool) -> str:
            righe = [
                f"{e.presenza.capo.nome} {e.presenza.capo.cognome}"
                + (f" (IABZ della {e.come_incaricato_di})" if e.come_incaricato_di else "")
                for e in esiti
                if e.presente == presenti
            ]
            return "\n".join(righe) or "Nessuno"

        return {
            **contesto,
            "pattuglia": riunione.organo.nome,
            "presenti": nomi(True),
            "assenti": nomi(False),
            "numero_presenti": str(sum(e.presente for e in esiti)),
            "numero_convocati": str(len(esiti)),
        }
    return {
        **contesto,
        **_della_zona(),
        "luogo_e_data": f"{riunione.luogo or 'Avellino'}, {data}",
        "responsabile_donna": _responsabile(riunione.giorno, Posto.FEMMINILE),
        "responsabile_uomo": _responsabile(riunione.giorno, Posto.MASCHILE),
        "intervallo_punti": f"da 1 a {len(punti)}" if len(punti) > 1 else "1",
    }


def _dove(riunione: Appuntamento) -> str:
    """La frase del modello sulla sede legale vale solo se si va davvero lì."""
    parti = []
    if riunione.luogo:
        via = ZONA["indirizzo"].split(" SNC")[0].lower()
        if via in riunione.luogo.lower() or "sede legale" in riunione.luogo.lower():
            parti.append(f"presso la sede legale sita in {ZONA['indirizzo']}")
        else:
            parti.append(f"presso {riunione.luogo}")
    if riunione.link:
        parti.append(f"online, all'indirizzo {riunione.link}")
    return " e ".join(parti)


def contesto_convocazione(riunione: Appuntamento) -> dict[str, Any]:
    inizio = timezone.localtime(riunione.inizio)
    return {
        **_della_zona(),
        "data_convocazione": date_format(timezone.localdate(), "j F Y").lower(),
        "quando": f"{date_format(inizio, 'l j F Y').lower()} alle ore {inizio:%H:%M}",
        "dove": _dove(riunione),
        "punti": _punti(riunione),
    }


_ESEMPIO: dict[str, Any] = {
    "titolo": "Riunione di pattuglia",
    "pattuglia": "Pattuglia E/G",
    "data_riunione": "9 dicembre 2026",
    "data_convocazione": "24 novembre 2026",
    "quando": "mercoledì 9 dicembre 2026 alle ore 21:00",
    "dove": "presso la sede di un gruppo",
    "ora_apertura": "21:00",
    "ora_chiusura": "23:00",
    "luogo": "Avellino",
    "luogo_e_data": "Avellino, 9 dicembre 2026",
    "punti": [
        {
            "titolo": "Primo punto",
            "testo": "Sintesi della discussione.",
            "decisioni": "Quello che si è deciso.",
            "compiti": "Chi fa che cosa.",
        },
        {"titolo": "Secondo punto", "testo": "Sintesi.", "decisioni": "", "compiti": ""},
    ],
    "intervallo_punti": "da 1 a 2",
    "premessa": "Testo della premessa.",
    "varie_ed_eventuali": "Testo delle varie.",
    "allegati": "Primo allegato.pdf\nSecondo allegato.pdf",
    "presenti": "Maria Rossi\nLuca Bianchi",
    "assenti": "Anna Verdi",
    "numero_presenti": "2",
    "numero_convocati": "3",
    "responsabile_donna": "Maria Rossi",
    "responsabile_uomo": "Luca Bianchi",
    **_della_zona(),
}


# --- Compilazione ----------------------------------------------------------

_MODELLO = b"wordprocessingml.template.main+xml"
_DOCUMENTO = b"wordprocessingml.document.main+xml"
_CARATTERI_VIETATI = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _come_documento(contenuto: bytes) -> bytes:
    """Un `.dotx` diventa un `.docx`: cambia solo il tipo dichiarato all'interno."""
    uscita = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(contenuto)) as origine,
        zipfile.ZipFile(uscita, "w", zipfile.ZIP_DEFLATED) as nuovo,
    ):
        for nome in origine.namelist():
            dati = origine.read(nome)
            if nome == "[Content_Types].xml":
                dati = dati.replace(_MODELLO, _DOCUMENTO)
            nuovo.writestr(nome, dati)
    return uscita.getvalue()


def _pulito(valore: Any) -> Any:
    """Toglie i caratteri di controllo, che Word rifiuta."""
    if isinstance(valore, str):
        return _CARATTERI_VIETATI.sub("", valore.replace("\r\n", "\n"))
    if isinstance(valore, list):
        return [_pulito(v) for v in valore]
    if isinstance(valore, dict):
        return {k: _pulito(v) for k, v in valore.items()}
    return valore


def compila(modello: bytes, contesto: dict[str, Any]) -> bytes:
    documento = DocxTemplate(io.BytesIO(modello))
    documento.render(_pulito(contesto), SandboxedEnvironment(), autoescape=True)
    uscita = io.BytesIO()
    documento.save(uscita)
    return uscita.getvalue()


def modello_corrente(tipo: str) -> bytes:
    caricato = ModelloDocumento.objects.filter(tipo=tipo).first()
    if caricato is not None:
        with caricato.file.open("rb") as file:
            return file.read()
    return modello_fornito(tipo)


def modello_fornito(tipo: str) -> bytes:
    return (CARTELLA_MODELLI / f"{tipo.lower()}.docx").read_bytes()


def verbale_word(verbale: Verbale) -> bytes:
    tipo = _TIPO_VERBALE.get(
        TipoOrgano(verbale.appuntamento.organo.tipo), TipoDocumento.VERBALE_PATTUGLIA
    )
    return compila(modello_corrente(tipo), contesto_verbale(verbale))


def ha_convocazione(organo: Organo) -> bool:
    return organo.tipo in _TIPO_CONVOCAZIONE


def convocazione_word(riunione: Appuntamento) -> bytes:
    tipo = _TIPO_CONVOCAZIONE[TipoOrgano(riunione.organo.tipo)]
    return compila(modello_corrente(tipo), contesto_convocazione(riunione))


def _pdf(template: str, organo: Organo, contesto: dict[str, Any]) -> bytes:
    """PDF con WeasyPrint sulla carta intestata, come i verbali dell'Assemblea.
    I testi fissi stanno nel template: un modello Word caricato non li cambia."""
    from weasyprint import HTML

    html = render_to_string(
        template,
        {
            **_pulito(contesto),
            "organo": organo,
            # `zona`, nella carta intestata, sono tutti i dati della Zona.
            "nome_zona": contesto.get("zona", ""),
            **contesto_carta_intestata(),
        },
    )
    return HTML(string=html).write_pdf()


def verbale_pdf(verbale: Verbale) -> bytes:
    contesto = contesto_verbale(verbale)
    for elenco in ("presenti", "assenti"):
        contesto[f"elenco_{elenco}"] = contesto.get(elenco, "").splitlines()
    return _pdf("pattuglie/verbale_pdf.html", verbale.appuntamento.organo, contesto)


def convocazione_pdf(riunione: Appuntamento) -> bytes:
    return _pdf("pattuglie/convocazione_pdf.html", riunione.organo, contesto_convocazione(riunione))


def nome_file(appuntamento: Appuntamento, prefisso: str) -> str:
    """Senza estensione."""
    organo = slugify(appuntamento.organo.nome.replace("/", ""))
    return f"{prefisso}-{organo}-{appuntamento.giorno:%Y-%m-%d}"


# --- Modelli caricati dalla Segreteria --------------------------------------


def controlla_modello(tipo: str, contenuto: bytes) -> bytes:
    """Il modello pronto all'uso, o l'elenco di ciò che non va. Si prova anche a
    compilarlo: un errore deve uscire adesso, non davanti a un verbale."""
    if len(contenuto) > DIMENSIONE_MASSIMA:
        raise ValidationError("Il file supera i 5 MB.")
    try:
        contenuto = _come_documento(contenuto)
        usati = DocxTemplate(io.BytesIO(contenuto)).get_undeclared_template_variables(
            SandboxedEnvironment()
        )
    except Exception as exc:
        raise ValidationError(
            "Non riesco a leggere il file: deve essere un documento o un modello Word "
            "(.docx o .dotx) con i segnaposto scritti correttamente."
        ) from exc
    problemi = []
    sconosciuti = sorted(usati - SEGNAPOSTO[tipo].keys())
    if sconosciuti:
        problemi.append(f"Segnaposto non riconosciuti: {', '.join(sconosciuti)}.")
    mancanti = sorted(OBBLIGATORI[tipo] - usati)
    if mancanti:
        problemi.append(f"Segnaposto obbligatori che mancano: {', '.join(mancanti)}.")
    if problemi:
        raise ValidationError(problemi)
    try:
        compila(contenuto, _ESEMPIO)
    except Exception as exc:
        raise ValidationError(
            "Il modello non si riesce a compilare: controlla come sono scritti i segnaposto."
        ) from exc
    return contenuto


def anteprima(tipo: str) -> bytes:
    return compila(modello_corrente(tipo), _ESEMPIO)


def salva_modello(utente: Utente, tipo: str, contenuto: bytes) -> ModelloDocumento:
    from .permessi import puo_gestire_organigramma

    if not puo_gestire_organigramma(utente):
        raise PermissionDenied("Solo Segreteria e RdZ cambiano i modelli.")
    pronto = controlla_modello(tipo, contenuto)
    return ModelloDocumento.objects.create(
        tipo=tipo, caricato_da=utente, file=ContentFile(pronto, name=f"{tipo.lower()}.docx")
    )
