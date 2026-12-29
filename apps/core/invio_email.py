"""Renderer unico degli invii email basati su `TemplateEmail` (M8.3). Punto
unico da cui i service layer coinvolti (`apps/accounts/inviti.py`,
`apps/accounts/deleghe.py`, `apps/accounts/signals.py`,
`apps/anagrafica/incarichi.py`, `apps/note_spese/transizioni.py`,
`apps/note_spese/promemoria.py`, `apps/note_spese/report_gestori.py`,
`apps/contributi/avvisi_email.py`)
devono passare invece di chiamare `render_to_string`/`send_mail`
direttamente. Non
sceglie mai il trasporto: `EMAIL_PROVIDER` resta l'unico selettore
(CLAUDE.md), qui si costruisce solo il messaggio."""

from __future__ import annotations

import html
import logging
import re
from collections.abc import Sequence

import bleach
from bleach.css_sanitizer import CSSSanitizer
from django.core.exceptions import ValidationError
from django.core.mail import EmailMultiAlternatives
from django.template.loader import get_template
from django.utils.html import strip_tags

from .email.override import HEADER_SOLO_MAILPIT
from .models import CodiceTemplateEmail, ImpostazioniPiattaforma, TemplateEmail
from .template_email import (
    PLACEHOLDER_OBBLIGATORI,
    applica_prefisso_oggetto,
    contesto_con_variabili_globali,
    placeholder_usati,
    sostituisci_placeholder,
)

logger = logging.getLogger(__name__)

# Vocabolario ridotto: solo markup semantico, niente <script>/<style>/eventi
# inline. `strip=True` rimuove i tag non ammessi invece di limitarsi a
# neutralizzarli (mai lasciare traccia di markup pericoloso nell'output).
_TAG_AMMESSI = [
    "p",
    "br",
    "strong",
    "em",
    "u",
    "ul",
    "ol",
    "li",
    "a",
    "h1",
    "h2",
    "h3",
    "span",
    "table",
    "thead",
    "tbody",
    "tr",
    "th",
    "td",
    "colgroup",
    "col",
    "img",
]
# Attributi tabelle/immagini (M-tabelle-immagini): allowlist verificata
# empiricamente contro il markup reale prodotto da TinyMCE 8.8.2 (vedi
# template_email_modifica.html), non solo dedotta dalla documentazione — la
# larghezza di <table> e <col> arriva SEMPRE come `style="width:...px"`,
# mai come attributo `width` (la documentazione TinyMCE per <col> dichiara
# solo l'attributo, ma non è quello che il plugin genera davvero). <td>/<th>
# non portano mai una propria larghezza: vive solo su <col>.
_ATTRIBUTI_AMMESSI = {
    "a": ["href", "title"],
    "table": ["border", "cellpadding", "cellspacing", "style"],
    "td": ["colspan", "rowspan"],
    "th": ["colspan", "rowspan"],
    "col": ["style"],
    "img": ["src", "alt", "width", "height"],
}
_PROTOCOLLI_AMMESSI = ["http", "https", "mailto"]
# Solo "width": è l'unica proprietà CSS che serve a "bordi e larghezza" (il
# bordo è già coperto dall'attributo HTML `border`). Un allowlist più ampio
# sarebbe superficie di attacco non necessaria.
_PROPRIETA_CSS_AMMESSE = ["width"]
_CSS_SANITIZER = CSSSanitizer(allowed_css_properties=_PROPRIETA_CSS_AMMESSE)

# Fallback hardcoded (M8.3): stessi file .txt già usati prima di M8, letti
# come sorgente grezza (mai renderizzati con l'autoescape di Django, che
# guasterebbe URL con "&" nella querystring) e passati allo stesso motore di
# sostituzione ridotto del contenuto configurabile — un solo motore, due
# sorgenti possibili.
_FALLBACK: dict[str, tuple[str, str]] = {
    CodiceTemplateEmail.INVITO_ATTIVAZIONE: (
        "Segreteria — attiva il tuo account",
        "accounts/email/invito_attivazione.txt",
    ),
    CodiceTemplateEmail.FINE_IMPERSONIFICAZIONE: (
        "Segreteria — è terminata una sessione di assistenza sul tuo account",
        "accounts/email/fine_impersonificazione.txt",
    ),
    CodiceTemplateEmail.DELEGA_CREATA: (
        "Segreteria — hai concesso una delega",
        "accounts/email/delega_creata.txt",
    ),
    CodiceTemplateEmail.DELEGA_REVOCATA: (
        "Segreteria — una tua delega è stata revocata",
        "accounts/email/delega_revocata.txt",
    ),
    CodiceTemplateEmail.INCARICO_ASSEGNATO: (
        "Segreteria — nuovo incarico assegnato",
        "anagrafica/email/incarico_assegnato.txt",
    ),
    CodiceTemplateEmail.INCARICO_CESSATO: (
        "Segreteria — incarico cessato",
        "anagrafica/email/incarico_cessato.txt",
    ),
    CodiceTemplateEmail.NOTA_SPESE_RILIEVO: (
        "Segreteria Hirpinia — la tua nota spese ha un rilievo",
        "note_spese/email/nota_rilievo.txt",
    ),
    CodiceTemplateEmail.NOTA_SPESE_APPROVATA: (
        "Segreteria Hirpinia — nota spese approvata",
        "note_spese/email/nota_approvata.txt",
    ),
    CodiceTemplateEmail.NOTA_SPESE_RESPINTA: (
        "Segreteria Hirpinia — nota spese respinta",
        "note_spese/email/nota_respinta.txt",
    ),
    CodiceTemplateEmail.NOTA_SPESE_LIQUIDATA: (
        "Segreteria Hirpinia — nota spese liquidata",
        "note_spese/email/nota_liquidata.txt",
    ),
    CodiceTemplateEmail.NOTA_SPESE_PROMEMORIA: (
        "Segreteria Hirpinia — hai note spese in sospeso",
        "note_spese/email/nota_promemoria.txt",
    ),
    CodiceTemplateEmail.NOTA_SPESE_REPORT_GESTORI: (
        "Segreteria Hirpinia — report note spese in sospeso",
        "note_spese/email/nota_report_gestori.txt",
    ),
    CodiceTemplateEmail.CONTRIBUTO_DOCUMENTI: (
        "Segreteria Hirpinia — contributo Fo.Ca.: servono documenti",
        "contributi/email/documenti_richiesti.txt",
    ),
    CodiceTemplateEmail.CONTRIBUTO_RESPINTA: (
        "Segreteria Hirpinia — contributo Fo.Ca.: partecipazione respinta",
        "contributi/email/partecipazione_respinta.txt",
    ),
    CodiceTemplateEmail.CODICE_VOTO: (
        "Segreteria Hirpinia — il tuo codice di voto",
        "voto/email/codice_voto.txt",
    ),
    CodiceTemplateEmail.NOMINA_ASSEMBLEA: (
        "Segreteria Hirpinia — nomina per l'assemblea",
        "assemblee/email/nomina.txt",
    ),
    CodiceTemplateEmail.PATTUGLIE_CONVOCAZIONE: (
        "Segreteria Hirpinia — {{ organo }}: convocazione",
        "pattuglie/email/convocazione.txt",
    ),
    CodiceTemplateEmail.PATTUGLIE_PROMEMORIA: (
        "Segreteria Hirpinia — {{ organo }}: promemoria",
        "pattuglie/email/promemoria.txt",
    ),
    CodiceTemplateEmail.PATTUGLIE_VERBALE: (
        "Segreteria Hirpinia — {{ organo }}: verbale",
        "pattuglie/email/verbale.txt",
    ),
    CodiceTemplateEmail.PATTUGLIE_MAILING_LIST: (
        "Segreteria Hirpinia — una mailing list si è fermata",
        "pattuglie/email/mailing_list.txt",
    ),
}


def sanifica_html(html: str) -> str:
    return bleach.clean(
        html,
        tags=_TAG_AMMESSI,
        attributes=_ATTRIBUTI_AMMESSI,
        protocols=_PROTOCOLLI_AMMESSI,
        css_sanitizer=_CSS_SANITIZER,
        strip=True,
    )


_RE_IMMAGINE = re.compile(r"<img\b", re.IGNORECASE)


def html_senza_contenuto(corpo_html: str) -> bool:
    """Vero se l'HTML non mostra nulla: vuoto, solo spazi o tag senza testo
    (per esempio il `<p>&nbsp;</p>` che l'editor lascia) e senza immagini.
    Un HTML così non va inviato: i programmi di posta lo mostrerebbero al
    posto del testo."""
    if _RE_IMMAGINE.search(corpo_html):
        return False
    return not html.unescape(strip_tags(corpo_html)).replace("\xa0", " ").strip()


def problemi_corpi(codice_template: str, corpo_testo: str, corpo_html: str) -> list[str]:
    """Placeholder obbligatori (`PLACEHOLDER_OBBLIGATORI`) che mancano a un
    template con questi corpi, come frasi da mostrare all'utente. Unica
    regola, usata al salvataggio del template (`TemplateEmailForm`) e prima
    delle azioni che inviano l'email (`problemi_template()`). Con i corpi
    vuoti vale il testo predefinito, che li contiene (stessa condizione di
    `invia_email_template()`); altrimenti devono stare nel testo e, se c'è,
    nell'HTML: i programmi di posta mostrano l'HTML, il testo resta per chi
    non lo legge."""
    obbligatori = PLACEHOLDER_OBBLIGATORI.get(codice_template, [])
    if not obbligatori or not (corpo_testo.strip() or corpo_html.strip()):
        return []
    parti = [("il testo", corpo_testo)]
    if not html_senza_contenuto(corpo_html):
        parti.append(("la versione HTML", corpo_html))
    problemi = []
    for parte, corpo in parti:
        usati = placeholder_usati(corpo)
        mancanti = [gruppo for gruppo in obbligatori if not usati.intersection(gruppo)]
        if mancanti:
            tag = ", ".join(" o ".join("{{ " + p + " }}" for p in gruppo) for gruppo in mancanti)
            problemi.append(f"{parte} dell'email non contiene {tag}")
    return problemi


def problemi_template(codice_template: str) -> list[str]:
    """`problemi_corpi()` sul template configurato per `codice_template`."""
    template = TemplateEmail.objects.filter(codice=codice_template).first()
    if template is None:
        return []
    return problemi_corpi(codice_template, template.corpo_testo, template.corpo_html)


def verifica_template(codice_template: str, *, cosa: str) -> None:
    """Rifiuta l'azione descritta da `cosa` («Non si può …») se il template
    non contiene i placeholder obbligatori: da chiamare prima di scrivere,
    nelle azioni che senza l'email lascerebbero qualcosa di inutilizzabile."""
    problemi = problemi_template(codice_template)
    if problemi:
        nome = CodiceTemplateEmail(codice_template).label
        raise ValidationError(
            f"{cosa}: {'; '.join(problemi)}. Correggi il template «{nome}» in "
            "Impostazioni › Template email."
        )


def _contenuto_fallback(codice_template: str) -> tuple[str, str]:
    oggetto_default, percorso = _FALLBACK[codice_template]
    # .template.source legge la sorgente grezza del file, mai renderizzata
    # (quindi mai passata per l'autoescape di Django, che guasterebbe un URL
    # con "&" nella querystring): attributo non tipizzato da django-stubs,
    # ma parte dell'API pubblica di django.template.backends.django.Template.
    # La sostituzione dei placeholder avviene sempre dopo, in
    # `comporre_contenuto()`, per non farla due volte.
    sorgente_grezza = get_template(percorso).template.source  # type: ignore[attr-defined]
    return oggetto_default, sorgente_grezza


def comporre_contenuto(
    *, oggetto: str, corpo_testo: str, corpo_html: str, contesto: dict[str, str]
) -> tuple[str, str, str]:
    """Applica prefisso oggetto e firma comuni (Impostazioni piattaforma) a
    un contenuto grezzo (template configurato o fallback): unico punto usato
    sia dall'invio reale (`invia_email_template`) sia dall'anteprima
    (`TemplateEmailModificaView`), per non duplicare la regola in due posti."""
    impostazioni = ImpostazioniPiattaforma.corrente()
    contesto_esteso = contesto_con_variabili_globali(contesto, impostazioni.prefisso_oggetto_email)

    oggetto_finale = applica_prefisso_oggetto(
        sostituisci_placeholder(oggetto, contesto), impostazioni.prefisso_oggetto_email
    )
    corpo_testo_finale = sostituisci_placeholder(corpo_testo, contesto_esteso)
    corpo_html_finale = sostituisci_placeholder(corpo_html, contesto_esteso)

    if impostazioni.firma_testo.strip():
        corpo_testo_finale = (
            f"{corpo_testo_finale}\n\n"
            f"{sostituisci_placeholder(impostazioni.firma_testo, contesto_esteso)}"
        )
    # La firma HTML si aggiunge solo a un corpo HTML: senza corpo, una versione
    # HTML con la sola firma sarebbe quella mostrata dai programmi di posta, e
    # il contenuto (per esempio il codice di voto) resterebbe nascosto nella
    # versione testo. Successo all'assemblea di Zona del 22/11/2026.
    if html_senza_contenuto(corpo_html_finale):
        corpo_html_finale = ""
    elif impostazioni.firma_html.strip():
        corpo_html_finale = (
            f"{corpo_html_finale}"
            f"{sostituisci_placeholder(impostazioni.firma_html, contesto_esteso)}"
        )

    return oggetto_finale, corpo_testo_finale, corpo_html_finale


def invia_email_template(
    *,
    codice_template: str,
    destinatari: list[str],
    contesto: dict[str, str],
    fail_silently: bool = True,
    solo_mailpit: bool = False,
    etichette: Sequence[str] = (),
    allegati: Sequence[tuple[str, bytes, str]] = (),
) -> None:
    """Sempre multipart: il corpo testo è sempre presente, l'HTML è
    un'alternativa solo se il corpo configura contenuto HTML (la firma HTML da
    sola non basta, vedi `comporre_contenuto()`). Se
    il record manca o è vuoto usa il fallback hardcoded (mai bloccare un
    invio critico come l'attivazione account). `solo_mailpit`: il messaggio
    va sempre su Mailpit in produzione (assemblee di prova, D26), mai al
    provider reale; `etichette` lo ritrovano su Mailpit. `allegati`: nome,
    contenuto e tipo MIME."""
    if not destinatari:
        return

    template = TemplateEmail.objects.filter(codice=codice_template).first()
    if template is not None and (template.corpo_testo.strip() or template.corpo_html.strip()):
        oggetto_grezzo = template.oggetto
        corpo_testo_grezzo = template.corpo_testo
        corpo_html_grezzo = template.corpo_html
    else:
        oggetto_grezzo, corpo_testo_grezzo = _contenuto_fallback(codice_template)
        corpo_html_grezzo = ""

    oggetto, corpo_testo, corpo_html = comporre_contenuto(
        oggetto=oggetto_grezzo,
        corpo_testo=corpo_testo_grezzo,
        corpo_html=corpo_html_grezzo,
        contesto=contesto,
    )

    messaggio = EmailMultiAlternatives(subject=oggetto, body=corpo_testo, to=destinatari)
    for nome, contenuto, tipo in allegati:
        messaggio.attach(nome, contenuto, tipo)
    if solo_mailpit:
        # Solo un contrassegno: dove va il messaggio lo decide il backend di
        # produzione (apps/core/email/override.py), non chi invia. Le etichette
        # servono a ritrovare i messaggi su Mailpit (tag, `X-Tags`).
        messaggio.extra_headers[HEADER_SOLO_MAILPIT] = "1"
        if etichette:
            messaggio.extra_headers["X-Tags"] = ", ".join(etichette)
    if corpo_html.strip():
        messaggio.attach_alternative(sanifica_html(corpo_html), "text/html")
    # Django 6.1 depreca send(fail_silently=...): l'errore si intercetta qui. Nel
    # log solo template e numero di destinatari, mai il corpo (dati personali).
    try:
        messaggio.send()
    except Exception:
        if not fail_silently:
            raise
        logger.exception(
            "Invio email fallito (template=%s, destinatari=%d)",
            codice_template,
            len(destinatari),
        )
