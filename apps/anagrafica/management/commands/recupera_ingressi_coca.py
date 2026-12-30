from django.core.management.base import BaseCommand

from apps.anagrafica.importazione_autorizzazioni import recupera_ingressi_dai_pdf


class Command(BaseCommand):
    help = (
        "Legge l'anno di ingresso in Co.Ca. dalle autorizzazioni PDF già importate, per i "
        "capi in attesa di ricerca soci che non ce l'hanno. Senza --conferma dice solo quanti "
        "sono, senza scrivere nulla."
    )

    def add_arguments(self, parser):
        parser.add_argument("--conferma", action="store_true", help="Scrive gli anni trovati.")

    def handle(self, *args, **options):
        esito = recupera_ingressi_dai_pdf(scrivi=options["conferma"])
        self.stdout.write(
            f"PDF letti: {esito.pdf_letti}, illeggibili: {esito.pdf_illeggibili}. "
            f"Anni {'salvati' if options['conferma'] else 'da salvare'}: {esito.recuperati}."
        )
