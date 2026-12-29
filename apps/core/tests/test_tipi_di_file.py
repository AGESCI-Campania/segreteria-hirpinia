"""I campi delle importazioni mostrano solo i file del tipo giusto."""

import pytest

from apps.anagrafica import forms as anagrafica
from apps.assemblee import forms as assemblee
from apps.contributi import forms as contributi


@pytest.mark.parametrize("modulo", [anagrafica, assemblee, contributi])
def test_ogni_campo_file_ha_il_filtro(modulo):
    campi = [
        campo
        for form in vars(modulo).values()
        # L'allegato di una partecipazione può essere di qualunque tipo.
        if form is not contributi.AllegatoPartecipazioneForm
        for nome, campo in getattr(form, "base_fields", {}).items()
        if nome in ("file", "files") and campo.__class__.__name__.endswith("FileField")
    ]
    assert campi
    assert all(campo.widget.attrs.get("accept") for campo in campi)
