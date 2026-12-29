#!/bin/sh
# Starts my-folio inside Home Assistant as an ordinary user, not as root.
set -eu

if python -c 'import json, sys; sys.exit(not json.load(open("/data/options.json")).get("demo"))'; then
    # Made-up figures, kept in memory. Nothing real is opened or changed.
    export FOLIO_DEMO=1 FOLIO_DATA_DIR=/tmp/demo/data FOLIO_BACKUP_DIR=/tmp/demo/backups
else
    export FOLIO_DATA_DIR=/data/my-folio FOLIO_BACKUP_DIR=/data/backups
fi
mkdir -p "$FOLIO_DATA_DIR" "$FOLIO_BACKUP_DIR"
chown -R 1000:1000 "$FOLIO_DATA_DIR" "$FOLIO_BACKUP_DIR"
chmod 700 "$FOLIO_DATA_DIR" "$FOLIO_BACKUP_DIR"

exec setpriv --reuid=1000 --regid=1000 --clear-groups --inh-caps=-all --bounding-set=-all \
    --no-new-privs gunicorn wsgi:app
