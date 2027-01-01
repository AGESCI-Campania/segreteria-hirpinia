"""La versione installata, per capire se una pagina aperta è rimasta indietro."""

from __future__ import annotations

import tomllib
from functools import lru_cache

from django.conf import settings
from django.utils.crypto import salted_hmac


@lru_cache(maxsize=1)
def versione_app() -> str:
    """Una sigla che cambia a ogni release. Non è il numero di versione: la legge anche chi non
    ha fatto l'accesso. Vuota se non si può sapere: nessuna pagina si aggiorna."""
    try:
        progetto = tomllib.loads((settings.BASE_DIR / "pyproject.toml").read_text())
        versione = progetto["project"]["version"]
    except OSError, KeyError, tomllib.TOMLDecodeError:
        return ""
    return salted_hmac("catello.versione", versione, algorithm="sha256").hexdigest()[:16]
