"""Punti all'ordine del giorno di Consiglio e Comitato, dai modelli della Zona.
«Varie ed eventuali» non c'è: ha una sua sezione in ogni verbale."""

from django.db import migrations

PUNTI = {
    "CONSIGLIO": [
        "formazione e crescita delle Comunità capi attraverso la presenza e il ruolo dei Capi Gruppo",
        "tutela, sostenimento e valorizzazione della proposta educativa delle Comunità capi",
        "circolazione delle informazioni e delle esperienze",
        "approvazione del Programma di Zona e verifica della sua attuazione",
        "predisposizione del Progetto di Zona, secondo le indicazioni dell’Assemblea di Zona",
        "concretizzazione sugli orientamenti associativi espressi dalle Strategie nazionali d'intervento",
        "contributo sulla realizzazione delle linee di politica associativa espresse dal Consiglio generale",
        "contributo sull’istruzione dell'Assemblea di Zona",
        "parere sul bilancio preventivo di Zona",
        "eventuale assunzione dei compiti del Comitato, qualora deliberato in tal senso dall’Assemblea, affidando a membri del Consiglio stesso gli incarichi alle Branche e quelli previsti in base al Progetto di Zona",
    ],
    "COMITATO": [
        "autorizzazione del censimento dei Gruppi e delle unità di pertinenza della Zona",
        "formazione di nuovi Gruppi e unità di pertinenza della Zona",
        "nomina degli Incaricati alla Branca di Zona e degli altri eventuali Incaricati di Zona previsti",
        "segnalazione dei capi disponibili ad assumere gli incarichi di capo campo degli eventi per soci giovani di pertinenza della Regione",
        "proposta di nomina degli assistant, dei capi campo e degli assistenti ecclesiastici degli eventi formativi per soci adulti di pertinenza della Regione",
        "predisposizione del Programma, da sottoporre all’approvazione del Consiglio di Zona",
        "verifica e aggiornamento dei mandati affidati",
        "atti di straordinaria amministrazione",
        "predisposizione dei bilanci",
        "proposta di nomina alla competente autorità ecclesiastica degli assistenti ecclesiastici previsti al livello di Zona",
    ],
}


def crea(apps, schema_editor):
    PuntoPredefinito = apps.get_model("pattuglie", "PuntoPredefinito")
    for tipo, titoli in PUNTI.items():
        for ordine, titolo in enumerate(titoli, start=1):
            PuntoPredefinito.objects.get_or_create(
                tipo_organo=tipo, titolo=titolo, defaults={"ordine": ordine}
            )


class Migration(migrations.Migration):

    dependencies = [("pattuglie", "0005_riunioni")]

    operations = [migrations.RunPython(crea, migrations.RunPython.noop)]
