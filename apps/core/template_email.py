"""Motore di sostituzione ridotto per `TemplateEmail` (M8.2, D-XX). Solo
`{{ variabile }}`: nessun tag Django (`{% %}`), nessun filtro, nessuna
chiamata a metodo — il contenuto arriva da un form via interfaccia, non più
da un file sotto controllo di versione, e non deve poter eseguire logica
arbitraria. I chiamanti passano un contesto già "piatto" (stringhe finali,
non oggetti modello): ogni `{% if %}`/filtro che il vecchio template Django
faceva va risolto in Python prima di chiamare `sostituisci_placeholder()`."""

from __future__ import annotations

import re

from django.conf import settings
from django.urls import reverse

from .models import CodiceTemplateEmail

_RE_PLACEHOLDER = re.compile(r"\{\{\s*(\w+)\s*\}\}")

# Variabile globale (M-usabilita-template-email): a differenza di quelle in
# VARIABILI_PER_CODICE, non è specifica di un template ma disponibile ovunque
# tranne che nell'oggetto — lì il prefisso è già applicato automaticamente da
# `applica_prefisso_oggetto`, per evitare la duplicazione segnalata in issue
# (vincolo imposto anche a monte in `TemplateEmailForm.clean_oggetto`).
VARIABILE_PREFISSO_OGGETTO = "subjectPrefix"
VARIABILI_GLOBALI: list[str] = [VARIABILE_PREFISSO_OGGETTO]

# Elenco delle variabili disponibili per ciascun codice, mostrato in UI come
# legenda (M8.2). Deve restare sincronizzato a mano con il contesto
# effettivamente costruito in ogni punto di invio (apps/accounts/inviti.py,
# apps/accounts/deleghe.py, apps/accounts/signals.py,
# apps/anagrafica/incarichi.py, apps/note_spese/transizioni.py,
# apps/contributi/avvisi_email.py) — nessun meccanismo automatico lo verifica.
VARIABILI_PER_CODICE: dict[str, list[str]] = {
    CodiceTemplateEmail.INVITO_ATTIVAZIONE: [
        "codice",
        "email",
        "scadenza",
        "link_attivazione",
        "link_recupero",
        "paragrafo_gruppo",
    ],
    CodiceTemplateEmail.FINE_IMPERSONIFICAZIONE: ["amministratore", "quando"],
    CodiceTemplateEmail.DELEGA_CREATA: ["ruolo", "delegato", "scadenza"],
    CodiceTemplateEmail.DELEGA_REVOCATA: ["ruolo", "delegato", "revocata_da_frase"],
    CodiceTemplateEmail.INCARICO_ASSEGNATO: [
        "capo",
        "gruppo_servizio",
        "unita",
        "funzione",
        "assegnato_da",
    ],
    CodiceTemplateEmail.INCARICO_CESSATO: ["capo", "gruppo_servizio", "unita", "funzione"],
    CodiceTemplateEmail.NOTA_SPESE_RILIEVO: ["numero", "evento", "motivo", "link"],
    CodiceTemplateEmail.NOTA_SPESE_APPROVATA: ["numero", "evento", "link"],
    CodiceTemplateEmail.NOTA_SPESE_RESPINTA: ["numero", "evento", "causale", "link"],
    CodiceTemplateEmail.NOTA_SPESE_LIQUIDATA: ["numero", "evento", "link"],
    CodiceTemplateEmail.NOTA_SPESE_PROMEMORIA: ["elenco", "elenco_html", "link"],
    CodiceTemplateEmail.CONTRIBUTO_DOCUMENTI: [
        "capo",
        "gruppo",
        "tipologia",
        "campagna",
        "motivo",
        "link",
    ],
    CodiceTemplateEmail.CONTRIBUTO_RESPINTA: [
        "capo",
        "gruppo",
        "tipologia",
        "campagna",
        "causale",
        "link",
    ],
    CodiceTemplateEmail.CODICE_VOTO: ["nome", "assemblea", "codice", "come_votare", "link"],
    CodiceTemplateEmail.NOMINA_ASSEMBLEA: [
        "nome",
        "assemblea",
        "incarico",
        "data",
        "manuali",
        "link",
    ],
    CodiceTemplateEmail.PATTUGLIE_CONVOCAZIONE: [
        "nome",
        "organo",
        "titolo",
        "quando",
        "luogo",
        "ordine_del_giorno",
        "ordine_del_giorno_html",
        "link",
        "invito_registrazione",
    ],
    CodiceTemplateEmail.PATTUGLIE_PROMEMORIA: [
        "nome",
        "organo",
        "titolo",
        "quando",
        "luogo",
        "ordine_del_giorno",
        "ordine_del_giorno_html",
        "link",
        "invito_registrazione",
    ],
    CodiceTemplateEmail.PATTUGLIE_VERBALE: [
        "nome",
        "organo",
        "quando",
        "accesso_verbale",
        "invito_registrazione",
    ],
    CodiceTemplateEmail.PATTUGLIE_MAILING_LIST: ["lista", "motivo", "link"],
    CodiceTemplateEmail.NOTA_SPESE_REPORT_GESTORI: [
        "numero_note",
        "elenco",
        "elenco_html",
        "link",
    ],
}


# Contesto di esempio per l'anteprima e l'invio di test (M8.4): valori
# plausibili, mai dati reali di soci/gruppi. I link usano sempre
# settings.SITE_URL/reverse() (mai un dominio fisso hardcoded, corretto solo
# per caso in sviluppo): stesso pattern del contesto reale costruito in
# apps/accounts/inviti.py, così anteprima e test mostrano URL realmente
# cliccabili sull'istanza in esecuzione, non un placeholder rotto.
def _contesto_esempio_invito_attivazione() -> dict[str, str]:
    link_attivazione = f"{settings.SITE_URL}{reverse('accounts:attiva')}?email=mario.rossi@example.com&codice=ABC123XY"
    link_recupero = f"{settings.SITE_URL}{reverse('accounts:recupero')}"
    link_contributi = f"{settings.SITE_URL}{reverse('contributi:campagna_lista')}"
    return {
        "codice": "ABC123XY",
        "email": "mario.rossi@example.com",
        "scadenza": "31/12/2026 18:00",
        "link_attivazione": link_attivazione,
        "link_recupero": link_recupero,
        "paragrafo_gruppo": (
            "\nUna volta attivato l'account, potrai caricare le partecipazioni per il\n"
            "contributo del tuo gruppo da qui:\n"
            f"{link_contributi}\n"
        ),
    }


# Placeholder senza i quali l'email non serve al suo scopo (regola generale,
# vedi CLAUDE.md, «Email»; elenco deciso con Andrea il 22/11/2026). Ogni voce è
# un gruppo di alternative: basta una per gruppo, nel testo e, se c'è,
# nell'HTML (es. `elenco` nel testo, `elenco_html` nell'HTML). Il template non
# si salva senza (`TemplateEmailForm`); le azioni che creano qualcosa che
# senza l'email non serve (un codice, una nota rimandata indietro) chiamano
# `apps/core/invio_email.py::verifica_template()` prima di scrivere. Le email
# solo informative non hanno placeholder obbligatori.
PLACEHOLDER_OBBLIGATORI: dict[str, list[tuple[str, ...]]] = {
    CodiceTemplateEmail.INVITO_ATTIVAZIONE: [("codice",), ("link_attivazione",)],
    CodiceTemplateEmail.CODICE_VOTO: [("codice",)],
    CodiceTemplateEmail.NOTA_SPESE_RILIEVO: [("motivo",), ("link",)],
    CodiceTemplateEmail.NOTA_SPESE_RESPINTA: [("causale",)],
    CodiceTemplateEmail.NOTA_SPESE_PROMEMORIA: [("elenco", "elenco_html"), ("link",)],
    CodiceTemplateEmail.NOTA_SPESE_REPORT_GESTORI: [("elenco", "elenco_html"), ("link",)],
    CodiceTemplateEmail.CONTRIBUTO_DOCUMENTI: [("motivo",), ("link",)],
    CodiceTemplateEmail.CONTRIBUTO_RESPINTA: [("causale",)],
    CodiceTemplateEmail.NOMINA_ASSEMBLEA: [("link",)],
    CodiceTemplateEmail.PATTUGLIE_CONVOCAZIONE: [
        ("quando",),
        ("luogo",),
        ("ordine_del_giorno", "ordine_del_giorno_html"),
    ],
    CodiceTemplateEmail.PATTUGLIE_PROMEMORIA: [("quando",), ("luogo",)],
    CodiceTemplateEmail.PATTUGLIE_VERBALE: [("accesso_verbale",)],
    CodiceTemplateEmail.PATTUGLIE_MAILING_LIST: [("lista",), ("link",)],
}


_ESEMPIO_RIUNIONE = {
    "nome": "Mario",
    "organo": "Pattuglia E/G",
    "titolo": "Riunione di pattuglia",
    "quando": "mercoledì 9 dicembre 2026, 21:00-23:00",
    "luogo": "Avellino, sede di Zona",
    "ordine_del_giorno": "1. Verifica del Campo di Zona\n2. San Giorgio",
    "ordine_del_giorno_html": "<ol><li>Verifica del Campo di Zona</li><li>San Giorgio</li></ol>",
}

_ESEMPIO_PARTECIPAZIONE = {
    "capo": "Mario Rossi",
    "gruppo": "AVELLINO 1",
    "tipologia": "Campo di formazione metodologica",
    "campagna": "2027",
}

_CONTESTO_ESEMPIO_STATICO: dict[str, dict[str, str]] = {
    CodiceTemplateEmail.CONTRIBUTO_DOCUMENTI: {
        **_ESEMPIO_PARTECIPAZIONE,
        "motivo": "Manca l'attestato di partecipazione al campo",
    },
    CodiceTemplateEmail.CONTRIBUTO_RESPINTA: {
        **_ESEMPIO_PARTECIPAZIONE,
        "causale": "Il campo non rientra fra quelli ammessi al contributo",
    },
    CodiceTemplateEmail.CODICE_VOTO: {
        "nome": "Mario Rossi",
        "assemblea": "Assemblea primaverile 2026/2027",
        "codice": "K7QM-R4XP-2W",
    },
    CodiceTemplateEmail.PATTUGLIE_CONVOCAZIONE: _ESEMPIO_RIUNIONE,
    CodiceTemplateEmail.PATTUGLIE_PROMEMORIA: _ESEMPIO_RIUNIONE,
    CodiceTemplateEmail.PATTUGLIE_VERBALE: _ESEMPIO_RIUNIONE,
    CodiceTemplateEmail.PATTUGLIE_MAILING_LIST: {
        "lista": "Pattuglia E/G",
        "motivo": "L'aggiornamento toglierebbe 9 iscritti su 12.",
    },
    CodiceTemplateEmail.FINE_IMPERSONIFICAZIONE: {
        "amministratore": "Segreteria Zona",
        "quando": "31/12/2026 18:00",
    },
    CodiceTemplateEmail.DELEGA_CREATA: {
        "ruolo": "Capogruppo - E0133",
        "delegato": "Mario Rossi",
        "scadenza": "31/12/2026",
    },
    CodiceTemplateEmail.DELEGA_REVOCATA: {
        "ruolo": "Capogruppo - E0133",
        "delegato": "Mario Rossi",
        "revocata_da_frase": " da Segreteria Zona",
    },
    CodiceTemplateEmail.INCARICO_ASSEGNATO: {
        "capo": "Mario Rossi",
        "gruppo_servizio": "AVELLINO 1 (E0133)",
        "unita": "H1 BRANCO MISTO",
        "funzione": "Capo unità",
        "assegnato_da": "Segreteria Zona",
    },
    CodiceTemplateEmail.INCARICO_CESSATO: {
        "capo": "Mario Rossi",
        "gruppo_servizio": "AVELLINO 1 (E0133)",
        "unita": "H1 BRANCO MISTO",
        "funzione": "Capo unità",
    },
    CodiceTemplateEmail.NOTA_SPESE_RILIEVO: {
        "numero": "2027/0012",
        "evento": "Campo estivo 2027",
        "motivo": "Manca lo scontrino del pernottamento",
    },
    CodiceTemplateEmail.NOTA_SPESE_APPROVATA: {
        "numero": "2027/0012",
        "evento": "Campo estivo 2027",
    },
    CodiceTemplateEmail.NOTA_SPESE_RESPINTA: {
        "numero": "2027/0012",
        "evento": "Campo estivo 2027",
        "causale": "Documentazione insufficiente",
    },
    CodiceTemplateEmail.NOTA_SPESE_LIQUIDATA: {
        "numero": "2027/0012",
        "evento": "Campo estivo 2027",
    },
    CodiceTemplateEmail.NOTA_SPESE_PROMEMORIA: {
        "elenco": (
            "- (bozza) (Campo estivo 2027) — Bozza\n"
            "- 2027/0009 (Uscita di reparto) — Da integrare"
        ),
        "elenco_html": (
            "<ul><li>(bozza) (Campo estivo 2027) — Bozza</li>"
            "<li>2027/0009 (Uscita di reparto) — Da integrare</li></ul>"
        ),
    },
    CodiceTemplateEmail.NOTA_SPESE_REPORT_GESTORI: {
        "numero_note": "3",
        "elenco": (
            "- (bozza) (Campo estivo 2027) — Mario Rossi — Bozza\n"
            "- 2027/0009 (Uscita di reparto) — Luigi Bianchi — Da integrare\n"
            "- 2027/0011 (Campo invernale) — Anna Verdi — In verifica"
        ),
        "elenco_html": (
            "<ul>"
            "<li>(bozza) (Campo estivo 2027) — Mario Rossi — Bozza</li>"
            "<li>2027/0009 (Uscita di reparto) — Luigi Bianchi — Da integrare</li>"
            "<li>2027/0011 (Campo invernale) — Anna Verdi — In verifica</li>"
            "</ul>"
        ),
    },
}

# Codici la cui variabile "link" punta a una nota spese reale (pk fittizio
# per l'anteprima): calcolato con reverse() a chiamata, mai nel dict statico
# sopra, per non eseguire reverse() a import del modulo (stesso motivo per
# cui INVITO_ATTIVAZIONE ha una funzione dedicata invece di un valore
# statico).
_CODICI_CON_LINK_NOTA_SPESE_DETTAGLIO = frozenset(
    {
        CodiceTemplateEmail.NOTA_SPESE_RILIEVO,
        CodiceTemplateEmail.NOTA_SPESE_APPROVATA,
        CodiceTemplateEmail.NOTA_SPESE_RESPINTA,
        CodiceTemplateEmail.NOTA_SPESE_LIQUIDATA,
    }
)


_CODICI_PATTUGLIE = frozenset(
    {
        CodiceTemplateEmail.PATTUGLIE_CONVOCAZIONE,
        CodiceTemplateEmail.PATTUGLIE_PROMEMORIA,
        CodiceTemplateEmail.PATTUGLIE_VERBALE,
    }
)


def contesto_esempio(codice: str) -> dict[str, str]:
    if codice == CodiceTemplateEmail.INVITO_ATTIVAZIONE:
        return _contesto_esempio_invito_attivazione()
    contesto = dict(_CONTESTO_ESEMPIO_STATICO.get(codice, {}))
    if codice in _CODICI_CON_LINK_NOTA_SPESE_DETTAGLIO:
        contesto["link"] = f"{settings.SITE_URL}{reverse('note_spese:nota_dettaglio', args=[1])}"
    elif codice == CodiceTemplateEmail.NOTA_SPESE_PROMEMORIA:
        contesto["link"] = f"{settings.SITE_URL}{reverse('note_spese:nota_lista')}"
    elif codice == CodiceTemplateEmail.CONTRIBUTO_DOCUMENTI:
        percorso = reverse("contributi:partecipazione_allegato_carica", args=[1, 1])
        contesto["link"] = f"{settings.SITE_URL}{percorso}"
    elif codice == CodiceTemplateEmail.CONTRIBUTO_RESPINTA:
        percorso = reverse("contributi:campagna_dettaglio", args=[1])
        contesto["link"] = f"{settings.SITE_URL}{percorso}"
    elif codice == CodiceTemplateEmail.CODICE_VOTO:
        contesto["link"] = f"{settings.SITE_URL}{reverse('voto:urna')}#c=K7QMR4XP2W"
        contesto["come_votare"] = (
            "Per votare apri questo link quando la votazione viene aperta in sala (il\n"
            f"codice è già inserito):\n{contesto['link']}\n\n"
            "Puoi anche votare a un seggio in sala, inserendo il codice."
        )
    elif codice == CodiceTemplateEmail.NOMINA_ASSEMBLEA:
        from apps.assemblee.nomina import COMITATO_ELETTORALE, testo_manuali

        contesto.update(
            nome="Mario",
            assemblea="Assemblea autunnale 2026/2027",
            incarico="componente del comitato elettorale",
            data="22/11/2026",
            manuali=testo_manuali(COMITATO_ELETTORALE),
            link=f"{settings.SITE_URL}{reverse('assemblee:assemblea_lista')}",
        )
    elif codice in _CODICI_PATTUGLIE:
        link = f"{settings.SITE_URL}{reverse('pattuglie:appuntamento', args=[1])}"
        contesto["link"] = link
        contesto["accesso_verbale"] = f"Lo leggi qui:\n{link}"
        contesto["invito_registrazione"] = (
            "Per vedere calendario e verbali registrati con questo indirizzo e il tuo\n"
            f"codice socio: {settings.SITE_URL}{reverse('accounts:registrazione_capo')}"
        )
    elif codice == CodiceTemplateEmail.PATTUGLIE_MAILING_LIST:
        contesto["link"] = f"{settings.SITE_URL}{reverse('pattuglie:mailing_list')}"
    elif codice == CodiceTemplateEmail.NOTA_SPESE_REPORT_GESTORI:
        contesto["link"] = f"{settings.SITE_URL}{reverse('note_spese:nota_verifica_lista')}"
    return contesto


def placeholder_usati(testo: str) -> set[str]:
    """Nomi dei placeholder `{{ variabile }}` presenti in `testo`, riconosciuti
    con la stessa regola di `sostituisci_placeholder()`."""
    return set(_RE_PLACEHOLDER.findall(testo))


def sostituisci_placeholder(testo: str, contesto: dict[str, str]) -> str:
    """Un placeholder senza corrispondenza nel contesto (typo, campo
    dimenticato) diventa stringa vuota: non deve mai bloccare l'invio
    (decisione presa con l'utente)."""

    def _sostituisci(m: re.Match[str]) -> str:
        return str(contesto.get(m.group(1), ""))

    return _RE_PLACEHOLDER.sub(_sostituisci, testo)


def applica_prefisso_oggetto(oggetto: str, prefisso: str) -> str:
    prefisso = prefisso.strip()
    if not prefisso:
        return oggetto
    return f"{prefisso} - {oggetto}"


def contesto_con_variabili_globali(
    contesto: dict[str, str], prefisso_oggetto: str
) -> dict[str, str]:
    """Non muta il contesto passato dal chiamante: usato per il corpo e per
    la firma, mai per l'oggetto (vedi `applica_prefisso_oggetto`)."""
    esteso = dict(contesto)
    esteso.setdefault(VARIABILE_PREFISSO_OGGETTO, prefisso_oggetto)
    return esteso
