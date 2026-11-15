# Architecture

## The pipeline

```
canvas -> topology JSON -> schema -> policy -> job -> plan -> approval -> apply -> reconcile
```

The topology JSON is the only thing the user owns. Everything after it is
derived, and can be thrown away and rebuilt.

| Step | Code | What can stop it |
|---|---|---|
| Schema | `schema.py` | Illegal link, machine with no network, two things on one public port |
| Policy | `policy.py` + `policies/lab.yaml` | Quota, size, lifetime, exposure rules |
| Job | `jobs.py` | The project already has an unfinished run |
| Plan | `pipeline.plan_stage` | Policy changed since submission, Terraform validation, provider errors |
| Approval | `routes/jobs.py` | The user discards the plan |
| Apply | `pipeline.apply_stage` | Plan file no longer matches the approved hash, provider errors |
| Reconcile | `pipeline.apply_stage` | CloudStack API errors (static NAT) |

Schema and policy run three times with the same code: while the user is
drawing (`POST /validate`), when the project is submitted, and again in the
worker before planning. The worker does not assume a job came through the API.

## Job state machine

```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> planning: worker claims
    planning --> awaiting_approval: plan has changes
    planning --> approved: nothing to change, or auto-approved destroy
    planning --> failed
    awaiting_approval --> approved: user approves
    awaiting_approval --> cancelled: user discards
    approved --> applying: worker claims
    applying --> reconciling
    applying --> failed
    reconciling --> succeeded
    reconciling --> failed
```

Every transition is `UPDATE jobs SET status = :to WHERE id = :id AND status = :from`.
If the row count is zero, someone else got there first. That one statement
is the whole concurrency story: it works the same on SQLite and PostgreSQL,
and it makes it safe to run several workers.

A partial unique index allows at most one job per project in any unfinished
state. Submitting an edit while a plan is waiting returns 409 from the
database, not from application logic.

What happens to the project when a job ends:

| Job ended in | Project goes to | Why |
|---|---|---|
| failed while planning | where it was (running or draft) | nothing on the cluster changed |
| cancelled | where it was, desired topology reset to the applied one | the canvas should show reality |
| failed while applying or reconciling | failed, workspace kept | the cluster may be half changed, a retry plans against real state |
| succeeded | running, or destroyed | |

## Two implementations of everything external

```
Terraform  (protocol)          CloudStack  (protocol)
 ├─ RealTerraform   subprocess   ├─ RealCloudStack   signed HTTP
 └─ FakeTerraform   simulator    └─ FakeCloudStack   file-backed stand-in
```

`DRY_RUN=true` picks the fakes. Routes, the queue, the worker and the UI do
not know which one they have.

The Terraform simulator is not a canned transcript. It parses the resources
out of the rendered HCL, keeps a state file, and computes create, update,
replace and delete by comparing the two. Which attribute changes count as
"replace" comes from the `ForceNew` flags in the provider source, so an edit
in dry run plans the way it would for real.

## Data

| Table | Holds |
|---|---|
| `users` | Local account, role, SSH public key, the user's CloudStack account and encrypted key |
| `projects` | Desired topology, applied topology, canvas layout, outputs, expiry |
| `jobs` | One run: kind, status, topology snapshot, plan summary, plan hash, heartbeat |
| `log_lines` | Run output, one row per line with a sequence number |
| `audit_events` | Who did what, written in the same transaction as the change |

Desired and applied topology are separate columns on purpose. The applied
one only moves when an apply succeeds, so the difference between them is
always "what is pending".

## Log streaming

The worker writes each line to `log_lines` after masking it. The stream
endpoint replays from the client's `Last-Event-ID` and then tails. A reload
or a dropped connection resumes exactly where it stopped, and a finished
run can be read back later from the same table.

The frontend reads the stream with `fetch` instead of `EventSource`, because
`EventSource` cannot send an `Authorization` header and the alternative is
putting the session token in the URL.

## What goes through the API instead of Terraform

| Thing | Why |
|---|---|
| CloudStack account and key per user | It has to exist before Terraform can run as that user |
| Static NAT | The address has to be checked before it is used, see `enable_static_nat` |
| Start, stop, reboot | Not a desired-state concept |
| Console | Needs a login session, not a signed request |

Static NAT changes are added to the plan summary by the portal, so the
review screen still shows everything that will happen.

## Running more than one of things

- **API processes**: stateless apart from the login throttle. Put any number
  behind a load balancer on a shared database.
- **Workers**: run `python -m app.worker` as many times as needed with
  `WORKER_ENABLED=false` on the API. They coordinate only through the
  database. On more than one host they need shared workspace storage or a
  remote Terraform backend, which is not built.
