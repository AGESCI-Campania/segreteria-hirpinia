#!/usr/bin/env bash
# Backup notturno di produzione, da cron (docs/docker.md): database e allegati.
# Scrive in ~/backup-catello/notturni e tiene gli ultimi 14. Se fallisce non elimina
# nulla e manda un avviso a BACKUP_AVVISA, con la posta della piattaforma.
# Non tocca i backup fatti a mano o prima di una release, che stanno nella cartella sopra.
#
#   backup_db.sh             fa il backup
#   backup_db.sh --avvisa    manda come avviso il testo letto da stdin
set -euo pipefail
umask 077
# cron parte con un PATH minimo.
export PATH=/usr/local/bin:/usr/bin:/bin

PROGETTO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
# Indirizzo e altre scelte del server, fuori dal repository.
CONFIGURAZIONE=${BACKUP_CONFIGURAZIONE:-$HOME/.config/catello-backup.conf}
# shellcheck disable=SC1090
[[ ! -f $CONFIGURAZIONE ]] || source "$CONFIGURAZIONE"
CARTELLA=${BACKUP_CARTELLA:-$HOME/backup-catello/notturni}
DA_TENERE=${BACKUP_DA_TENERE:-14}
ALLEGATI=${BACKUP_ALLEGATI:-/srv/segreteriahirpinia/media}
# Lo aggiorna chi copia i backup altrove (backup_copia.sh); si controlla solo se c'è.
COPIATO="$CARTELLA/.copiato-altrove"

compose() { docker compose -f "$PROGETTO/compose.prod.yaml" "$@"; }
nel_db() { compose exec -T db sh -c "$1"; }

avvisa() { # il testo arriva da stdin
  if [[ -z ${BACKUP_AVVISA:-} ]]; then cat >&2; return; fi
  compose exec -T -e DESTINATARIO="$BACKUP_AVVISA" web /app/.venv/bin/python manage.py shell -v 0 -c '
import os, sys
from django.core.mail import send_mail
send_mail("Backup della piattaforma: serve un controllo", sys.stdin.read(), None, [os.environ["DESTINATARIO"]])
'
}

if [[ ${1:-} == --avvisa ]]; then avvisa; exit; fi

MOTIVO="errore imprevisto"
DUMP_PARZIALE=""
ALLEGATI_PARZIALE=""
fine() {
  local uscita=$?
  rm -f -- "$DUMP_PARZIALE" "$ALLEGATI_PARZIALE"
  ((uscita == 0)) && return
  echo "Backup NON riuscito: $MOTIVO" >&2
  echo "Il backup di questa notte non è riuscito: $MOTIVO. I backup precedenti ci sono ancora." \
    | avvisa || echo "Nemmeno l'avviso è partito" >&2
}
trap fine EXIT
errore() { MOTIVO=$1; exit 1; }

[[ $DA_TENERE =~ ^[1-9][0-9]*$ ]] || errore "BACKUP_DA_TENERE non è un numero valido"
mkdir -p "$CARTELLA"
exec 9> "$CARTELLA/.lock"
flock -n 9 || errore "un altro backup è in corso"

# A urna aperta le schede sono ancora nell'ordine in cui sono arrivate: una copia fatta
# ora indebolirebbe la segretezza del voto (D-71). Si salta e lo si dice.
APERTE=$(nel_db 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "select count(*) from assemblee_votazione where aperta_in_app_il is not null and chiusa_in_app_il is null"' < /dev/null) \
  || errore "il database non risponde"
[[ $APERTE == 0 ]] || errore "c'è un'urna aperta, si riprova domani notte"

NOME="$CARTELLA/catello-$(date +%Y%m%d-%H%M%S)"
DUMP_PARZIALE="$NOME.dump.parziale"
ALLEGATI_PARZIALE="$NOME-allegati.tar.gz.parziale"

nel_db 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' < /dev/null > "$DUMP_PARZIALE" \
  || errore "il salvataggio del database si è fermato"
# Rilegge tutto l'archivio, dati compresi: un file troncato non passa.
nel_db 'pg_restore -f /dev/null' < "$DUMP_PARZIALE" || errore "la copia del database non si rilegge"
nel_db 'pg_restore --list' < "$DUMP_PARZIALE" | grep 'TABLE DATA public accounts_utente' > /dev/null \
  || errore "nella copia del database mancano i dati"
tar -C "$ALLEGATI" -czf "$ALLEGATI_PARZIALE" . || errore "il salvataggio degli allegati si è fermato"
tar -tzf "$ALLEGATI_PARZIALE" > /dev/null || errore "la copia degli allegati non si rilegge"
# Il database per ultimo: se c'è il .dump, la copia di quella notte è completa.
mv -- "$ALLEGATI_PARZIALE" "$NOME-allegati.tar.gz"
mv -- "$DUMP_PARZIALE" "$NOME.dump"

# I più vecchi si eliminano solo dopo un backup riuscito; i nomi sono in ordine di data.
mapfile -t TUTTI < <(find "$CARTELLA" -maxdepth 1 -type f -name 'catello-*.dump' | sort -r)
for vecchio in "${TUTTI[@]:DA_TENERE}"; do
  rm -f -- "$vecchio" "${vecchio%.dump}-allegati.tar.gz"
done

echo "$(date '+%F %T') $(basename "$NOME") database $(stat -c %s "$NOME.dump") allegati $(stat -c %s "$NOME-allegati.tar.gz")" \
  >> "$CARTELLA/backup.log"

if [[ -f $COPIATO && -n $(find "$COPIATO" -mmin +4320) ]]; then
  echo "I backup si fanno ancora, ma da più di tre giorni nessuno li copia fuori dal server." | avvisa \
    || { MOTIVO="il backup c'è, ma non è partito l'avviso sulla copia esterna"; exit 1; }
fi
