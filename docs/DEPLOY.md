# Running a public demo

The portal can run as a public demo on one small VM. It always runs in dry run,
so visitors get every screen but nothing ever reaches a real cloud. Everything
they create is wiped every night at 03:17.

## How it is put together

```
GitHub Actions                                VM
  ci passes on main                             Caddy  :443  ─┬─ /        built frontend
  deploy.yml builds both images                               └─ /api/*  → API container
    amd64 + arm64, pushed to GHCR               API    :8000   dry run, SQLite in a volume
  ssh deploy@host <sha>  ──────────────────►    csdc-deploy   pulls that tag, restarts
                                                cron 03:17    csdc-reset
```

- **Two images.** `cloudstack-dc-api` is `backend/Dockerfile`.
  `cloudstack-dc-web` is `deploy/web.Dockerfile`: the built frontend inside
  Caddy, which serves it, gets and renews the certificate, and passes `/api/*`
  to the API. One origin means no CORS and one DNS record.
- **Pinned deploys.** Every image is tagged with its commit. The VM records the
  running tag in `deploy/.env`, so a rollback is `csdc-deploy <older sha>`.
- **A deploy key that can only deploy.** The CI key is installed with a forced
  command (`command="/usr/local/bin/csdc-deploy",restrict`). It cannot open a
  shell or forward ports, and `csdc-deploy` refuses any commit that is not on
  main. GitHub checks the VM's host key against a pinned `known_hosts` entry.
- **Kept off the internet.** `/api/metrics` returns 404 at Caddy.

## Setting it up on Oracle Cloud Always Free

Any Ubuntu 22.04 or 24.04 VM works. These steps use Oracle's free tier because
it does not sleep.

1. **Create the VM.** In the Oracle console, create a compute instance with
   Ubuntu and the `VM.Standard.A1.Flex` shape (ARM, 1 OCPU and 6 GB is plenty).
   If no ARM capacity is free in your region, `VM.Standard.E2.1.Micro` (AMD,
   1 GB) works too: the images are built for both, and setup adds swap. Add
   your SSH public key and assign a public IPv4 address.
2. **Open 80 and 443 in the VCN.** In the instance's subnet, open the default
   security list and add two ingress rules from `0.0.0.0/0`: TCP 80 and TCP
   443. Setup opens the same ports in the VM's own iptables.
3. **Point DNS at it.** Add an `A` record for the demo hostname (for example
   `demo.example.com`) with the VM's public IP. Wait until
   `dig +short demo.example.com` returns it, so Caddy can get a certificate.
4. **Make the images public, once.** After the first `deploy` run on main, open
   both packages under the GitHub profile's Packages tab, then Package
   settings, then Change visibility to Public. The VM pulls without logging in.
5. **Run setup on the VM.**
   ```bash
   ssh ubuntu@VM_IP
   curl -fsSL https://raw.githubusercontent.com/mella7/cloudstack-dc/main/deploy/setup.sh \
     | sudo DOMAIN=demo.example.com bash
   ```
   It installs Docker, adds swap, opens the firewall, creates a `deploy` user,
   writes `deploy/.env` with fresh secrets, installs the nightly reset and
   starts the demo. At the end it prints three commands.
6. **Connect GitHub Actions.** Run the three printed commands on your own
   machine, where `gh` is logged in. They store the deploy key and the pinned
   host key as secrets and set `DEMO_HOST`. Then delete the key on the VM with
   `sudo rm /root/csdc-ci-key`.

From then on, every push to main that passes ci is deployed, and the `demo`
environment on GitHub links to it. To deploy by hand, run the `deploy` workflow
from the Actions tab.

## Day to day

```bash
ssh ubuntu@VM_IP
cd /opt/cloudstack-dc/deploy
sudo -u deploy docker compose ps            # what is running
sudo -u deploy docker compose logs -f api   # API log
sudo -u deploy csdc-reset                   # wipe visitor data now
sudo -u deploy csdc-deploy <full sha>       # roll back or forward by hand
```
