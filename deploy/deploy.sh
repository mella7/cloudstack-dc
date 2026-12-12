#!/usr/bin/env bash
# Rolls the demo to one commit of main. Installed as /usr/local/bin/csdc-deploy
# and set as the forced command of the CI deploy key, so that key can run this
# and nothing else. The commit comes in as the SSH command:
#   ssh deploy@host <40-char sha>
set -euo pipefail

sha="${SSH_ORIGINAL_COMMAND:-${1:-}}"
if [[ ! "$sha" =~ ^[0-9a-f]{40}$ ]]; then
  echo "usage: csdc-deploy <full commit sha>" >&2
  exit 2
fi

cd /opt/cloudstack-dc
git fetch --quiet origin main
if ! git merge-base --is-ancestor "$sha" origin/main; then
  echo "$sha is not on main, refusing to deploy it" >&2
  exit 1
fi
git checkout --quiet --detach "$sha"

cd deploy
sed -i "s/^TAG=.*/TAG=$sha/" .env
docker compose pull --quiet
docker compose up -d --remove-orphans --wait
docker image prune -af --filter "until=168h" > /dev/null
echo "deployed $sha"
