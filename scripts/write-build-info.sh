#!/usr/bin/env bash
# Write build_info.json into a plugin folder so the installed plugin knows its
# own version/commit and where to pull updates from.
#   $1 = destination plugin dir
#   EMDS_UPDATE_BASE_URL (optional) = public bucket base URL to bake in
set -euo pipefail
dest="${1:?destination dir required}"
version="$(node -p "require('./package.json').version" 2>/dev/null || echo "0.0.0")"
commit="$(git rev-parse HEAD 2>/dev/null || echo "unknown")"
built_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
cat > "$dest/build_info.json" <<EOF
{
  "version": "$version",
  "commit": "$commit",
  "built_at": "$built_at",
  "update_base_url": "${EMDS_UPDATE_BASE_URL:-}"
}
EOF
