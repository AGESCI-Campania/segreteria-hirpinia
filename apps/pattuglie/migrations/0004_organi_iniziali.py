"""Le tre pattuglie di branca, il Consiglio e il Comitato esistono sempre. La
composizione la calcola `composizione.ricalcola_tutto()`, a ogni import e nel
comando `pattuglie_periodico`: qui nessun dato di persone."""

from django.db import migrations

ORGANI = [
    ("BRANCA", "Pattuglia L/C", "LC"),
    ("BRANCA", "Pattuglia E/G", "EG"),
    ("BRANCA", "Pattuglia R/S", "RS"),
    ("CONSIGLIO", "Consiglio di Zona", ""),
    ("COMITATO", "Comitato di Zona", ""),
]


def crea(apps, schema_editor):
    Organo = apps.get_model("pattuglie", "Organo")
    Incarico = apps.get_model("pattuglie", "IncaricoZona")
    for tipo, nome, branca in ORGANI:
        Organo.objects.get_or_create(tipo=tipo, nome=nome, defaults={"branca": branca})
    for incarico in Incarico.objects.exclude(pattuglia="NESSUNA"):
        if incarico.pattuglia == "AUTORIZZAZIONI":
            incarico.organo = Organo.objects.get(tipo="BRANCA", branca=incarico.ruolo_branca)
        else:
            incarico.nome_pattuglia = f"Pattuglia {incarico.nome}"[:120]
            incarico.organo, _ = Organo.objects.get_or_create(
                tipo="INCARICO", nome=incarico.nome_pattuglia
            )
        incarico.save(update_fields=["organo", "nome_pattuglia"])


class Migration(migrations.Migration):

    dependencies = [("pattuglie", "0003_organi")]

    operations = [migrations.RunPython(crea, migrations.RunPython.noop)]
