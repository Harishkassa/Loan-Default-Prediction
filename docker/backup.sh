#!/bin/sh
# Makes a backup once a day, and at the start if the newest is older than a day (the computer may
# have been off). `backup.sh once` makes one now. Nothing is ever deleted here.
#
#   database_<date and time>.dump     every day; read back with scripts/restore_backup.py
#   artifacts_<fingerprint>.tar.gz    the models, only when they have changed
#   mlruns_<fingerprint>.tar.gz       the MLflow runs, only when they have changed
#   raw_<fingerprint>.tar.gz          the raw data, only when it has changed
#
# A file gets its name only when it is complete, so a half-finished one is never taken for a good one.
set -eu
umask 077
PGPASSWORD=$(cat /run/secrets/db_password)
export PGPASSWORD

save_database() {
    file=/backups/database_$(date -u +%Y-%m-%d_%H-%M).dump
    pg_dump --format=custom --no-owner --file=/backups/unfinished.dump || return 1
    pg_restore --list /backups/unfinished.dump >/dev/null || return 1
    mv /backups/unfinished.dump "$file" || return 1
    echo "Saved $file ($(du -h "$file" | cut -f1))"
}

save_folder() {
    fingerprint=$(cd "/files/$1" && find . -type f -print0 | sort -z | xargs -0 -r md5sum | md5sum | cut -c1-12)
    file=/backups/$1_$fingerprint.tar.gz
    if [ -e "$file" ]; then
        return 0
    fi
    tar -czf /backups/unfinished.tar.gz -C /files "$1" || return 1
    gzip -t /backups/unfinished.tar.gz || return 1
    mv /backups/unfinished.tar.gz "$file" || return 1
    echo "Saved $file ($(du -h "$file" | cut -f1))"
}

# The database comes last: its date tells the alerts that the whole backup worked.
save_all() {
    save_folder artifacts && save_folder mlruns && save_folder raw && save_database
}

if [ "${1:-}" = once ]; then
    save_all
    exit
fi
while true; do
    # 1430 minutes: a little under a day, so the time of day does not slowly move.
    if [ -z "$(find /backups -maxdepth 1 -name 'database_*.dump' -mmin -1430)" ]; then
        save_all || echo "The backup failed. Next try in 10 minutes" >&2
    fi
    sleep 600
done
