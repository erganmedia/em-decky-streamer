#!/usr/bin/env bash
# Install the on-device auto-updater onto the Steam Deck over SSH.
# Reads DECK_* connection settings and YOLLA_PUBLIC_URL from ./.env.
set -euo pipefail
cd "$(dirname "$0")/.."

if [ -f .env ]; then set -a; . ./.env; set +a; fi
: "${DECK_USER:?set DECK_USER in .env}"
: "${DECK_HOST:?set DECK_HOST in .env}"
DECK_PORT="${DECK_PORT:-22}"
DECK_KEY="${DECK_KEY:-$HOME/.ssh/id_rsa}"

# Where the Deck pulls updates from. Prefer the Yolla public bucket URL.
BASE_URL="${EMDS_BASE_URL:-${YOLLA_PUBLIC_URL:-}}"
if [ -z "$BASE_URL" ]; then
  echo "error: set YOLLA_PUBLIC_URL (or EMDS_BASE_URL) in .env — the public bucket base URL" >&2
  echo "       e.g. https://em-decky-streamer.storage.example.com" >&2
  exit 1
fi
BASE_URL="${BASE_URL%/}"

TARGET="$DECK_USER@$DECK_HOST"
SSH=(ssh -p "$DECK_PORT" -i "$DECK_KEY" "$TARGET")
SCP=(scp -P "$DECK_PORT" -i "$DECK_KEY")

echo "+ installing updater on $TARGET (source: $BASE_URL)"
"${SSH[@]}" 'mkdir -p ~/.local/bin ~/.config/systemd/user ~/.config'
"${SCP[@]}" scripts/deck-update.sh "$TARGET:.local/bin/em-decky-streamer-update.sh"
"${SSH[@]}" 'chmod +x ~/.local/bin/em-decky-streamer-update.sh'
"${SCP[@]}" scripts/systemd/em-decky-streamer-update.service \
            scripts/systemd/em-decky-streamer-update.timer \
            "$TARGET:.config/systemd/user/"

# Write the updater config (the pull source).
"${SSH[@]}" "printf 'EMDS_BASE_URL=%s\n' '$BASE_URL' > ~/.config/em-decky-streamer-updater.conf"

"${SSH[@]}" 'systemctl --user daemon-reload \
  && systemctl --user enable --now em-decky-streamer-update.timer \
  && systemctl --user list-timers em-decky-streamer-update.timer --no-pager || true'

cat <<EOF

+ Auto-updater installed. It checks ~2 min after boot, then every 30 min.
  Source: $BASE_URL
  Run one now:   ssh -p $DECK_PORT $TARGET '~/.local/bin/em-decky-streamer-update.sh'

  For unattended restarts (so the timer can restart Decky without a prompt),
  add this passwordless sudo rule on the Deck:

    echo '$DECK_USER ALL=(root) NOPASSWD: /usr/bin/systemctl restart plugin_loader.service' \\
      | sudo tee /etc/sudoers.d/em-decky-streamer-update

  Optional (run updates even when no session is active):
    sudo loginctl enable-linger $DECK_USER
EOF
