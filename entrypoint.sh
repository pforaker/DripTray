#!/bin/sh
set -e

PUID=${PUID:-99}
PGID=${PGID:-100}

mkdir -p /data/uploads
chown -R "$PUID:$PGID" /data

exec setpriv --reuid="$PUID" --regid="$PGID" --clear-groups uvicorn app.main:app --host 0.0.0.0 --port 8080
