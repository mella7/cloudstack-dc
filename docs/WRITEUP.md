<!--
Draft for mella7.me / Medium. Before publishing, check that every sentence
about the cluster matches what you actually ran, and fill in the hardware
paragraph near the end from docs/HARDWARE.md.
-->

# I rebuilt my CloudStack portal after asking what would break it

The first version of `cloudstack-dc` did what I wanted. You dragged networks
and machines onto a canvas, pressed Deploy, and a FastAPI backend generated
Terraform and applied it against a CloudStack test cluster while the log streamed
into the browser.

Then I went through it the way a reviewer would, and wrote down what would
go wrong with thirty users instead of one.

- Two browser tabs pressing Deploy on the same project would run two
  Terraform processes against one state file.
- The deploy ran as a background task inside the web process. Restart the
  server mid-apply and the project stayed in "applying" forever.
- Deploy meant apply. Nobody saw what was about to change, including when an
  edit quietly replaced a machine.
- Every deploy, for every user, ran with one admin API key. My own
  conference talk is about CI pipelines holding more privilege than they
  need. I had built one.
- There was no way to log in to the machines except the console.

Version 2 is the answer to that list.

## Nothing happens until you have read the plan

Submitting a drawing now produces a plan, not infrastructure. The worker
runs `terraform plan -out`, stores a summary and the SHA-256 of the plan
file, and stops. The review screen shows each resource with create, change,
replace or destroy. Approving it runs exactly that file, and only if the
hash still matches.

The job also carries its own snapshot of the topology. If someone edits the
project while a plan is waiting, the approved plan is not affected.

For people who do not live in the cloud console every day, this turned out
to be the feature that matters most. "Changing the template replaces your
machine" is something you can explain ten times, or show once in a diff
before it happens.

## A queue made of one SQL statement

I did not want to add Redis next to a four-machine cluster, so jobs live in the same
database as everything else. The interesting part is that correctness comes
from two small things in SQL, not from locks in Python.

Every state change is a compare-and-set:

```sql
UPDATE jobs SET status = 'planning' WHERE id = ? AND status = 'queued'
```

If no row changed, another worker got there first. And a partial unique
index allows only one unfinished job per project, so the two-tabs problem is
refused by the database before any of my code can get it wrong.

Workers send a heartbeat while they run a job. A job whose heartbeat goes
stale is marked failed and its Terraform state is kept, so pressing Retry
plans against what really exists.

## The portal stopped being root for everyone

Each portal user now gets a CloudStack account of their own the first time
they deploy. The admin key creates that account, registers an API key for it
and sets its resource limits. After that it is out of the picture: Terraform
runs with the user's key.

So tenancy is enforced in two places that do not share code. The API checks
who owns a project, and CloudStack refuses anything that account does not
own. The quota exists twice as well, once in the portal's policy file and
once as limits on the CloudStack account.

## Guardrails you can read

Limits, quotas, lifetimes and exposure rules live in a YAML file. The same
function evaluates it while you are still drawing, when you submit, and
again in the worker. Open remote desktop to the whole internet and the
machine turns red on the canvas with a sentence telling you what to do
instead.

Writing the policy also found problems in my own starter templates. One
published SSH to everyone. Another put a database on a private network and
asked it to install packages at first boot, with no route to a mirror.

## The check that embarrassed me

The Terraform generator had unit tests. They asserted that the output
contained the strings I expected.

Then I ran the output through `terraform validate` against the real
CloudStack provider. It failed. I had written `disk_offering_id` and
`zone_id` on `cloudstack_disk`, the provider wants `disk_offering` and
`zone`, and I had a passing test confirming the wrong names.

Now CI renders every starter template, validates it against the provider
schema, and plans it with a real binary. The same step answered a design
question. The provider has a `cloudstack_nic` resource, so extra network
interfaces no longer go through the API after apply. They are ordinary
resources in the plan, and one destroy removes everything.

The dry-run simulator got more honest too. It parses the rendered HCL, keeps
state, and computes a real diff. Which changes count as "replace" comes from
the `ForceNew` flags in the provider source.

## What CloudStack taught me the hard way

These are in the generator now, so nobody using the portal has to learn them
the way I did.

A new isolated network blocks all outbound traffic. The machine boots, looks
healthy, and cannot reach a package mirror.

A port forward without a matching firewall rule is accepted and then drops
everything. No error anywhere.

When the public address range is used up, asking for another address can
return the network's own source NAT address. Put static NAT on that and the
whole network loses its way out. The client now checks, gives the address
back and says why.

## What is still missing

Sign-in is local accounts. The function that reads the token is the only
thing that has to change for an organisation's identity provider, but it has
not changed yet.

Terraform state sits on the worker's disk, so workers on several hosts would
need a remote backend.

<!-- Hardware paragraph: say which checklist steps you ran, on which
cluster, with which CloudStack version, and what broke. -->

## Stack

FastAPI, SQLAlchemy, Pydantic, Terraform with the CloudStack provider,
Prometheus metrics. React, TypeScript and React Flow on the front. 136
backend tests, 26 frontend tests, and a 30-step end-to-end run over HTTP in
CI.

Code: github.com/mella7/cloudstack-dc
