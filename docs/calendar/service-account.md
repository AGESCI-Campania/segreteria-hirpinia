# Copia degli appuntamenti su Google Calendar

La piattaforma può copiare riunioni ed eventi su un calendario Google della Zona.
La copia è in una sola direzione: ciò che si cambia su Google non torna indietro e
viene sovrascritto alla prima modifica dell'appuntamento.

Sul calendario vanno solo **titolo, orario e luogo**. Le riunioni del Comitato di Zona
e del Comitato Allargato non vengono copiate, perché in piattaforma le vede solo chi ne fa
parte: per quelle c'è il link personale al calendario.

## Che cosa preparare su Google

1. In Google Cloud, nel progetto della Zona, abilitare **Google Calendar API**.
2. Creare un account di servizio (o usare quello già creato per Drive) e scaricarne la
   chiave JSON. Non va mai messa nel repository.
3. In Google Calendar creare un calendario dedicato. In «Impostazioni e condivisione»
   condividerlo con l'indirizzo dell'account di servizio, permesso **«Apportare
   modifiche agli eventi»**.
4. Copiare l'**ID calendario** dalla sezione «Integra calendario».

## Configurazione

In `.env`:

```
CALENDAR_ID=...@group.calendar.google.com
CALENDAR_SERVICE_ACCOUNT_JSON={"type":"service_account", ...}
# oppure il percorso del file montato nel container:
# CALENDAR_SERVICE_ACCOUNT_FILE=/run/secrets/calendar-service-account.json
CALENDAR_EXTRA=calendar
```

`CALENDAR_EXTRA` installa le librerie necessarie quando si costruisce l'immagine, quindi
serve un nuovo `docker compose -f compose.prod.yaml up -d --build`.

## Come funziona

Ogni modifica prova subito a scrivere su Google. Se non riesce, il servizio
`pattuglie-periodico` riprova ogni ora; gli errori sono nel log dell'applicazione. Alla
prima attivazione vengono copiati anche gli appuntamenti già presenti.

Ambienti diversi (sviluppo e produzione) devono usare calendari diversi: l'identificativo
degli eventi dipende solo dal numero dell'appuntamento.
