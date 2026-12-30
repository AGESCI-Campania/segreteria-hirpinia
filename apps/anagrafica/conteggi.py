"""I conteggi degli import in italiano: unico punto per etichette e ordine,
usato dai resoconti a schermo e dai report CSV. I dati salvati restano con le
chiavi originali."""

from __future__ import annotations

# L'ordine del dizionario è l'ordine in cui si leggono (il database non conserva
# quello di scrittura).
ETICHETTE = {
    "capi_nel_file": "Capi nel file",
    "righe_valide": "Righe valide",
    "partecipazioni_create": "Partecipazioni inserite",
    "gia_presenti": "Partecipazioni già presenti",
    "conflitti": "Conflitti",
    "pdf_caricati": "PDF caricati",
    "gruppi_applicati": "Gruppi aggiornati dalle autorizzazioni",
    "gruppi_creati": "Gruppi creati",
    "gruppi_aggiornati": "Gruppi aggiornati",
    "capi_creati": "Capi nuovi",
    "capi_aggiornati": "Capi aggiornati",
    "capi_riattivati": "Capi rientrati dall'archivio",
    "capi_disattivati": "Capi disattivati",
    "censimenti_creati": "Censimenti creati",
    "censimenti_aggiornati": "Censimenti aggiornati",
    "trasferimenti_rilevati": "Trasferimenti rilevati",
    "capi_spostati_di_gruppo": "Capi spostati di gruppo",
    "incarichi_creati": "Incarichi creati",
    "incarichi_cessati": "Incarichi chiusi",
    "capi_impattati": "Capi con incarichi modificati",
    "allowlist_aggiornate": "Voci dell'allowlist aggiornate",
    "anomalie_bloccanti": "Anomalie bloccanti",
    "avvisi": "Avvisi",
}


def etichetta(chiave: str) -> str:
    if chiave in ETICHETTE:
        return ETICHETTE[chiave]
    testo = chiave.replace("_", " ")
    return testo[:1].upper() + testo[1:]


def conteggi_leggibili(conteggi: dict) -> list[tuple[str, object]]:
    """Coppie (etichetta, valore); le chiavi sconosciute in fondo."""
    posizione = {chiave: n for n, chiave in enumerate(ETICHETTE)}
    ordinate = sorted(conteggi, key=lambda c: (posizione.get(c, len(posizione)), c))
    return [(etichetta(chiave), conteggi[chiave]) for chiave in ordinate]
