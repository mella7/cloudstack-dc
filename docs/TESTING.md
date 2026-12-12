# Testing

| Layer | Command | Needs |
|---|---|---|
| Backend unit and API | `make test-backend` | nothing |
| HCL against the provider schema | `make validate-hcl` | terraform or tofu, registry access |
| Plan path with a real binary | `DC_TERRAFORM_BIN=terraform pytest tests/test_terraform.py` | same |
| Frontend | `make test-frontend` | nothing |
| End to end over HTTP | `make dev-api`, then `make e2e` | nothing |
| Real cluster | [HARDWARE.md](HARDWARE.md) | a CloudStack zone |

CI runs the first five on every push.

## Backend

152 tests, 9 of which need a Terraform binary and skip without one.

| File | What it pins down |
|---|---|
| `test_schema.py` | Every graph rule: legal links, one front door per machine, shared public port namespace, balancer membership |
| `test_policy.py` | Limits, quotas across projects, exposure rules, lifetime |
| `test_generator.py` | Resource shapes, firewall and forward pairing, no credentials rendered, escaping |
| `test_terraform.py` | Simulator diff semantics, plan hash, and with a real binary: every template plans, bad attributes are rejected, hostile strings survive a real parser |
| `test_cloudstack.py` | Request signing, account bootstrap, static NAT guard and rollback, async job polling, the connection check, against a stub HTTP transport |
| `test_jobs.py` | One unfinished job per project, single claim under contention, illegal transitions, recovery of orphaned jobs |
| `test_api.py` | Auth, ownership, the plan and approval flow, edits, cancel, retry, failure injection at each stage, expiry, audit, metrics |
| `test_clouds.py` | Admin-only connections, sealed keys never returned or logged, real and next-release checks, a project running on the cloud it was created on, upgrading an old database |

Tests run the worker with `Worker().drain()`, which claims and runs jobs
through the same code as the long-running loop.

## Failure injection

```bash
DRY_RUN_FAIL_AT=apply make dev-api
```

`plan`, `apply` or `reconcile`. Deploy something and check that the project
lands in the right state, the log shows the error, the workspace survives
and Retry recovers. The apply failure stops halfway through, so the retry
plan shows only what is still missing.

## Frontend

40 tests with Vitest. `src/lib/contract.test.ts` is the one to know: it
reads `ALLOWED_LINKS` out of `backend/app/schema.py` and checks the
TypeScript table against it for every pair of node kinds, so the canvas
cannot offer a cable the server will refuse. `src/lib/plan.test.ts` pins
how planned resources are matched back to the parts they belong to, using
the same naming rule as the generator's `tf_id`. `src/lib/theme.test.ts`
checks that the theme follows the system until one is picked, and that a
picked one survives a reload. `src/pages/Clouds.test.tsx` covers the connect
form: each provider's own fields, hidden secrets, and when Test and Save are
allowed.

## Screenshots

`docs/img` and the README's `demo.gif` are rendered from the running UI,
not taken by hand. With `make clean`, `make dev-api` and `make dev-web`
running, `make screenshots` signs in with the demo accounts, walks through
drawing, a guardrail, the plan and the apply, and rewrites every image.
The tour runs in the dark theme and also saves `running-light.png`, which
the README shows to readers on a light GitHub theme.

## End to end

`scripts/e2e.py` signs in as two users against a running server and walks
the whole flow: refused when unauthenticated, policy block, plan streamed
over SSE, approval gate, isolation between users, resumed stream, apply,
endpoints, machine actions, edit, audit, metrics, destroy. Everything it
creates is named `e2e-*` and removed in a `finally` block.

## Not covered

- Dragging on the canvas itself. The rules under it are tested, the React
  Flow wiring is not.
- PostgreSQL. The SQL is written to be portable but only SQLite runs in CI.
- Load. Thirty users pressing Deploy at once has not been measured.
