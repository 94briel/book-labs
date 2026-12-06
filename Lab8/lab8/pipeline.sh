#!/bin/sh
set -eu
version=$1
notes=$2
docker build --progress=plain --target release -t "order-fleet:$version" \
  --label "org.opencontainers.image.version=$version" \
  --label "org.opencontainers.image.created=$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
  --label "org.opencontainers.image.description=$notes" \
  store
echo "[pipeline] order-fleet:$version released: $notes"
