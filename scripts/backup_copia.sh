#!/usr/bin/env bash
# Copia i backup notturni dal server a questo computer (docs/docker.md). Gira qui, così il
# server non ha modo di entrare. Non cancella mai una copia perché sul server non c'è più.
#
#   backup_copia.sh <host ssh>
set -euo pipefail
umask 077

HOST=${1:?serve il nome ssh del server}
QUI=${BACKUP_COPIA_CARTELLA:-$HOME/backup-catello-server}
DA_TENERE=${BACKUP_COPIA_DA_TENERE:-30}
SCRIPT_SERVER=${BACKUP_SCRIPT_SERVER:-/opt/segreteriahirpinia/scripts/backup_db.sh}
LA=backup-catello/notturni
SSH="ssh -o BatchMode=yes -o ConnectTimeout=20"
[[ $DA_TENERE =~ ^[1-9][0-9]*$ ]] || { echo "BACKUP_COPIA_DA_TENERE non valido" >&2; exit 1; }

mkdir -p "$QUI"
rsync -rt --ignore-existing --chmod=D700,F600 -e "$SSH" \
  --include='catello-*.dump' --include='catello-*-allegati.tar.gz' --exclude='*' \
  "$HOST:$LA/" "$QUI/"

mapfile -t TUTTI < <(find "$QUI" -maxdepth 1 -type f -name 'catello-*.dump' | sort -r)
if ((${#TUTTI[@]} == 0)) || [[ -z $(find "${TUTTI[0]}" -mmin -2880) ]]; then
  # I vecchi non si eliminano: potrebbero essere gli ultimi buoni.
  echo "Da più di due giorni sul server non ci sono backup nuovi da copiare." \
    | $SSH "$HOST" "$SCRIPT_SERVER --avvisa"
  exit 1
fi
for vecchio in "${TUTTI[@]:DA_TENERE}"; do
  rm -f -- "$vecchio" "${vecchio%.dump}-allegati.tar.gz"
done
$SSH "$HOST" "touch $LA/.copiato-altrove" < /dev/null
echo "Copie presenti: $((${#TUTTI[@]} < DA_TENERE ? ${#TUTTI[@]} : DA_TENERE)), l'ultima è $(basename "${TUTTI[0]}")"
