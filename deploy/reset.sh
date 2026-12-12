#!/usr/bin/env bash
# Throws away everything visitors created and starts again from the seeded demo
# users. Installed as /usr/local/bin/csdc-reset and run nightly from cron.
set -euo pipefail
cd /opt/cloudstack-dc/deploy
docker compose rm --stop --force api
docker volume rm cloudstack-dc_data
docker compose up -d --wait
