#!/usr/bin/env bash
# Backup del database di produzione, da cron una volta a notte (docs/docker.md).
# Scrive in ~/backup-catello/notturni e tiene gli ultimi 14. In caso di errore esce
# con un messaggio su stderr, che cron manda a MAILTO, e non elimina nulla.
# Non tocca i backup fatti a mano o prima di una release, che stanno nella cartella sopra.
set -euo pipefail
umask 077
# cron parte con un PATH minimo.
export PATH=/usr/local/bin:/usr/bin:/bin

PROGETTO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
CARTELLA=${BACKUP_CARTELLA:-$HOME/backup-catello/notturni}
DA_TENERE=${BACKUP_DA_TENERE:-14}

errore() { echo "Backup del database NON riuscito: $1" >&2; exit 1; }
[[ $DA_TENERE =~ ^[1-9][0-9]*$ ]] || errore "BACKUP_DA_TENERE non è un numero valido"

mkdir -p "$CARTELLA"
exec 9> "$CARTELLA/.lock"
flock -n 9 || errore "un altro backup è in corso"

nel_db() { docker compose -f "$PROGETTO/compose.prod.yaml" exec -T db sh -c "$1"; }

# A urna aperta le schede sono ancora nell'ordine in cui sono arrivate: una copia fatta
# ora indebolirebbe la segretezza del voto (D-71). Si salta e lo si dice.
APERTE=$(nel_db 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "select count(*) from assemblee_votazione where aperta_in_app_il is not null and chiusa_in_app_il is null"' < /dev/null) \
  || errore "il database non risponde"
[[ $APERTE == 0 ]] || errore "c'è un'urna aperta, si riprova domani notte"

FILE="$CARTELLA/catello-$(date +%Y%m%d-%H%M%S).dump"
PARZIALE="$FILE.parziale"
trap 'rm -f -- "$PARZIALE"' EXIT

nel_db 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' < /dev/null > "$PARZIALE" \
  || errore "pg_dump si è fermato"
# Rilegge tutto l'archivio, dati compresi: un file troncato non passa.
nel_db 'pg_restore -f /dev/null' < "$PARZIALE" || errore "il file non si rilegge"
nel_db 'pg_restore --list' < "$PARZIALE" | grep 'TABLE DATA public accounts_utente' > /dev/null \
  || errore "nel file mancano i dati"
mv -- "$PARZIALE" "$FILE"

# I più vecchi si eliminano solo dopo un backup riuscito; i nomi sono in ordine di data.
mapfile -t TUTTI < <(find "$CARTELLA" -maxdepth 1 -type f -name 'catello-*.dump' | sort -r)
for vecchio in "${TUTTI[@]:DA_TENERE}"; do rm -f -- "$vecchio"; done

echo "$(date '+%F %T') $(basename "$FILE") $(stat -c %s "$FILE") byte" >> "$CARTELLA/backup.log"
