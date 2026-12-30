"""App installabile sul telefono, solo online."""

from __future__ import annotations

import re

import pytest
from django.conf import settings
from django.contrib.staticfiles import finders
from django.urls import reverse
from PIL import Image

pytestmark = pytest.mark.django_db


def test_manifest_pubblico_con_cio_che_serve_per_installare(client):
    risposta = client.get("/manifest.webmanifest")
    assert risposta.status_code == 200
    assert risposta["Content-Type"] == "application/manifest+json"
    dati = risposta.json()
    assert dati["display"] == "standalone" and dati["start_url"] == "/"
    assert {i["sizes"] for i in dati["icons"]} == {"192x192", "512x512"}
    for icona in dati["icons"]:
        file = finders.find(icona["src"].removeprefix(settings.STATIC_URL))
        larghezza, altezza = Image.open(file).size
        assert f"{larghezza}x{altezza}" == icona["sizes"]


def test_ogni_pagina_con_il_menu_collega_il_manifest(client):
    html = client.get(reverse("core:privacy")).content.decode()
    assert '<link rel="manifest" href="/manifest.webmanifest">' in html
    assert 'rel="apple-touch-icon"' in html


def test_le_pagine_del_voto_non_propongono_l_app():
    base = (settings.BASE_DIR / "templates/voto/base_voto.html").read_text()
    assert "manifest" not in base and "installa-app" not in base


def test_nessun_service_worker():
    """Solo online, per decisione di Andrea: niente pagine o dati conservati sul telefono."""
    for script in (settings.BASE_DIR / "static/js").glob("*.js"):
        assert "serviceWorker" not in script.read_text()


@pytest.mark.parametrize(
    ("indirizzo", "atteso"),
    [
        ("/note-spese/4/pdf/", True),
        ("/note-spese/allegati/2/scarica/", True),
        ("/contributi/campagne/1/riepilogo.pdf", True),
        ("/contributi/campagne/1/partecipazioni/modello.xlsx", True),
        ("/assemblee/1/file/tracciato-app/", True),
        ("/assemblee/1/file/foglio-presenze/", True),
        ("/assemblee/1/sedute/2/verbale/pdf/", True),
        ("/assemblee/1/email/import/3/anomalie.csv", True),
        ("/organi-di-zona/calendario/5/verbale/word/", True),
        ("/organi-di-zona/calendario/5/allegati/6/", True),
        ("/note-spese/esporta/", False),
        ("/note-spese/4/", False),
        ("/assemblee/1/sedute/2/verbale/", False),
        ("/organi-di-zona/calendario/5/", False),
    ],
)
def test_su_iphone_si_riconoscono_i_link_ai_file(indirizzo, atteso):
    script = (settings.BASE_DIR / "static/js/file-iphone.js").read_text()
    regola = re.search(r"var FILE = /(.+)/;", script)[1].replace(r"\/", "/")
    assert bool(re.search(regola, indirizzo)) is atteso
