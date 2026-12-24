"""Le tre email del modulo Pattuglie (apps/pattuglie/avvisi_email.py), perché
compaiano in Impostazioni › Template email. I testi sono identici ai predefiniti
in `templates/pattuglie/email/`."""

from django.db import migrations, models

_TEMPLATES = [
    {
        "codice": "pattuglie_convocazione",
        "oggetto": "Segreteria Hirpinia — {{ organo }}: convocazione",
        "corpo_testo": (
            "Ciao {{ nome }},\n"
            "\n"
            "è convocata una riunione: {{ organo }}.\n"
            "\n"
            "{{ titolo }}\n"
            "Quando: {{ quando }}\n"
            "Dove: {{ luogo }}\n"
            "\n"
            "Ordine del giorno:\n"
            "{{ ordine_del_giorno }}\n"
            "\n"
            "{{ link }}\n"
            "\n"
            "{{ invito_registrazione }}\n"
        ),
        "corpo_html": "",
    },
    {
        "codice": "pattuglie_promemoria",
        "oggetto": "Segreteria Hirpinia — {{ organo }}: promemoria",
        "corpo_testo": (
            "Ciao {{ nome }},\n"
            "\n"
            "ti ricordiamo la prossima riunione: {{ organo }}.\n"
            "\n"
            "{{ titolo }}\n"
            "Quando: {{ quando }}\n"
            "Dove: {{ luogo }}\n"
            "\n"
            "Ordine del giorno:\n"
            "{{ ordine_del_giorno }}\n"
            "\n"
            "{{ link }}\n"
            "\n"
            "{{ invito_registrazione }}\n"
        ),
        "corpo_html": "",
    },
    {
        "codice": "pattuglie_verbale",
        "oggetto": "Segreteria Hirpinia — {{ organo }}: verbale",
        "corpo_testo": (
            "Ciao {{ nome }},\n"
            "\n"
            "è pubblicato il verbale della riunione di {{ quando }}: {{ organo }}.\n"
            "\n"
            "{{ accesso_verbale }}\n"
            "\n"
            "{{ invito_registrazione }}\n"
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
        ("core", "0019_nome_piattaforma_nei_template_email"),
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
                    ("codice_voto", "Assemblea — codice di voto"),
                    ("nomina_assemblea", "Assemblea — nomina"),
                    ("pattuglie_convocazione", "Pattuglie e Consiglio — convocazione"),
                    ("pattuglie_promemoria", "Pattuglie e Consiglio — promemoria"),
                    ("pattuglie_verbale", "Pattuglie e Consiglio — verbale pubblicato"),
                ],
                max_length=30,
                unique=True,
            ),
        ),
        migrations.RunPython(crea_template, rimuovi_template),
    ]
