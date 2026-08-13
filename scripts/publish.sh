#!/usr/bin/env bash
# Build the plugin locally and upload it to a public Yolla bucket.
# The on-device updater then pulls the new zip from the bucket's public URL.
#
# Requires (from ./.env or the environment):
#   YOLLA_API        daemon/dashboard base, e.g. https://yolla.example.com
#   YOLLA_BUCKET     public bucket slug, e.g. em-decky-streamer
#   YOLLA_KEY        bucket key id (write scope)
#   YOLLA_SECRET     bucket key secret
#   YOLLA_PUBLIC_URL optional, the public read base (e.g.
#                    https://em-decky-streamer.storage.example.com) — printed
#                    and used to configure the on-device updater.
set -euo pipefail
cd "$(dirname "$0")/.."
if [ -f .env ]; then set -a; . ./.env; set +a; fi

: "${YOLLA_API:?set YOLLA_API in .env (e.g. https://yolla.example.com)}"
: "${YOLLA_BUCKET:?set YOLLA_BUCKET in .env (public bucket slug)}"
: "${YOLLA_KEY:?set YOLLA_KEY in .env (bucket key id, write scope)}"
: "${YOLLA_SECRET:?set YOLLA_SECRET in .env (bucket key secret)}"

ZIP="tmp/em-decky-streamer.zip"
MANIFEST="tmp/version.json"

echo "+ building plugin (make zip-full)"
# Bake the public bucket URL into the build so the installed plugin self-updates.
EMDS_UPDATE_BASE_URL="${YOLLA_PUBLIC_URL:-}" make zip-full >/dev/null

VERSION="$(node -p "require('./package.json').version" 2>/dev/null || echo "0.0.0")"
COMMIT="$(git rev-parse HEAD 2>/dev/null || echo unknown)"
BUILT_AT="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
cat > "$MANIFEST" <<EOF
{
  "name": "EM Decky Streamer",
  "version": "$VERSION",
  "commit": "$COMMIT",
  "built_at": "$BUILT_AT",
  "asset": "em-decky-streamer.zip"
}
EOF

api="${YOLLA_API%/}/api/buckets/${YOLLA_BUCKET}/objects"
put() { # <file> <object-name> <content-type>
  echo "+ uploading $2"
  curl -fsS \
    -H "x-yolla-key: ${YOLLA_KEY}" \
    -H "x-yolla-secret: ${YOLLA_SECRET}" \
    -H "content-type: $3" \
    --upload-file "$1" \
    "${api}/$2" >/dev/null
}

# Upload the zip first, then the manifest — so a reader that just saw a new
# version.json is guaranteed the matching zip is already in place.
put "$ZIP" "em-decky-streamer.zip" "application/zip"
put "$MANIFEST" "version.json" "application/json"

pub="${YOLLA_PUBLIC_URL:-https://${YOLLA_BUCKET}.storage.<your-domain>}"
pub="${pub%/}"
echo
echo "+ published ${VERSION} (${COMMIT:0:7})"
echo "  zip:      ${pub}/em-decky-streamer.zip"
echo "  manifest: ${pub}/version.json"
