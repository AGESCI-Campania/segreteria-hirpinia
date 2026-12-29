"""Scelta preferenziale nel Comitato: di partenza solo per le deleghe che gestiscono
la Formazione Capi, affidate per tradizione a chi ne fa parte."""

from django.db import migrations, models


def deleghe_formazione_capi(apps, schema_editor):
    apps.get_model("pattuglie", "IncaricoZona").objects.filter(
        area="DELEGHE", gestisce_foca=True
    ).update(preferenza_comitato=True)


class Migration(migrations.Migration):

    dependencies = [
        ("pattuglie", "0019_iscritto_solo_invio"),
    ]

    operations = [
        migrations.AddField(
            model_name="incaricozona",
            name="preferenza_comitato",
            field=models.BooleanField(
                db_default=False,
                default=False,
                help_text="Solo per le deleghe. Chi nomina vede prima i membri del Comitato, ma può scegliere chiunque.",
                verbose_name="Scelta preferenziale nel Comitato",
            ),
        ),
        migrations.RunPython(deleghe_formazione_capi, migrations.RunPython.noop),
    ]
