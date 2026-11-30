#!/usr/bin/env bash
# Build an arm64 Lambda image and push it to ECR with an immutable tag (git short SHA + content hash).
# Usage: scripts/push_image.sh <service dir under services/ai> <ecr repo name>
#   e.g. scripts/push_image.sh stt formcoach-stt
# Prints the pushed tag on the last line (feed it to terraform as -var stt_image_tag=...).
set -euo pipefail

SERVICE="$1"
REPO="$2"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CTX="$ROOT/services/ai/$SERVICE"
REGION="${AWS_REGION:-us-east-1}"
ACCOUNT_ID="$(aws sts get-caller-identity --query Account --output text)"
REGISTRY="${ACCOUNT_ID}.dkr.ecr.${REGION}.amazonaws.com"

# Tag = content hash of the build context, so identical code never re-pushes.
HASH="$(cd "$CTX" && find . -type f ! -name '.DS_Store' -print0 | sort -z | xargs -0 shasum | shasum | cut -c1-12)"
TAG="${HASH}"

aws ecr get-login-password --region "$REGION" | docker login --username AWS --password-stdin "$REGISTRY" >/dev/null

if aws ecr describe-images --repository-name "$REPO" --image-ids imageTag="$TAG" >/dev/null 2>&1; then
  echo "Image $REPO:$TAG already in ECR" >&2
else
  # Lambda needs a single-arch image manifest (no OCI index / attestations).
  docker buildx build --platform linux/arm64 --provenance=false --sbom=false \
    -t "$REGISTRY/$REPO:$TAG" --push "$CTX" >&2
fi
echo "$TAG"
