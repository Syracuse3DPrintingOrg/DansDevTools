#!/usr/bin/env bash
# Deploy a version of DDT to a Docker host.
#
#   deploy/deploy.sh v0.1.0      a tag
#   deploy/deploy.sh HEAD        the current commit (for trying out)
#
# Builds from a clean export of the ref (never the working tree), streams the
# image over SSH, checks its layers arrived intact, snapshots the database,
# restarts and waits for /ddt/healthz to report the commit. The host and
# folder come from deploy/target.local.env. Secrets are not touched: put the
# files the console reads in <DDT_DIR>/secrets yourself (see README).
set -euo pipefail

REF="${1:?usage: deploy/deploy.sh <tag or HEAD>}"
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
# shellcheck source=/dev/null
source "$HERE/target.local.env"
SSH=(ssh -o BatchMode=yes "$DDT_HOST")

SHA="$(git -C "$ROOT" rev-parse --short "$REF^{commit}")"
VERSION="${REF#v}"
[ "$REF" = HEAD ] && VERSION="dev-$SHA"
BUILD="$(mktemp -d)"
trap 'rm -rf "$BUILD"' EXIT
git -C "$ROOT" archive "$REF" | tar -x -C "$BUILD"

# Without DDT_AUTH the console asks for a password. One that sits behind a sign-in proxy has to say so first.
"${SSH[@]}" "grep -qE '^DDT_AUTH=(password|proxy)' '$DDT_DIR/ddt.env'" || {
  echo "$DDT_DIR/ddt.env on the host does not say how people sign in. Add DDT_AUTH=proxy if a sign-in proxy is in front of the console, else DDT_AUTH=password (see ddt.env.example). Nothing was deployed." >&2
  exit 1; }

echo "Building ddt:$VERSION from $REF ($SHA)"
docker build -q -f "$BUILD/deploy/Dockerfile" --build-arg GIT_SHA="$SHA" -t "ddt:$VERSION" "$BUILD" >/dev/null

echo "Sending the image"
docker save "ddt:$VERSION" | gzip -1 | "${SSH[@]}" 'gunzip | docker load -q' >/dev/null
here_layers="$(docker image inspect -f '{{json .RootFS.Layers}}' "ddt:$VERSION")"
there_layers="$("${SSH[@]}" docker image inspect -f "'{{json .RootFS.Layers}}'" "ddt:$VERSION")"
[ "$here_layers" = "$there_layers" ] || { echo "image layers differ after transfer; not deploying" >&2; exit 1; }

echo "Updating $DDT_DIR"
"${SSH[@]}" "umask 022; mkdir -p '$DDT_DIR/data' '$DDT_DIR/secrets' '$DDT_DIR/backups' && \
  chown 99:100 '$DDT_DIR/data' '$DDT_DIR/backups' && chmod 750 '$DDT_DIR/secrets'"
scp -q -o BatchMode=yes "$HERE/compose.yaml" "$DDT_HOST:$DDT_DIR/compose.yaml"
"${SSH[@]}" "cd '$DDT_DIR' && umask 077 && touch .env ddt.env && \
  { grep -v '^TAG=' .env || true; } > .env.new && echo 'TAG=$VERSION' >> .env.new && mv -f .env.new .env"

echo "Snapshotting the database"
"${SSH[@]}" "cd '$DDT_DIR' && docker run --rm --user 99:100 -v '$DDT_DIR/data:/data' -v '$DDT_DIR/backups:/backups' \
    --entrypoint python 'ddt:$VERSION' -c \
    \"import os,sqlite3,time; p='/data/console.db'; os.path.exists(p) and sqlite3.connect(p).backup(sqlite3.connect('/backups/pre-deploy-'+time.strftime('%Y%m%d-%H%M%S')+'.db'))\" </dev/null && \
  ls -1t backups/pre-deploy-*.db 2>/dev/null | tail -n +6 | xargs -r rm -f"

echo "Starting"
"${SSH[@]}" "cd '$DDT_DIR' && docker compose up -d --remove-orphans </dev/null 2>&1 | tail -2"
for _ in $(seq 1 40); do
  if out="$("${SSH[@]}" "cd '$DDT_DIR' && bind=\$(grep -oE '^DDT_BIND=[0-9.]+' .env | cut -d= -f2); port=\$(grep -oE '^DDT_PORT_HOST=[0-9]+' .env | cut -d= -f2); curl -sf -m 3 -H 'Host: localhost' http://\${bind:-127.0.0.1}:\${port:-8795}/ddt/healthz" 2>/dev/null)"; then
    echo "Healthy: $out"
    [[ "$out" == *"\"commit\":\"$SHA\""* ]] || { echo "health answers, but not with commit $SHA" >&2; exit 1; }
    exit 0
  fi
  sleep 2
done
echo "No healthy answer; last log lines:" >&2
"${SSH[@]}" "docker logs --tail 40 ddt 2>&1" >&2
exit 1
