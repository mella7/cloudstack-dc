# Running it against a real cluster

Everything in CI runs without CloudStack. This checklist is the part that
proves the portal works on one. Run it in order with `DRY_RUN=false`. Most
of these fail quietly, so each step lists what a failure looks like.

## Setup

```bash
cp .env.example .env
# DRY_RUN=false, SEED_DEMO_USERS=false
# SECRET_KEY=<48 random characters>
# CLOUDSTACK_API_URL, CLOUDSTACK_API_KEY, CLOUDSTACK_SECRET_KEY (root admin)
# ZONE, TEMPLATE, SERVICE_OFFERING, NETWORK_OFFERING, DISK_OFFERING to match the zone
```

Create two portal users (there is no sign-up screen on purpose):

```bash
cd backend && python - <<'PY'
from app import db
from app.models import User
from app.security import hash_password
db.init_db()
with db.session() as s:
    s.add(User(username="alice", role="member", password_hash=hash_password("change-me-1")))
    s.add(User(username="bob", role="member", password_hash=hash_password("change-me-2")))
PY
```

The template needs cloud-init for SSH keys and the first-boot presets to
work. `allowed.service_offerings` in `policies/default.yaml` must list offerings
that exist in the zone.

## Checklist

| # | Do | Passes when | If it fails, it looks like |
|---|---|---|---|
| 1 | Sign in as alice, submit the smallest project: one network, one machine, no ports | The plan appears | 401 in the run log: request signing or the admin key |
| 2 | Check CloudStack for an account `dc-alice` | It exists, with instance, IP and network limits set | Bootstrap error in the log: admin key lacks rights, or wrong `CLOUDSTACK_DOMAIN_ID` |
| 3 | Approve the plan | Project reaches Running, network and machine exist under `dc-alice` | Apply error naming the zone, template or offering |
| 4 | Add an SSH key to the profile, publish port 22 from your own address, plan, approve | `ssh -p <port> <user>@<address>` from the Reach it panel logs in | Key refused: template has no cloud-init. Timeout: see step 6 |
| 5 | From that machine, reach a package mirror | It responds | Hangs: the egress rule did not apply. The machine looks broken rather than firewalled |
| 6 | Deploy the single web server template | The HTTP link in Reach it shows the nginx page | Hangs: check both `cloudstack_firewall` and `cloudstack_port_forward` exist for that address |
| 7 | Deploy the two-tier template | The web machine has two NICs in CloudStack | Second NIC missing: `cloudstack_nic` |
| 8 | Check the db machine's volumes | The data disk is attached, not just created | Disk exists unattached: `DISK_OFFERING` must be a custom-size offering |
| 9 | Deploy the load-balanced template | Repeated requests to the balancer address alternate between the two pages | One page only: member not on the balancer's network |
| 10 | Deploy the static NAT template | The machine answers on its own address, and that address is not the network's source NAT one | "public range is probably exhausted" in the log is the guard working, add addresses |
| 11 | Stop, start and reboot a machine, then open its console | State follows within ten seconds, console opens | Console refused: session login for the `dc-` account |
| 12 | Edit a running project: add a machine | The plan shows one create and no replace for existing machines | Unexpected replace: an attribute is being rendered differently between runs |
| 13 | As bob, try alice's project id in the API | 404. In CloudStack, `dc-bob` owns nothing of alice's | Anything else is a tenancy bug, stop here |
| 14 | Destroy every project, then look in CloudStack | No machines, networks, addresses or volumes left under either account | Orphans: note which resource type, static NAT addresses are the likely one |

Also worth one run each:

- Set a project's `expires_at` in the past in the database and wait a
  minute. It should be destroyed by `system:reaper`.
- Kill the API process during an apply and start it again. The job should
  be marked failed within about 90 seconds, and Retry should plan against
  what was actually created.
- `python scripts/e2e.py --url ... --user alice:... --other bob:... --timeout 1200`
  runs the automated checks against the cluster and destroys what it makes.

## Results

Fill this in after each run, so the README's claim stays honest.

| Date | Portal version | CloudStack version | Cluster | Steps passed | Notes |
|---|---|---|---|---|---|
| | 2.0.0 | | | | |
