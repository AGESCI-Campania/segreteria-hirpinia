"""I template non mostrano sigle interne né commenti: `{# #}` vale su una riga
sola, su più righe Django lo stampa nella pagina."""

import re
from pathlib import Path

from django.conf import settings

SIGLE = re.compile(r"\b[DAM]-\d{1,2}\b|\bE9001\b|\b(?:SEGRETERIA|ADMIN)/")
COMMENTI = re.compile(r"\{#.*?#\}|\{% comment.*?%\}.*?\{% endcomment %\}|<!--.*?-->", re.S)
RADICE = Path(settings.BASE_DIR)
TEMPLATE = [*RADICE.glob("templates/**/*.html"), *RADICE.glob("apps/*/templates/**/*.html")]


def test_nessun_commento_su_piu_righe():
    trovati = [
        f"{f.relative_to(RADICE)}:{n}"
        for f in TEMPLATE
        for n, riga in enumerate(f.read_text().splitlines(), 1)
        if riga.count("{#") != riga.count("#}")
    ]
    assert not trovati


def test_nessuna_sigla_interna_nei_testi():
    trovati = {
        str(f.relative_to(RADICE)): SIGLE.findall(COMMENTI.sub("", f.read_text())) for f in TEMPLATE
    }
    assert TEMPLATE and not {f: s for f, s in trovati.items() if s}
