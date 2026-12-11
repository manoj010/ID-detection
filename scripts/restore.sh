#!/usr/bin/env bash
# Replace the database and the stored images with one backup: restore.sh <date-time folder>
# Stop the api first. Everything made after that backup is lost.
set -euo pipefail

from="/backups/${1:?Say which backup: restore.sh 20261211-020000 (see the backups folder)}"
# both halves must be readable before anything is removed
gzip -t "$from/database.sql.gz"
tar -tzf "$from/storage.tar.gz" > /dev/null

sql() { mysql -h mysql -u id_verify "$@"; }
sql -e 'DROP DATABASE IF EXISTS id_verify; CREATE DATABASE id_verify CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci'
gunzip -c "$from/database.sql.gz" | sql id_verify
find /data/storage -mindepth 1 -delete
tar -xzf "$from/storage.tar.gz" -C /data
echo "Restored $1. Start the api again."
