#!/usr/bin/env bash
# Copy the database and the stored images to /backups/<date-time>/, again every BACKUP_EVERY_HOURS,
# and drop copies older than BACKUP_KEEP_DAYS. BACKUP_ONCE=1 makes one copy and stops.
set -euo pipefail

one() {
  local stamp part
  stamp=$(date -u +%Y%m%d-%H%M%S)
  part="/backups/.part-$stamp"  # renamed when complete, so a half-made copy is never restored
  mkdir -p "$part"
  mysqldump -h mysql -u id_verify --single-transaction --no-tablespaces id_verify | gzip > "$part/database.sql.gz"
  tar -czf "$part/storage.tar.gz" -C /data storage
  mv "$part" "/backups/$stamp"
  echo "Backup made: $stamp"
}

while true; do
  if one; then
    # only folders this script names: <8 digits>-<6 digits>
    find /backups -mindepth 1 -maxdepth 1 -type d -name '????????-??????' -mtime "+${BACKUP_KEEP_DAYS:-7}" -exec rm -rf {} +
  else
    echo "Backup FAILED" >&2
    [ -z "${BACKUP_ONCE:-}" ] || exit 1
  fi
  [ -z "${BACKUP_ONCE:-}" ] || break
  sleep "$(( ${BACKUP_EVERY_HOURS:-24} * 3600 ))"
done
