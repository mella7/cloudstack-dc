# cloudstack-dc

[![ci](https://github.com/mella7/cloudstack-dc/actions/workflows/ci.yml/badge.svg)](https://github.com/mella7/cloudstack-dc/actions/workflows/ci.yml)

Self-service infrastructure on your own cloud. You draw networks and
machines on a canvas, the portal writes the Terraform, shows you the plan,
and applies it only after you approve it.

![Drawing a topology, hitting a guardrail, reviewing the plan and watching it apply](docs/img/demo.gif)

It exists because cloud consoles are built for operators. A developer who
needs two machines and an open port should not have to know that a new
isolated network blocks all outbound traffic, or that a port forward does
nothing without a matching firewall rule. The canvas makes those things
visible, the generator gets them right every time, and the platform team
keeps control through policy, quotas, lifetimes and plan review.

It fits any team that hands out infrastructure from a cloud it runs itself:
development and test environments, sandboxes for a new service, training
and workshops, or an internal developer platform.

## Try it in two minutes

No cluster needed. In dry run, Terraform and the CloudStack API are replaced
by simulators behind the same interfaces, so every screen behaves normally.

```bash
make install
make dev-api        # http://localhost:8000, API docs at /docs
make dev-web        # http://localhost:5173, sign in as alice / alice (carol / carol is an admin)
```

or `docker compose up` for the API, the UI and Prometheus together. To host
a public demo on a small VM, with deploys from CI and a nightly reset, see
[docs/DEPLOY.md](docs/DEPLOY.md).

Pick the "Two-tier application" template, press **Plan changes**, read the
plan, approve it, and watch it apply. Then open port 3389 on a machine and
see what the policy says about it.

## What is in here

| | |
|---|---|
| **Canvas** | React Flow editor. Cables that make no sense cannot be connected. Schema and policy problems appear on the node while you draw. |
| **Plan, approve, apply** | Nothing is created until a person approves a plan, and the plan is drawn onto the canvas while it waits, so each part says whether it will be created, changed or destroyed. The apply step runs that exact plan file, checked by SHA-256. |
| **Guardrails as data** | Quotas, lifetimes, allowed sizes and exposure rules live in [`policies/default.yaml`](backend/policies/default.yaml), not in code. |
| **Per-user cloud identity** | Each portal user gets their own account and API key on each cloud. Deploys run as that user, so the cloud enforces tenancy too. |
| **More than one cloud** | Admins connect clouds from the UI, each connection is checked with a real API call, and every project runs on the cloud it was created on. |
| **Durable job queue** | Jobs live in the database. A restart loses nothing, and one project can never have two runs at once. |
| **Live topology** | After apply, the same canvas shows machine state, addresses and how to reach each published port. |
| **Day two** | Start, stop, reboot, console, edit and re-plan, extend lifetime, destroy. Projects expire and clean themselves up. |
| **Operations** | Audit trail, Prometheus metrics, resumable log streaming, failure injection for testing the unhappy path. |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/running.png">
  <img alt="A running project: live machine state on the canvas, the applied plan and connection details" src="docs/img/running-light.png">
</picture>

### Clouds

![The Clouds page: the primary cloud, a second CloudStack cloud and an OpenStack connection, each with its status](docs/img/clouds.png)

The primary cloud comes from the server's environment. More can be added on
the Clouds page: pick a provider, fill in its form, test the connection,
save. Members then choose a cloud when they create a project.

| Provider | Status |
|---|---|
| Apache CloudStack | Supported end to end: plan, apply, live state, machine actions, per-user accounts |
| OpenStack | Connections can be saved today; the deploy adapter ships in the next release |
| Proxmox VE | Connections can be saved today; the deploy adapter ships in the next release |
| Amazon Web Services | Connections can be saved today; the deploy adapter ships in the next release |

### The interface

The portal is drawn like a wiring sheet. Parts are symbols with a name, cables
are coloured by what they connect, and a title block under each drawing says
which project it is, who owns it, where it runs, when it expires and which plan
it is waiting on. Colour is only used where it means something: cables, status
lamps and the revision marks a plan puts on each part. Blue always means
selected.

It comes in a light and a dark theme. It follows the system setting until you
pick one with the switch in the top bar, and that choice is remembered in the
browser.

## The parts worth reading

**The plan you approve is the plan that runs.**
[`terraform.py`](backend/app/terraform.py) writes the plan to disk and
records its SHA-256. [`pipeline.py`](backend/app/pipeline.py) refuses to
apply if the file no longer matches. The job also carries a snapshot of the
topology, so an edit made while a plan is waiting cannot change what gets
applied.

**One active run per project is a database constraint, not an `if`.**
A partial unique index on the jobs table ([`models.py`](backend/app/models.py))
makes a second concurrent run impossible, even from two browser tabs racing
each other. State transitions are compare-and-set in SQL
([`jobs.py`](backend/app/jobs.py)), so two workers cannot claim the same job.
Jobs orphaned by a crashed worker are found by a stale heartbeat and failed
with their Terraform state intact.

**The portal does not hold one all-powerful key for everyone.**
The admin key is used for one thing: creating a CloudStack account the first
time a user deploys ([`identity.py`](backend/app/identity.py)). From then on
Terraform runs with that user's own key, and the same quota is set on the
CloudStack account. If the portal's ownership check ever had a bug, CloudStack
would still say no.

**Generated HCL is checked against the real provider.**
CI renders every starter template and runs `terraform validate` against the
CloudStack provider, then drives the plan path through a real binary. This
is not decoration: the first version of the generator emitted
`disk_offering_id` and `zone_id` on `cloudstack_disk`, which the provider
does not accept, and unit tests that only looked at strings passed anyway.

**User input cannot break out of the generated Terraform.**
Names are validated, and every string goes through one escaper
([`generator.py`](backend/app/generator.py)). A test feeds quotes,
interpolations and newlines through a real HCL parser and checks they come
back as data.

**Secrets do not reach disk or logs.**
The provider block is empty and credentials are passed through the process
environment. Every log line is masked before it is stored, so the stream and
the database never contain a key even if the provider echoes a request back.

## How it fits together

```mermaid
flowchart LR
    subgraph Browser
      C[Canvas] --> V[Live checks]
      R[Plan review]
    end
    subgraph API[FastAPI]
      S[Schema + policy]
      Q[(Jobs, logs, audit)]
    end
    subgraph Worker
      P[Plan stage] --> A[Apply stage] --> X[Reconcile]
    end
    C -- topology JSON --> S --> Q
    Q -- claim --> P
    P -- plan + hash --> Q
    R -- approve --> Q
    Q -- claim --> A
    P & A --> TF[Terraform, as the user]
    X --> CS[CloudStack API, as the user]
    TF --> CL[(CloudStack)]
    CS --> CL
    Q -- SSE, resumable --> R
```

Topology JSON is the source of truth. Terraform is rendered from it on every
run and never read back. More in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
and the reasoning behind each choice in [docs/DECISIONS.md](docs/DECISIONS.md).

## How it is verified

| What | How | Runs in CI |
|---|---|---|
| Topology rules, policy, job queue, API, ownership, clouds, failure paths | 143 backend tests | yes |
| Generated HCL matches the provider schema | `terraform validate` on every template, provider 0.6.0 | yes |
| Plan, hash and escaping against a real binary | 9 more tests that plan every template offline | yes |
| Whole flow over real HTTP with two users | [`scripts/e2e.py`](scripts/e2e.py), 30 checks | yes |
| Canvas logic, plan overlay, theme, connect form and components | 40 frontend tests | yes |
| Frontend and backend agree on which links are legal | a test that reads the Python table from TypeScript | yes |
| Against a physical cluster | [docs/HARDWARE.md](docs/HARDWARE.md), a 14-step checklist | manual |

Everything above the last row runs without CloudStack, which means it proves
nothing about CloudStack. The hardware checklist is the part that does, and
its results table records what has been run on which cluster and when.

## What a real cluster taught this project

These came from running against CloudStack, not from reading about it. Each
one is now encoded in the generator or the API client, and most are pinned by a
test.

- A new isolated network denies all egress. Machines boot fine and cannot
  reach a package mirror, which looks like a broken image.
- A port forward without a matching ingress firewall rule is accepted and
  then silently drops traffic.
- Ingress firewall rules take tcp, udp or icmp. There is no "all".
- When the public range runs out, asking for a new address can return the
  network's own source NAT address. Static NAT on that one takes the whole
  network's outbound path down, so the client checks and backs out.
- The console endpoint does not accept a signed API request. It needs a
  login session.

## Layout

```
backend/app/
  schema.py       what a topology is, and every graph rule
  policy.py       what this portal allows, read from policies/default.yaml
  clouds.py       providers, cloud connections and connection checks
  generator.py    topology to HCL
  terraform.py    Terraform interface: real subprocess and simulator
  cloudstack.py   CloudStack API interface: real client and simulator
  identity.py     which credentials a job runs with
  jobs.py         queue and state machine
  pipeline.py     plan stage, apply stage, reconcile
  worker.py       job loop and lifetime reaper
  routes/         HTTP API
frontend/src/
  canvas/         React Flow parts, palette, inspector
  components/     title block, thumbnails, plan review, run log
  pages/          sign in, projects, designer, project detail, activity, clouds
  lib/            API client, canvas-to-topology conversion, plan overlay,
                  readable audit events, icons, theme
  styles.css      both themes, from one set of colour roles
scripts/e2e.py    end-to-end check over HTTP
deploy/           public demo: compose file, Caddy, VM setup, deploy and reset
docs/             architecture, decisions, security, testing, hardware, deploy
```

## Limits

- Accounts are local. `current_user` in [`deps.py`](backend/app/deps.py) is
  the single place to swap in your OIDC provider.
- Terraform state is a file per project on the worker's disk. Running
  workers on several hosts needs a remote backend.
- SQLite by default. The SQL is portable and `DATABASE_URL` accepts
  PostgreSQL, but that path has no CI job yet.
- The primary cloud is set in the environment, so changing it needs a
  restart. Clouds connected in the UI can be removed and re-added, not
  edited in place.
- No snapshots, no per-project cost view, no shared projects.

Security model and its gaps: [docs/SECURITY.md](docs/SECURITY.md).

## License

MIT, see [LICENSE](LICENSE).
