"""I tutoraggi già salvati seguono le nuove regole: finiscono con l'anno associativo
e un gruppo ne ha uno solo alla volta."""

import datetime

from django.db import migrations
from django.db.models import F

UN_GIORNO = datetime.timedelta(days=1)


def _chiusura_anno(dal):
    return datetime.date(dal.year + 1 if dal.month >= 10 else dal.year, 9, 30)


def un_tutor_per_gruppo(apps, schema_editor):
    Tutoraggio = apps.get_model("pattuglie", "Tutoraggio")
    ultimo = {}
    # Quelli annullati (`al` prima di `dal`) restano come sono.
    for t in Tutoraggio.objects.filter(al__gte=F("dal")).order_by("gruppo_id", "dal", "pk"):
        if t.al > _chiusura_anno(t.dal):
            t.al = _chiusura_anno(t.dal)
            t.save(update_fields=["al"])
        prima = ultimo.get(t.gruppo_id)
        if prima is not None and prima.al >= t.dal:
            prima.al = t.dal - UN_GIORNO
            prima.save(update_fields=["al"])
        ultimo[t.gruppo_id] = t


class Migration(migrations.Migration):
    dependencies = [("pattuglie", "0019_iscritto_solo_invio")]

    operations = [migrations.RunPython(un_tutor_per_gruppo, migrations.RunPython.noop)]
