"""Le due email del contributo Fo.Ca. (apps/contributi/avvisi_email.py), perché
compaiano in Impostazioni › Template email. I testi sono identici ai predefiniti
in `templates/contributi/email/`."""

from django.db import migrations, models

_TEMPLATES = [
    {
        "codice": "contributo_documenti",
        "oggetto": "Segreteria Hirpinia — contributo Fo.Ca.: servono documenti",
        "corpo_testo": (
            "Ciao,\n"
            "\n"
            "per la partecipazione di {{ capo }} ({{ gruppo }}) a «{{ tipologia }}», "
            "contributo Fo.Ca. {{ campagna }}, servono dei documenti:\n"
            "\n"
            "{{ motivo }}\n"
            "\n"
            "Li carichi da qui: {{ link }}\n"
            "\n"
            "— Segreteria Hirpinia, AGESCI Zona Hirpinia\n"
        ),
        "corpo_html": "",
    },
    {
        "codice": "contributo_respinta",
        "oggetto": "Segreteria Hirpinia — contributo Fo.Ca.: partecipazione respinta",
        "corpo_testo": (
            "Ciao,\n"
            "\n"
            "la partecipazione di {{ capo }} ({{ gruppo }}) a «{{ tipologia }}», "
            "contributo Fo.Ca. {{ campagna }}, è stata respinta.\n"
            "\n"
            "Motivo: {{ causale }}\n"
            "\n"
            "Dettagli: {{ link }}\n"
            "\n"
            "— Segreteria Hirpinia, AGESCI Zona Hirpinia\n"
        ),
        "corpo_html": "",
    },
]


def crea_template(apps, schema_editor):
    TemplateEmail = apps.get_model("core", "TemplateEmail")
    for dati in _TEMPLATES:
        TemplateEmail.objects.get_or_create(codice=dati["codice"], defaults=dati)


def rimuovi_template(apps, schema_editor):
    TemplateEmail = apps.get_model("core", "TemplateEmail")
    TemplateEmail.objects.filter(codice__in=[dati["codice"] for dati in _TEMPLATES]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0023_caselle_mailing_list"),
    ]

    operations = [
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
                    ("contributo_documenti", "Contributo Fo.Ca. — documenti richiesti"),
                    ("contributo_respinta", "Contributo Fo.Ca. — partecipazione respinta"),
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
