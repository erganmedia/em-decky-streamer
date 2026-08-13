#!/usr/bin/env bash
# EM Decky Streamer — on-device pull updater for the Steam Deck.
#
# Checks the published version manifest, and if the commit differs from what's
# installed, downloads the zip, installs it into the Decky plugins directory,
# and restarts Decky. Safe to run repeatedly (a no-op when already current).
#
# Configuration is read from (later wins):
#   1. this script's defaults
#   2. ~/.config/em-decky-streamer-updater.conf   (KEY=VALUE, written by the installer)
#   3. the environment
#
# Keys:
#   EMDS_BASE_URL   base URL serving em-decky-streamer.zip + version.json
#                   (e.g. https://em-decky-streamer.storage.example.com)
#   EMDS_PLUGINS    Decky plugins directory (default: $HOME/homebrew/plugins)
set -euo pipefail

CONF="${XDG_CONFIG_HOME:-$HOME/.config}/em-decky-streamer-updater.conf"
# shellcheck disable=SC1090
[ -f "$CONF" ] && . "$CONF"

BASE_URL="${EMDS_BASE_URL:-}"
PLUGIN="em-decky-streamer"
PLUGINS_DIR="${EMDS_PLUGINS:-$HOME/homebrew/plugins}"
STATE_DIR="${XDG_STATE_HOME:-$HOME/.local/state}/em-decky-streamer-updater"
STATE_FILE="$STATE_DIR/commit"

log() { printf '[em-decky-streamer-update] %s\n' "$*"; }

if [ -z "$BASE_URL" ]; then
  log "no EMDS_BASE_URL configured (see $CONF); nothing to do"
  exit 0
fi
BASE_URL="${BASE_URL%/}"

mkdir -p "$STATE_DIR"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

log "checking ${BASE_URL}/version.json"
if ! curl -fsSL "${BASE_URL}/version.json" -o "$tmp/version.json"; then
  log "could not fetch version manifest (offline?), skipping"
  exit 0
fi

read_commit() {
  if command -v python3 >/dev/null 2>&1; then
    python3 -c "import json;print(json.load(open('$1')).get('commit',''))"
  else
    sed -n 's/.*"commit"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$1" | head -n1
  fi
}

remote_commit="$(read_commit "$tmp/version.json")"
local_commit="$(cat "$STATE_FILE" 2>/dev/null || echo "")"

if [ -z "$remote_commit" ]; then
  log "manifest missing commit field, skipping"
  exit 0
fi

if [ "$remote_commit" = "$local_commit" ] && [ -d "$PLUGINS_DIR/$PLUGIN" ]; then
  log "already up to date (${remote_commit:0:7})"
  exit 0
fi

log "updating to ${remote_commit:0:7}"
curl -fsSL "${BASE_URL}/${PLUGIN}.zip" -o "$tmp/${PLUGIN}.zip"
mkdir -p "$tmp/extract"
unzip -q -o "$tmp/${PLUGIN}.zip" -d "$tmp/extract"

if [ ! -d "$tmp/extract/$PLUGIN" ]; then
  log "error: zip did not contain a '$PLUGIN/' folder"
  exit 1
fi

# Install as the current user (Decky's plugins dir is user-writable). Swap in
# atomically: stage alongside, then replace.
mkdir -p "$PLUGINS_DIR"
rm -rf "$PLUGINS_DIR/$PLUGIN.new" "$PLUGINS_DIR/$PLUGIN.old"
cp -r "$tmp/extract/$PLUGIN" "$PLUGINS_DIR/$PLUGIN.new"
[ -d "$PLUGINS_DIR/$PLUGIN" ] && mv "$PLUGINS_DIR/$PLUGIN" "$PLUGINS_DIR/$PLUGIN.old"
mv "$PLUGINS_DIR/$PLUGIN.new" "$PLUGINS_DIR/$PLUGIN"
rm -rf "$PLUGINS_DIR/$PLUGIN.old"
chmod -R u=rwX,go=rX "$PLUGINS_DIR/$PLUGIN"

echo "$remote_commit" > "$STATE_FILE"

# Restarting Decky needs root. For unattended (timer) runs, allow this one
# command without a password via a sudoers drop-in (see README).
log "restarting Decky (plugin_loader.service)"
if ! sudo -n systemctl restart plugin_loader.service 2>/dev/null; then
  sudo systemctl restart plugin_loader.service
fi

log "installed ${remote_commit:0:7}"
