# Decisions

Short records of the choices that shaped the code, including what was
rejected.

## 1. Topology JSON is the source of truth, Terraform is a build artifact

**Chosen:** store the drawing, render HCL from it on every run, never parse
HCL back.

**Instead of:** storing HCL and editing it, or keeping both in sync.

**Because:** the generator can be rewritten without a migration, a broken
workspace is fixed by rendering again, and validation happens on a typed
graph instead of on text.

## 2. Plan and apply are separate steps with a person between them

**Chosen:** `plan -out`, show the summary, apply that file only if its
SHA-256 still matches.

**Instead of:** `apply -auto-approve` straight from the canvas, which is
what the first version did.

**Because:** the portal is for people learning. Seeing "this change replaces
your machine" before it happens is the lesson. The hash closes the gap
between what was reviewed and what runs.

**Cost:** one more click on every deploy. Destroys skip the approval, since
the confirmation dialog already is one.

## 3. Jobs in the database, not in process memory

**Chosen:** a `jobs` table, compare-and-set transitions, a heartbeat, and a
partial unique index for "one unfinished job per project".

**Instead of:** FastAPI `BackgroundTasks`, or a broker such as Redis with
Celery.

**Because:** background tasks die with the process and leave projects stuck
forever. A broker solves that but adds a service to run next to a
four-machine cluster. The database is already there and gives the same guarantees at this
scale.

## 4. Each user gets their own CloudStack account

**Chosen:** the admin key only creates accounts. Terraform and API calls run
with the project owner's key.

**Instead of:** one key that acts for everyone.

**Because:** with a shared key, the portal's own ownership check is the only
thing between two users. With per-user keys CloudStack enforces it as
well, and CloudStack's resource limits become a second copy of the quota.

**Cost:** an account bootstrap step, and encrypted secrets in the database.
`IDENTITY_MODE=shared` keeps the old behaviour for single-tenant setups.

## 5. Policy is a YAML file with fixed rule types

**Chosen:** a small set of built-in checks, parameterised by
`policies/default.yaml`.

**Instead of:** hard-coded limits, or OPA with Rego.

**Because:** a platform admin can change a quota without a deploy, and the same
function runs in the browser path, the submit path and the worker. OPA
would be the right answer with more rule authors and more rule variety. For
a dozen rules it is one more binary and one more language.

## 6. Simulators behind interfaces, not mocks in tests

**Chosen:** `FakeTerraform` and `FakeCloudStack` are shipped code selected by
`DRY_RUN`.

**Instead of:** patching subprocess and HTTP calls in tests.

**Because:** the same switch gives a demo with no cluster, a fast test
suite, a CI end-to-end run and failure injection. The risk is the simulator
drifting from reality, which is why CI also validates the HCL and runs the
plan path against a real binary.

## 7. Extra NICs and port forwards stay in Terraform

**Chosen:** `cloudstack_nic` for additional networks, and an acquired
`cloudstack_ipaddress` per internet-facing network for forwards and
balancers.

**Instead of:** attaching NICs through the API after apply, and resolving
the network's source NAT address in a second apply.

**Because:** provider 0.6 has both resources, so everything shows up in one
plan and is removed by one destroy. The price is one public address per
network that publishes something, which matters on a cloud with a small
public range. That is why the quota counts addresses.

## 8. Providers are described once, and connections are checked for real

**Chosen:** each provider (CloudStack, OpenStack, Proxmox VE, AWS) is one
entry in `clouds.py`: its form fields, which of them are secrets, and whether
the portal can deploy to it. The UI draws its forms from that entry. A
connection check makes a real call (`listZones` for CloudStack) and reports
what it found.

**Instead of:** a form per provider in the frontend, and a "save" that
assumes the details are right.

**Because:** a field added in one place cannot drift between the API and the
UI, and an admin learns about a wrong key or zone when connecting, not when
someone's deploy fails. Providers whose adapters are not shipped yet can
still be saved, and the check says when they arrive instead of pretending to
connect.

**Cost:** the primary cloud still comes from the environment, so changing
it means a restart. Clouds added in the UI can be removed and re-added, not
edited.

