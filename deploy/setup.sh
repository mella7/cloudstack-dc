#!/usr/bin/env bash
# One-time setup of the public demo on a fresh Ubuntu VM (22.04 or 24.04).
# Written for Oracle Cloud's Always Free shapes, ARM or AMD, and fine elsewhere.
#
#   curl -fsSL https://raw.githubusercontent.com/mella7/cloudstack-dc/main/deploy/setup.sh \
#     | sudo DOMAIN=demo.example.com bash
#
# Point DOMAIN's DNS at the VM first, so Caddy can get the certificate.
# Safe to run again: every step checks before it changes anything.
set -euo pipefail

: "${DOMAIN:?set DOMAIN, for example DOMAIN=demo.example.com}"
REPO="${REPO:-https://github.com/mella7/cloudstack-dc.git}"
DIR=/opt/cloudstack-dc
KEY=/root/csdc-ci-key

if [[ $EUID -ne 0 ]]; then
  echo "run as root (sudo)" >&2
  exit 1
fi

echo "== packages"
apt-get update -q
DEBIAN_FRONTEND=noninteractive apt-get install -yq docker.io docker-compose-v2 git openssl
systemctl enable --now docker

echo "== swap"
# The 1 GB AMD shape needs it; on the ARM shape it costs nothing.
if ! swapon --show | grep -q /swapfile; then
  fallocate -l 2G /swapfile
  chmod 600 /swapfile
  mkswap /swapfile > /dev/null
  swapon /swapfile
  grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

echo "== firewall"
# Oracle's Ubuntu images reject everything but SSH in iptables, on top of the
# VCN security list. Open 80 and 443 just above that REJECT rule.
reject=$(iptables -L INPUT --line-numbers -n | awk '$2 == "REJECT" { print $1; exit }')
if [[ -n "$reject" ]]; then
  for rule in "-p tcp --dport 80" "-p tcp --dport 443" "-p udp --dport 443"; do
    # shellcheck disable=SC2086
    iptables -C INPUT $rule -j ACCEPT 2> /dev/null || iptables -I INPUT "$reject" $rule -j ACCEPT
  done
  command -v netfilter-persistent > /dev/null && netfilter-persistent save > /dev/null
fi

echo "== deploy user and checkout"
id deploy > /dev/null 2>&1 || useradd --create-home --shell /bin/bash deploy
usermod -aG docker deploy
[[ -d $DIR/.git ]] || git clone -q "$REPO" "$DIR"
chown -R deploy:deploy "$DIR"
install -m 755 "$DIR/deploy/deploy.sh" /usr/local/bin/csdc-deploy
install -m 755 "$DIR/deploy/reset.sh" /usr/local/bin/csdc-reset

if [[ ! -f $DIR/deploy/.env ]]; then
  (
    umask 077
    cat > "$DIR/deploy/.env" << EOF
DOMAIN=$DOMAIN
TAG=latest
SECRET_KEY=$(openssl rand -hex 32)
METRICS_TOKEN=$(openssl rand -hex 32)
EOF
  )
  chown deploy:deploy "$DIR/deploy/.env"
fi

echo "== CI deploy key"
# The key can run csdc-deploy and nothing else: no shell, no forwarding.
# Made once; a rerun keeps the key that GitHub already has.
if [[ ! -s /home/deploy/.ssh/authorized_keys ]]; then
  ssh-keygen -q -t ed25519 -N '' -C 'github-actions deploy' -f "$KEY" <<< y > /dev/null
  install -d -m 700 -o deploy -g deploy /home/deploy/.ssh
  echo "command=\"/usr/local/bin/csdc-deploy\",restrict $(cat "$KEY.pub")" > /home/deploy/.ssh/authorized_keys
  chown deploy:deploy /home/deploy/.ssh/authorized_keys
  chmod 600 /home/deploy/.ssh/authorized_keys
fi

echo "== nightly reset"
echo "17 3 * * * deploy /usr/local/bin/csdc-reset > /dev/null 2>&1" > /etc/cron.d/csdc-reset

echo "== start"
sudo -u deploy bash -c "cd $DIR/deploy && docker compose pull --quiet && docker compose up -d --wait"

echo
echo "The demo is starting at https://$DOMAIN (the certificate can take a minute)."
[[ -f $KEY ]] || exit 0

cat << EOF

To deploy every push to main from GitHub Actions, run these on your own
machine, where gh is logged in (VM_IP is this VM's public address):

  ssh ubuntu@VM_IP sudo cat $KEY | gh secret set DEMO_SSH_KEY -R mella7/cloudstack-dc
  ssh ubuntu@VM_IP cat /etc/ssh/ssh_host_ed25519_key.pub | awk '{print "$DOMAIN", \$1, \$2}' | gh secret set DEMO_KNOWN_HOSTS -R mella7/cloudstack-dc
  gh variable set DEMO_HOST -b $DOMAIN -R mella7/cloudstack-dc

Then delete the private key here: sudo rm $KEY
EOF
