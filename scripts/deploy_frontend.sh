#!/usr/bin/env bash
# Build the SPA and publish it to the S3 website bucket behind Cloudflare.
#   - hashed assets (/assets/*) → cached for a year, immutable
#   - index.html (+ other root files) → no-cache, so a deploy is visible immediately
#   - files no longer in the build are deleted (bucket versioning keeps them for rollback)
# Optional: CLOUDFLARE_API_TOKEN + CLOUDFLARE_ZONE_ID set → purge Cloudflare's cache too.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BUCKET="${BUCKET:-app.tlecuyer.codes}"

cd "$ROOT/frontend"
pnpm install --frozen-lockfile >/dev/null
pnpm build

aws s3 sync dist/assets "s3://$BUCKET/assets" --delete --only-show-errors \
  --cache-control "public, max-age=31536000, immutable"
# MediaPipe runtime (~15 MB wasm): not content-hashed, but versioned with the npm package → 1 day.
aws s3 sync dist/mediapipe "s3://$BUCKET/mediapipe" --delete --only-show-errors \
  --cache-control "public, max-age=86400"
aws s3 sync dist "s3://$BUCKET" --delete --only-show-errors --exclude "assets/*" --exclude "mediapipe/*" \
  --cache-control "no-cache"

if [[ -n "${CLOUDFLARE_API_TOKEN:-}" && -n "${CLOUDFLARE_ZONE_ID:-}" ]]; then
  curl -fsS -X POST "https://api.cloudflare.com/client/v4/zones/$CLOUDFLARE_ZONE_ID/purge_cache" \
    -H "Authorization: Bearer $CLOUDFLARE_API_TOKEN" -H "Content-Type: application/json" \
    --data '{"purge_everything":true}' >/dev/null && echo "Cloudflare cache purged"
fi
echo "Deployed to https://$BUCKET"
