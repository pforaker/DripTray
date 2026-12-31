#!/bin/sh
set -e

PUID=${PUID:-99}
PGID=${PGID:-100}

mkdir -p /data/uploads
if [ "$(stat -c '%u:%g' /data 2>/dev/null)" != "$PUID:$PGID" ]; then
    chown -R "$PUID:$PGID" /data
fi

exec setpriv --reuid="$PUID" --regid="$PGID" --clear-groups uvicorn app.main:app --host 0.0.0.0 --port 8080
