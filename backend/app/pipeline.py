"""What a worker does with a claimed job.

Two entry points, one per claimable state:

    plan_stage   render HCL, terraform plan, record the plan and its hash,
                 then park the job for approval
    apply_stage  check the hash, apply exactly that plan, then reconcile
                 the parts Terraform does not own (static NAT)

A failed plan leaves the project as it was, because nothing on the cluster
changed. A failed apply marks the project failed and keeps the workspace, so
a retry plans against the real state instead of starting over.
"""

from __future__ import annotations

import json
import shutil
import time
from datetime import timedelta
from pathlib import Path

from . import audit, clouds, cloudstack, db, generator, identity, jobs, logs, metrics, policy, terraform
from .cloudstack import CloudStackError
from .config import Settings, get_settings
from .models import Job, Project, User, now
from .schema import Topology
from .terraform import PLAN_FILE, Change, Credentials, TerraformError, sha256_file


class StageError(RuntimeError):
    pass


def workspace(project_id: str) -> Path:
    path = Path(get_settings().workspace_root) / project_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def render_context(project: Project, user: User, s: Settings | None = None) -> generator.RenderContext:
    """s is the settings for the project's cloud (clouds.settings_for)."""
    s = s or get_settings()
    return generator.RenderContext(
        project=project.name,
        zone=s.zone,
        template=s.template,
        service_offering=s.service_offering,
        network_offering=s.network_offering,
        disk_offering=s.disk_offering,
        provider_version=s.provider_version,
        ssh_public_key=user.ssh_public_key,
        restrict_ingress_to=policy.restrict_ingress_to(),
    )


def usage_elsewhere(session, username: str, exclude_project_id: str | None) -> dict[str, int]:
    """What a user already holds outside one project, for quota checks."""
    total = {"machines": 0, "networks": 0, "public_ips": 0, "disk_gb": 0}
    for p in session.query(Project).filter(Project.owner == username, Project.status != "destroyed"):
        if p.id == exclude_project_id:
            continue
        held = p.applied_topology or (p.topology if jobs.active(session, p.id) else None)
        if not held:
            continue
        for key, n in Topology.model_validate(held).counts().items():
            total[key] += n
    return total


class _Run:
    """Everything one stage needs, loaded once."""

    def __init__(self, job_id: str):
        with db.session() as s:
            self.job = s.get(Job, job_id)
            self.project = s.get(Project, self.job.project_id)
            self.user = s.query(User).filter(User.username == self.project.owner).one()
            self.cloud = clouds.for_project(s, self.project)
            self.settings = clouds.settings_for(self.cloud)
            self.creds: Credentials = identity.credentials_for(s, self.user, self.cloud)
            self.secrets = identity.secrets_of(s, self.user, self.cloud)
        self.log = logs.writer(job_id, self.secrets)
        self.ws = workspace(self.project.id)
        self.tf = terraform.build(self.settings)
        self.cs = cloudstack.build(self.creds, self.settings)
        self.topology = Topology.model_validate(self.job.topology)
        self.ctx = render_context(self.project, self.user, self.settings)

    def set_project(self, **fields) -> None:
        with db.session() as s:
            project = s.get(Project, self.project.id)
            for key, value in fields.items():
                setattr(project, key, value)

    def resting_status(self) -> str:
        """Where the project goes back to when nothing on the cluster changed."""
        return "running" if self.project.applied_topology else "draft"


# ---- stage 1 ---------------------------------------------------------------


async def plan_stage(job_id: str) -> None:
    run = _Run(job_id)
    destroy = run.job.kind == "destroy"
    started = time.monotonic()
    run.set_project(status="destroying" if destroy else "planning")
    try:
        if not destroy:
            _recheck_policy(run)
            (run.ws / "topology.json").write_text(json.dumps(run.job.topology, indent=2))
            (run.ws / generator.MAIN_TF).write_text(generator.render(run.topology, run.ctx))

        if destroy and not (run.ws / generator.MAIN_TF).exists():
            await run.log("nothing was ever created for this project")
            plan = terraform.Plan()
            (run.ws / PLAN_FILE).write_text("{}")
            plan.sha256 = sha256_file(run.ws / PLAN_FILE)
            nothing_to_apply = True
        else:
            plan = await run.tf.plan(str(run.ws), run.creds, run.log, destroy=destroy)
            nothing_to_apply = False

        nat_changes = _static_nat_changes(run, plan.changes, destroy)
        plan.changes.extend(nat_changes)
        summary = plan.summary()
        summary["empty"] = not plan.changes
        summary["skip_terraform"] = nothing_to_apply
    except (TerraformError, CloudStackError, StageError, OSError) as exc:
        await _fail(run, "planning", str(exc), project_status=run.resting_status())
        return
    finally:
        metrics.STAGE_SECONDS.labels(run.job.kind, "plan").observe(time.monotonic() - started)

    park = not (run.job.auto_approve or not plan.changes)
    if park:
        await run.log("plan ready, waiting for approval")
        run.set_project(status="awaiting_approval")
    with db.session() as s:
        target = "awaiting_approval" if park else "approved"
        jobs.move(s, job_id, "planning", target, plan_summary=summary, plan_sha256=plan.sha256)


def _recheck_policy(run: _Run) -> None:
    """Policy was checked when the project was submitted. It is checked again
    here because the file may have changed, and because the worker should
    not trust that every job came through the API."""
    with db.session() as s:
        elsewhere = usage_elsewhere(s, run.user.username, run.project.id)
    findings = policy.evaluate(
        run.topology,
        role=run.user.role,
        usage_elsewhere=elsewhere,
        has_ssh_key=bool(run.user.ssh_public_key),
        ttl_hours=run.project.ttl_hours,
    )
    blocked = policy.denied(findings)
    if blocked:
        for f in blocked:
            metrics.POLICY_DENIALS.labels(f.rule).inc()
        raise StageError("blocked by policy: " + "; ".join(f.message for f in blocked))


def _static_nat_changes(run: _Run, changes: list[Change], destroy: bool) -> list[Change]:
    """Static NAT is applied through the API, so Terraform's plan cannot show
    it. It is added to the summary here so the review is complete."""
    held = (run.project.resource_ids or {}).get("static_nats", {})
    wanted = {} if destroy else {n["name"]: n for n in generator.static_nat_plan(run.topology, run.ctx)}
    recreated = {
        c.address.split(".", 1)[1]
        for c in changes
        if c.address.startswith("cloudstack_instance.") and c.action in ("replace", "delete")
    }
    out = []
    for name in held:
        if name not in wanted:
            out.append(Change(f"static_nat.{name}", "delete"))
    for name, want in wanted.items():
        if name not in held:
            out.append(Change(f"static_nat.{name}", "create"))
        elif held[name].get("rules") != want["rules"] or generator.tf_id(want["machine"]) in recreated:
            out.append(Change(f"static_nat.{name}", "replace"))
    return out


# ---- stage 2 ---------------------------------------------------------------


async def apply_stage(job_id: str) -> None:
    run = _Run(job_id)
    destroy = run.job.kind == "destroy"
    summary = run.job.plan_summary or {}
    run.set_project(status="destroying" if destroy else "applying")

    started = time.monotonic()
    try:
        plan_path = run.ws / PLAN_FILE
        if not plan_path.exists() or sha256_file(plan_path) != run.job.plan_sha256:
            raise StageError("the saved plan is not the one that was approved; plan again")

        nat_changes = {
            c["address"].split(".", 1)[1]: c["action"]
            for c in summary.get("changes", [])
            if c["address"].startswith("static_nat.")
        }
        held = dict((run.project.resource_ids or {}).get("static_nats", {}))

        # Addresses that are going away, or whose machine is being rebuilt,
        # are released before Terraform runs. CloudStack will not cleanly
        # destroy a machine or network that still has static NAT on it.
        for name, action in nat_changes.items():
            if action in ("delete", "replace") and name in held:
                await run.log(f"api: releasing static NAT address {held[name].get('address', '')} ({name})")
                run.cs.disable_static_nat(held.pop(name)["id"])
        run.set_project(resource_ids={**(run.project.resource_ids or {}), "static_nats": held})

        if not summary.get("skip_terraform"):
            await run.tf.apply(str(run.ws), run.creds, run.log)
    except (TerraformError, CloudStackError, StageError, OSError) as exc:
        await _fail(run, "applying", str(exc), project_status="failed")
        return
    finally:
        metrics.STAGE_SECONDS.labels(run.job.kind, "apply").observe(time.monotonic() - started)

    with db.session() as s:
        jobs.move(s, job_id, "applying", "reconciling")

    started = time.monotonic()
    try:
        if destroy:
            outputs: dict = {}
        else:
            outputs = await run.tf.outputs(str(run.ws), run.creds)
            for want in generator.static_nat_plan(run.topology, run.ctx):
                if nat_changes.get(want["name"]) in ("create", "replace"):
                    machine = outputs["machines"][want["machine"]]
                    result = run.cs.enable_static_nat(
                        outputs["networks"][want["network"]], machine["id"], want["rules"]
                    )
                    held[want["name"]] = {**result, "machine": want["machine"], "rules": want["rules"]}
                    await run.log(f"api: static NAT {result['address']} -> {want['machine']}")
            outputs["static_nats"] = {k: {"address": v["address"], "machine": v["machine"]} for k, v in held.items()}
            outputs["endpoints"] = endpoints(run.topology, outputs)
    except (TerraformError, CloudStackError, KeyError, OSError) as exc:
        run.set_project(resource_ids={**(run.project.resource_ids or {}), "static_nats": held})
        await _fail(run, "reconciling", str(exc), project_status="failed")
        return
    finally:
        metrics.STAGE_SECONDS.labels(run.job.kind, "reconcile").observe(time.monotonic() - started)

    with db.session() as s:
        project = s.get(Project, run.project.id)
        if destroy:
            project.status = "destroyed"
            project.outputs, project.resource_ids = {}, {}
            project.applied_topology, project.expires_at = None, None
            shutil.rmtree(run.ws, ignore_errors=True)
        else:
            project.status = "running"
            project.outputs = outputs
            project.resource_ids = {"static_nats": held}
            project.applied_topology = run.job.topology
            if project.expires_at is None:
                project.expires_at = now() + timedelta(hours=project.ttl_hours)
        audit.record(s, run.job.requested_by, f"{run.job.kind}.succeeded", project.id, job=job_id)
        jobs.move(s, job_id, "reconciling", "succeeded")
    metrics.JOBS.labels(run.job.kind, "succeeded").inc()
    await run.log("done")


def endpoints(topo: Topology, outputs: dict) -> list[dict]:
    """How to reach what was published, in the words a user needs."""
    out = []
    shared = outputs.get("public_ips", {})
    static = {v["machine"]: v["address"] for v in outputs.get("static_nats", {}).values()}
    for vm in topo.of_kind("vm"):
        net = topo.public_network_of(vm.id)
        for p in vm.ports:
            if vm.name in static:
                address, port = static[vm.name], p.private_port
            elif net is not None and net.name in shared:
                address, port = shared[net.name]["address"], p.public_port
            else:
                continue
            out.append(
                {
                    "target": vm.name,
                    "protocol": p.protocol,
                    "address": address,
                    "port": port,
                    "hint": _hint(address, port, p.private_port),
                }
            )
    for lb in topo.of_kind("loadbalancer"):
        net = topo.neighbours(lb.id, "network")[0]
        if net.name in shared:
            address = shared[net.name]["address"]
            out.append(
                {
                    "target": lb.name,
                    "protocol": "tcp",
                    "address": address,
                    "port": lb.public_port,
                    "hint": _hint(address, lb.public_port, lb.private_port),
                }
            )
    return out


def _hint(address: str, port: int, private_port: int) -> str:
    if private_port == 22:
        return f"ssh -p {port} ubuntu@{address}" if port != 22 else f"ssh ubuntu@{address}"
    if private_port in (80, 8080, 8000, 3000):
        return f"http://{address}" + ("" if port == 80 else f":{port}")
    if private_port in (443, 8443):
        return f"https://{address}" + ("" if port == 443 else f":{port}")
    return f"{address}:{port}"


async def _fail(run: _Run, source: str, message: str, project_status: str) -> None:
    await run.log(f"error: {message}")
    with db.session() as s:
        s.get(Project, run.project.id).status = project_status
        audit.record(
            s,
            run.job.requested_by,
            f"{run.job.kind}.failed",
            run.project.id,
            job=run.job.id,
            stage=source,
            error=message[:300],
        )
        jobs.move(s, run.job.id, source, "failed", error=message)
    metrics.JOBS.labels(run.job.kind, "failed").inc()
