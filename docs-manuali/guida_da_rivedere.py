"""Prima di una release: quali pagine della guida (docs-utente/) descrivono
parti cambiate dalla release precedente, e per quali file. Non dice che vadano
riscritte: solo se è cambiato ciò che la pagina racconta o mostra. Segnala anche
le pagine che mancano in guida-pagine.toml e i pattern che non trovano nulla.

    python docs-manuali/guida_da_rivedere.py <tag della release precedente>
"""

from __future__ import annotations

import fnmatch
import subprocess
import sys
import tomllib
from pathlib import Path

CARTELLA = Path(__file__).parent
GUIDA = CARTELLA.parent / "docs-utente"


def da_rivedere(cambiati: list[str], pagine: dict[str, list[str]]) -> dict[str, list[str]]:
    toccate = {
        pagina: [f for f in cambiati if any(fnmatch.fnmatch(f, m) for m in modelli)]
        for pagina, modelli in pagine.items()
    }
    return {pagina: file for pagina, file in toccate.items() if file}


def problemi(esistenti: list[str], file: list[str], pagine: dict[str, list[str]]) -> list[str]:
    elenco = [f"{p}: manca in guida-pagine.toml" for p in esistenti if p not in pagine]
    elenco += [f"{p}: la pagina non esiste" for p in pagine if p not in esistenti]
    for pagina, modelli in pagine.items():
        elenco += [
            f"{pagina}: «{m}» non corrisponde a nessun file"
            for m in modelli
            if not any(fnmatch.fnmatch(f, m) for f in file)
        ]
    return elenco


def _git(*argomenti: str) -> list[str]:
    uscita = subprocess.run(["git", *argomenti], capture_output=True, text=True, check=True)
    return uscita.stdout.splitlines()


def pagine_esistenti() -> list[str]:
    trovate = (str(p.relative_to(GUIDA)) for p in GUIDA.rglob("*.md"))
    return sorted(p for p in trovate if p != "index.md")


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 0
    pagine = tomllib.loads((CARTELLA / "guida-pagine.toml").read_text())
    cambiati = _git("diff", "--name-only", f"{sys.argv[1]}..HEAD")
    for pagina, file in da_rivedere(cambiati, pagine).items():
        print(f"{pagina}: {', '.join(file)}")
    errori = problemi(pagine_esistenti(), _git("ls-files"), pagine)
    for errore in errori:
        print(f"DA SISTEMARE {errore}")
    return 1 if errori else 0


if __name__ == "__main__":
    sys.exit(main())
