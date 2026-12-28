"""Il Comitato di Zona Allargato esiste sempre, come il Consiglio e il Comitato. Vi
sono invitati gli incaricati di Branche e Settori che non sono già in Comitato."""

from django.db import migrations


def crea(apps, schema_editor):
    Organo = apps.get_model("pattuglie", "Organo")
    Incarico = apps.get_model("pattuglie", "IncaricoZona")
    Organo.objects.get_or_create(tipo="ALLARGATO", defaults={"nome": "Comitato di Zona Allargato"})
    Incarico.objects.filter(area__in=["BRANCHE", "SETTORI"], partecipa_comitato="NO").update(
        invitato_allargato=True
    )


class Migration(migrations.Migration):

    dependencies = [("pattuglie", "0013_comitato_allargato")]

    operations = [migrations.RunPython(crea, migrations.RunPython.noop)]
