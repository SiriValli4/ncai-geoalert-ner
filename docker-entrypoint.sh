#!/bin/sh
# Hand volume mount points to appuser, then drop root. Non-recursive on purpose:
# files created later are already owned by appuser, and -R is slow on big volumes.
set -e
if [ "$(id -u)" = "0" ]; then
    for d in /srv/state /srv/media; do
        [ -d "$d" ] && chown appuser:appuser "$d" || true
    done
    # setpriv keeps root's HOME; asyncpg then tries to read /root/.postgresql and fails.
    export HOME=/home/appuser
    exec setpriv --reuid=10001 --regid=10001 --init-groups "$@"
fi
exec "$@"
