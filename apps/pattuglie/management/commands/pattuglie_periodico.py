"""Lavori periodici del modulo Pattuglie (D-72), ogni ora da un container dedicato
(`compose.prod.yaml`), mai da Celery (D-17). Ogni passo è idempotente e non
impedisce i successivi."""

import logging

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.pattuglie import avvisi_email, composizione, google_calendar, modulo, organigramma, ruoli

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Composizione delle pattuglie, ruoli da nomina, promemoria, email in sospeso, Google."

    def handle(self, *args, **options):
        if not modulo.attivo():
            self.stdout.write("Modulo Pattuglie spento: niente da fare.")
            return
        passi = {
            "Incarichi fissi creati": organigramma.assicura_incarichi_fissi_in_corso,
            "Composizioni aggiornate": transaction.atomic(composizione.ricalcola_tutto),
            "Persone con ruoli riallineati": ruoli.allinea_tutti,
            "Promemoria": avvisi_email.invia_promemoria,
            "Email riprese": avvisi_email.invia_in_coda,
            "Appuntamenti copiati su Google": google_calendar.sincronizza,
        }
        errori = 0
        for nome, passo in passi.items():
            try:
                esito = passo()
            except Exception:
                logger.exception("Passo periodico non riuscito: %s", nome)
                self.stderr.write(f"{nome}: errore, vedi il log")
                errori += 1
            else:
                self.stdout.write(f"{nome}: {'fatto' if esito is None else esito}")
        if errori:
            raise SystemExit(1)
