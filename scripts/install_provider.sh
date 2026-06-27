#!/bin/sh
# Install the Bose SoundTouch player provider into a running Music Assistant
# container (the standalone `ghcr.io/music-assistant/server` image, or the
# Home Assistant add-on).
#
# Two source modes:
#   * Local  : run from a checkout of this repo -> copies ./soundtouch
#   * Remote : piped via `curl ... | sh` -> downloads the repo tarball at --ref
#
# Usage:
#   sh scripts/install_provider.sh [--force] [--ma-id ID]
#                                  [--python-version pythonX.Y] [--ref REF]
#                                  [--no-restart]
#
# What it does:
#   1. Locates the MA container (by image, then by name).
#   2. Detects the container's Python version (/app/venv/lib/pythonX.Y).
#   3. Copies soundtouch/ into .../site-packages/music_assistant/providers/.
#   4. Restarts the container so MA picks up the new provider.
#
# NOTE on persistence: the provider lives inside the container's site-packages.
# `docker restart` keeps it, but pulling a new image / recreating the container
# wipes it -- just re-run this script after an MA upgrade.

set -eu

REPO_OWNER="luoxiaohei"
REPO_NAME="music-assistant-soundtouch"
PROVIDER_DIR="soundtouch"

REF="main"
FORCE=0
MA_ID=""
PYTHON_VERSION=""
NO_RESTART=0

log() { printf '[%s] %s\n' "$(date '+%H:%M:%S')" "$*"; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
need() { command -v "$1" >/dev/null 2>&1 || die "required command not found: $1"; }

usage() {
    cat <<EOF
Usage: sh scripts/install_provider.sh [options]

Options:
  --force, -f             Skip overwrite prompts
  --ma-id ID              MA container name/id (default: auto-detect)
  --python-version VER    e.g. python3.14 (default: auto-detect)
  --ref REF               Git ref to download in remote mode (default: main)
  --no-restart            Don't restart the container at the end
  --help, -h              Show this help
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --force|-f) FORCE=1 ;;
        --ma-id) shift; MA_ID="${1:-}" ;;
        --python-version) shift; PYTHON_VERSION="${1:-}" ;;
        --ref) shift; REF="${1:-}" ;;
        --no-restart) NO_RESTART=1 ;;
        --help|-h) usage; exit 0 ;;
        *) die "unknown option: $1 (try --help)" ;;
    esac
    shift || true
done

# --- Preflight ---------------------------------------------------------------

log "Preflight checks..."
need docker

# --- Resolve provider source (local checkout preferred) ----------------------

SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
SRC=""
TMPDIR=""
cleanup() { [ -n "$TMPDIR" ] && rm -rf "$TMPDIR"; return 0; }
trap cleanup EXIT INT TERM

if [ -d "$SCRIPT_DIR/../$PROVIDER_DIR" ]; then
    SRC="$(CDPATH= cd -- "$SCRIPT_DIR/.." && pwd)/$PROVIDER_DIR"
    log "Using local provider source: $SRC"
elif [ -d "./$PROVIDER_DIR" ]; then
    SRC="$(pwd)/$PROVIDER_DIR"
    log "Using local provider source: $SRC"
else
    need curl
    need tar
    TMPDIR="$(mktemp -d 2>/dev/null || mktemp -d -t mst)"
    URL="https://codeload.github.com/$REPO_OWNER/$REPO_NAME/tar.gz/refs/heads/$REF"
    log "Downloading $URL"
    curl -fsSL "$URL" -o "$TMPDIR/repo.tar.gz" || die "download failed (check --ref/network)"
    tar -xzf "$TMPDIR/repo.tar.gz" -C "$TMPDIR" || die "extraction failed"
    SAFE_REF="$(printf '%s' "$REF" | tr '/' '-')"
    SRC="$TMPDIR/$REPO_NAME-$SAFE_REF/$PROVIDER_DIR"
    [ -d "$SRC" ] || die "$PROVIDER_DIR/ not found in downloaded archive"
fi

# sanity: a manifest must be present
[ -f "$SRC/manifest.json" ] || die "no manifest.json in $SRC -- wrong source dir?"

# --- Detect MA container -----------------------------------------------------

if [ -z "$MA_ID" ]; then
    # prefer match by image (standalone deployments), then by add-on name pattern
    MA_ID="$(docker ps --format '{{.Names}}\t{{.Image}}' 2>/dev/null \
             | awk -F'\t' '$2 ~ /music-assistant\/server/ {print $1; exit}')"
    [ -z "$MA_ID" ] && MA_ID="$(docker ps --format '{{.Names}}' 2>/dev/null \
             | grep -E '^addon_[0-9a-f]+_music_assistant$' | head -n1 || true)"
    [ -z "$MA_ID" ] && MA_ID="$(docker ps --format '{{.Names}}' 2>/dev/null \
             | grep -iE '^music.?assistant$' | head -n1 || true)"
    [ -z "$MA_ID" ] && die "could not auto-detect MA container; pass --ma-id ID (see: docker ps)"
    log "Detected MA container: $MA_ID"
fi
docker inspect "$MA_ID" >/dev/null 2>&1 || die "container '$MA_ID' not found"

# --- Detect Python version ---------------------------------------------------

if [ -z "$PYTHON_VERSION" ]; then
    PYTHON_VERSION="$(docker exec "$MA_ID" sh -c 'ls /app/venv/lib/ 2>/dev/null' \
                      | grep -E '^python3\.[0-9]+$' | head -n1 || true)"
    [ -z "$PYTHON_VERSION" ] && die "could not detect Python version; pass --python-version pythonX.Y"
    log "Detected MA Python: $PYTHON_VERSION"
fi

DST_DIR="/app/venv/lib/$PYTHON_VERSION/site-packages/music_assistant/providers"
docker exec "$MA_ID" sh -c "[ -d '$DST_DIR' ]" \
    || die "providers dir not found in container: $DST_DIR"

# --- Confirm overwrite -------------------------------------------------------

if docker exec "$MA_ID" sh -c "[ -e '$DST_DIR/$PROVIDER_DIR' ]" && [ "$FORCE" -ne 1 ]; then
    printf '%s already exists in the container. Overwrite? [y/N] ' "$PROVIDER_DIR"
    read -r reply
    case "$reply" in y|Y|yes|YES) ;; *) die "aborted (use --force to skip)" ;; esac
fi

# --- Copy into container -----------------------------------------------------

log "Copying $PROVIDER_DIR -> $MA_ID:$DST_DIR/"
docker exec "$MA_ID" rm -rf "$DST_DIR/$PROVIDER_DIR" 2>/dev/null || true
docker cp "$SRC" "$MA_ID:$DST_DIR/" || die "docker cp failed (is the container running?)"
log "Provider files copied OK"

# --- Restart -----------------------------------------------------------------

if [ "$NO_RESTART" -ne 1 ]; then
    log "Restarting $MA_ID..."
    docker restart "$MA_ID" >/dev/null || die "docker restart failed"
    log "Restarted. MA needs ~10-20s to come back up."
else
    log "Skipping restart (--no-restart). Apply later: docker restart $MA_ID"
fi

cat <<EOF

Install complete.

Next steps:
  1. Open Music Assistant -> Settings -> Providers.
     A Bose SoundTouch speaker on the network is auto-discovered (mDNS); accept
     the suggestion, or click 'Add Provider' -> 'Bose SoundTouch'.
  2. Play any track/radio to your discovered SoundTouch player.

Re-run anytime to upgrade. Override autodetect with:
  sh scripts/install_provider.sh --force --ma-id <ID> --python-version <pythonX.Y>
EOF
