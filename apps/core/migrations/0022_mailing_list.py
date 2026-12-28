"""Dominio e proprietario delle mailing list (D-74) e il testo dell'avviso alla
Segreteria, identico al predefinito in `templates/pattuglie/email/mailing_list.txt`."""

import django.core.validators
from django.db import migrations, models

_TEMPLATE = {
    "codice": "pattuglie_mailing_list",
    "oggetto": "Segreteria Hirpinia — una mailing list si è fermata",
    "corpo_testo": (
        "Ciao,\n"
        "\n"
        "la mailing list «{{ lista }}» non si aggiorna più.\n"
        "\n"
        "{{ motivo }}\n"
        "\n"
        "Finché non la controlli, gli iscritti restano quelli di adesso:\n"
        "{{ link }}\n"
    ),
    "corpo_html": "",
}


def crea_template(apps, schema_editor):
    TemplateEmail = apps.get_model("core", "TemplateEmail")
    TemplateEmail.objects.get_or_create(codice=_TEMPLATE["codice"], defaults=_TEMPLATE)


def rimuovi_template(apps, schema_editor):
    TemplateEmail = apps.get_model("core", "TemplateEmail")
    TemplateEmail.objects.filter(codice=_TEMPLATE["codice"]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0021_modulo_pattuglie_attivo"),
    ]

    operations = [
        migrations.AddField(
            model_name="impostazionipiattaforma",
            name="mailing_list_dominio",
            field=models.CharField(
                blank=True,
                default="agescihirpinia.it",
                help_text="Non si cambia finché c'è una lista accesa.",
                max_length=100,
                validators=[django.core.validators.DomainNameValidator()],
                verbose_name="Dominio delle mailing list",
            ),
        ),
        migrations.AddField(
            model_name="impostazionipiattaforma",
            name="mailing_list_proprietario",
            field=models.EmailField(
                blank=True,
                default="",
                help_text=(
                    "La casella della Segreteria sul dominio delle mailing list. È proprietaria "
                    "di ogni lista e può sempre approvare i messaggi, ma non ne riceve copia."
                ),
                max_length=254,
                verbose_name="Proprietario delle mailing list",
            ),
        ),
        migrations.AlterField(
            model_name="templateemail",
            name="codice",
            field=models.CharField(
                choices=[
                    ("invito_attivazione", "Invito di attivazione"),
                    ("fine_impersonificazione", "Fine impersonificazione"),
                    ("delega_creata", "Delega creata"),
                    ("delega_revocata", "Delega revocata"),
                    ("incarico_assegnato", "Incarico assegnato"),
                    ("incarico_cessato", "Incarico cessato"),
                    ("nota_spese_rilievo", "Nota spese — rilievo"),
                    ("nota_spese_approvata", "Nota spese — approvata"),
                    ("nota_spese_respinta", "Nota spese — respinta"),
                    ("nota_spese_liquidata", "Nota spese — liquidata"),
                    ("nota_spese_promemoria", "Nota spese — promemoria"),
                    ("nota_spese_report_gestori", "Nota spese — report gestori"),
                    ("codice_voto", "Assemblea — codice di voto"),
                    ("nomina_assemblea", "Assemblea — nomina"),
                    ("pattuglie_convocazione", "Pattuglie e Consiglio — convocazione"),
                    ("pattuglie_promemoria", "Pattuglie e Consiglio — promemoria"),
                    ("pattuglie_verbale", "Pattuglie e Consiglio — verbale pubblicato"),
                    ("pattuglie_mailing_list", "Pattuglie e Consiglio — mailing list ferma"),
                ],
                max_length=30,
                unique=True,
            ),
        ),
        migrations.RunPython(crea_template, rimuovi_template),
    ]
