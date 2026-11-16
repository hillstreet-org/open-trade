#!/bin/sh
# Prepare the state directory, then hand off to the container command.
#
# A Railway volume mounted at /data arrives root-owned and empty, which hides
# the /data/state directory baked into the image. The app runs as uid 10001 and
# cannot create it, so RestartSafeStore raised PermissionError and every
# /portfolio request returned 500. Create the directory here, as root, before
# dropping privileges.
set -e

STATE_DIR="${OPEN_TRADE_STATE_DIR:-/data/state}"

# The container starts as root, so HOME is /root. After privileges drop to uid
# 10001, libpq still resolves its default sslrootcert/sslcert paths under
# $HOME/.postgresql and fails with "could not open certificate file
# /root/.postgresql/postgresql.crt: Permission denied". Point HOME at the
# runtime user's home before exec'ing.
export HOME=/home/appuser

if [ "$(id -u)" = "0" ]; then
    mkdir -p "$STATE_DIR"
    chown -R 10001:10001 "$(dirname "$STATE_DIR")" 2>/dev/null || true
    chown -R 10001:10001 "$STATE_DIR" 2>/dev/null || true
    exec setpriv --reuid=10001 --regid=10001 --clear-groups "$@"
fi

mkdir -p "$STATE_DIR" 2>/dev/null || true
exec "$@"
