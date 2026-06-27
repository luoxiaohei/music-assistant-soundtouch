#!/bin/sh
# Remove the Bose SoundTouch provider from a running Music Assistant container
# and restart it. (Does not touch your MA provider config; just the code.)
#
# Usage: sh scripts/uninstall_provider.sh [--ma-id ID] [--python-version pythonX.Y] [--no-restart]

set -eu

PROVIDER_DIR="soundtouch"
MA_ID=""
PYTHON_VERSION=""
NO_RESTART=0

log() { printf '[%s] %s\n' "$(date '+%H:%M:%S')" "$*"; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

while [ $# -gt 0 ]; do
    case "$1" in
        --ma-id) shift; MA_ID="${1:-}" ;;
        --python-version) shift; PYTHON_VERSION="${1:-}" ;;
        --no-restart) NO_RESTART=1 ;;
        *) die "unknown option: $1" ;;
    esac
    shift || true
done

command -v docker >/dev/null 2>&1 || die "docker not found"

if [ -z "$MA_ID" ]; then
    MA_ID="$(docker ps --format '{{.Names}}\t{{.Image}}' \
             | awk -F'\t' '$2 ~ /music-assistant\/server/ {print $1; exit}')"
    [ -z "$MA_ID" ] && MA_ID="$(docker ps --format '{{.Names}}' | grep -iE '^music.?assistant$' | head -n1 || true)"
    [ -z "$MA_ID" ] && die "could not auto-detect MA container; pass --ma-id ID"
fi

if [ -z "$PYTHON_VERSION" ]; then
    PYTHON_VERSION="$(docker exec "$MA_ID" sh -c 'ls /app/venv/lib/' | grep -E '^python3\.[0-9]+$' | head -n1)"
fi

DST="/app/venv/lib/$PYTHON_VERSION/site-packages/music_assistant/providers/$PROVIDER_DIR"
log "Removing $MA_ID:$DST"
docker exec "$MA_ID" rm -rf "$DST" || die "remove failed"

if [ "$NO_RESTART" -ne 1 ]; then
    log "Restarting $MA_ID..."
    docker restart "$MA_ID" >/dev/null
fi
log "Done. (Remember to also remove the provider in MA Settings -> Providers if added.)"
