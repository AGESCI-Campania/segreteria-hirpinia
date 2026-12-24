"""La piattaforma per gli utenti si chiama «Segreteria Hirpinia»: sostituisce il
nome interno nei template email già salvati, senza toccare il resto del testo."""

from django.db import migrations

CAMPI = ("oggetto", "corpo_html", "corpo_testo")


def sostituisci_nome(apps, schema_editor):
    TemplateEmail = apps.get_model("core", "TemplateEmail")
    for template in TemplateEmail.objects.all():
        cambiati = []
        for campo in CAMPI:
            testo = getattr(template, campo)
            if "Catello" in testo:
                setattr(template, campo, testo.replace("Catello", "Segreteria Hirpinia"))
                cambiati.append(campo)
        if cambiati:
            template.save(update_fields=cambiati)


class Migration(migrations.Migration):

    dependencies = [("core", "0018_template_email_nomina_assemblea")]

    operations = [migrations.RunPython(sostituisci_nome, migrations.RunPython.noop)]
