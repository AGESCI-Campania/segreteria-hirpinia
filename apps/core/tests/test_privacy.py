import pytest
from django.urls import reverse


@pytest.mark.django_db
def test_informativa_pubblica_con_i_servizi_esterni(client):
    """Senza login. Un servizio esterno in più va dichiarato qui e nella pagina."""
    risposta = client.get(reverse("core:privacy"))
    assert risposta.status_code == 200
    testo = risposta.content.decode()
    for servizio in ("Google Workspace", "Google Gruppi", "openrouteservice", "jsDelivr"):
        assert servizio in testo
    assert "Mailing list" in testo
