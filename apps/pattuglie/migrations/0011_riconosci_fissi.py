"""Riconosce come fissi gli incarichi che ci sono già, per ruolo e branca e mai
per nome. Nomi e nomine non cambiano; quelli che mancano li crea
`organigramma.assicura_incarichi_fissi()`. Gli incarichi dei membri del Comitato
non si convertono: ognuno resta ordinario."""

from django.db import migrations

# (codice, ruolo, branca, partecipazione al Comitato, diarchia): i valori della
# tabella `INCARICHI_FISSI` al momento della migrazione.
FISSI = [
    ("RDZ", "RDZ", "", "CON_VOTO", True),
    ("AEZ", "AEZ", "", "CON_VOTO", False),
    ("IABZ_LC", "IABZ", "LC", "NO", True),
    ("IABZ_EG", "IABZ", "EG", "NO", True),
    ("IABZ_RS", "IABZ", "RS", "NO", True),
]


def riconosci(apps, schema_editor):
    Incarico = apps.get_model("pattuglie", "IncaricoZona")
    anni = list(Incarico.objects.order_by().values_list("anno_scout", flat=True).distinct())
    for anno in anni:
        for codice, ruolo, branca, comitato, diarchia in FISSI:
            candidati = Incarico.objects.filter(
                anno_scout=anno, ruolo_tipo=ruolo, ruolo_branca=branca
            )
            # Vale quello con nomine, poi il più vecchio.
            scelto = min(candidati, key=lambda i: (not i.nomine.exists(), i.pk), default=None)
            if scelto is None:
                continue
            scelto.fisso = codice
            # Su un fisso non si potrebbero più correggere dalla pagina.
            scelto.partecipa_comitato = comitato
            posti = {"M", "F"} if diarchia else {"UNICO"}
            if set(scelto.nomine.values_list("posto", flat=True)) <= posti:
                scelto.diarchia = diarchia
            scelto.save(update_fields=["fisso", "partecipa_comitato", "diarchia"])


class Migration(migrations.Migration):

    dependencies = [("pattuglie", "0010_incarichi_fissi")]

    operations = [migrations.RunPython(riconosci, migrations.RunPython.noop)]
