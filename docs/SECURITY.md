# Security model

What the portal protects, how, and where it stops.

## Who can do what

| | Member | Admin |
|---|---|---|
| Create, plan, approve, destroy own projects | yes | yes |
| See or act on someone else's project | no, it is reported as "not found" | yes, and the audit log records the admin as the actor |
| Read the audit log | own events | all |
| Connect, check and remove clouds | no | yes |
| Quota | from `quotas.member` | from `quotas.admin` |

## Controls

**Tenancy is enforced twice.** The API checks ownership on every project
route. Separately, each user's deploys run with that user's own CloudStack
key, so a request that somehow got past the API would still be acting as an
account that does not own the target.

**The admin key has one job.** In `per_user` mode it creates accounts,
registers a key for them and sets their resource limits. It is not used to
plan, apply or call the API for a project.

**Nothing is created without approval.** A deploy stops at
`awaiting_approval`. Only the owner or an admin can approve, and the
apply stage runs the approved plan file only if its hash still matches.

**Secrets at rest.** Each user's CloudStack secret and console password are
encrypted with a key derived from `SECRET_KEY` (Fernet). Portal passwords
are stored as scrypt hashes.

**Secrets in transit to Terraform.** Passed through the subprocess
environment. The generated provider block is empty, and a test asserts that
neither the admin key nor a user key appears in rendered HCL.

**Secrets in logs.** Every line is masked before it is written: first by
exact replacement of the keys in play for that job, then by a pattern for
anything shaped like a credential assignment. Masking happens before
storage, so the database and the stream are both clean.

**Generated code.** Node and project names must match
`^[a-z][a-z0-9-]{1,30}$`. Offering and template names are restricted to a
safe character set, and every string is escaped for quotes, backslashes,
newlines and `${` / `%{` interpolation when rendered. A test runs hostile
values through a real HCL parser.

**Exposure policy.** By default, management ports cannot be opened to
`0.0.0.0/0` and datastore ports cannot be published at all. An admin can
also force every ingress rule down to one range with
`exposure.restrict_ingress_to`.

**Cloud connections.** Only admins can see or change them. A connection's
keys are sealed with the same Fernet key as user secrets, the API only ever
says which secrets are set, and every key of the cloud a job runs on is
masked out of its log. The primary cloud's keys never enter the database at
all; they stay in the environment.

**Sessions.** HS256 tokens, eight hours, kept in `sessionStorage` and sent
as a bearer header. They never appear in a URL, which is why the log stream
uses `fetch` and not `EventSource`.

**Login.** Five failures per client and username in five minutes, then 429.
Unknown usernames take the same code path as wrong passwords.

**Unsafe configuration fails at startup.** Outside dry run the app refuses
to start with the development `SECRET_KEY`, with demo users enabled, or
without CloudStack credentials.

**Audit.** Logins, submissions, approvals, discards, machine actions,
console access, lifetime extensions, expiry and identity provisioning are
recorded with actor and project, in the same transaction as the change.

## Known gaps

- **No single sign-on.** Accounts are local and there is no self-service
  password change. `current_user` in `deps.py` is the one function to
  replace with an OIDC check.
- **The login throttle is per process** and resets on restart.
- **The admin key is still powerful.** It is used narrowly, but it is in
  the API's environment. A stricter setup would give the portal a CloudStack
  role that can only create accounts and keys.
- **Rotating `SECRET_KEY` invalidates stored CloudStack secrets.** There is
  no re-encryption step.
- **Console links** are whatever CloudStack returns. If the management
  server serves them over plain HTTP, so does the link.
- **Terraform state is on the worker's disk**, unencrypted, readable by the
  portal's OS user. State can contain resource attributes.
- **No CSRF concern by construction** (bearer header, no cookies), but that
  also means a script injected into the page could read the token. The UI
  renders all user-supplied text as text, never as HTML.
- **Dry-run demo accounts** (`alice`, `bob`, `carol`, password equal to the
  username) exist only when `SEED_DEMO_USERS=true`.

## Reporting

Open an issue without exploit details, or contact the maintainer directly.
