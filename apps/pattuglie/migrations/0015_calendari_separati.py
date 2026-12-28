"""Un link per ciascun calendario. Quelli esistenti restano validi per il calendario di
Zona, che non contiene più le riunioni del Comitato."""

from django.db import migrations, models
from django.utils import timezone


def revoca_gli_altri(apps, schema_editor):
    """Tornando indietro ogni utente può avere un solo link valido: resta quello di Zona."""
    Token = apps.get_model("pattuglie", "TokenCalendario")
    Token.objects.exclude(calendario="ZONA").filter(revocato_il__isnull=True).update(
        revocato_il=timezone.now()
    )


class Migration(migrations.Migration):

    dependencies = [("pattuglie", "0014_allargato_iniziale")]

    operations = [
        migrations.RemoveConstraint(
            model_name="tokencalendario", name="token_calendario_uno_valido"
        ),
        migrations.AddField(
            model_name="tokencalendario",
            name="calendario",
            field=models.CharField(
                choices=[
                    ("ZONA", "Zona Hirpinia"),
                    ("COMITATO", "Comitato di Zona"),
                    ("ALLARGATO", "Comitato di Zona Allargato"),
                ],
                default="ZONA",
                max_length=10,
            ),
            preserve_default=False,
        ),
        migrations.AddConstraint(
            model_name="tokencalendario",
            constraint=models.UniqueConstraint(
                condition=models.Q(revocato_il__isnull=True),
                fields=("utente", "calendario"),
                name="token_calendario_uno_valido",
            ),
        ),
        migrations.RunPython(migrations.RunPython.noop, revoca_gli_altri),
    ]
