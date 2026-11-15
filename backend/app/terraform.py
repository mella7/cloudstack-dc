"""Terraform behind an interface, with a real and a simulated implementation.

The worker only ever talks to the `Terraform` protocol. RealTerraform shells
out. FakeTerraform keeps a tiny state file and computes create / update /
replace / delete from the rendered HCL, so a dry run exercises the same plan
and approval flow, including edits that produce a real diff.

The run is deliberately two steps with a hash between them:

    plan   ->  tfplan on disk, summarised for the user, SHA-256 recorded
    apply  ->  only that tfplan, and only if the hash still matches

so what was approved is exactly what runs.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from .config import Settings

Log = Callable[[str], Awaitable[None]]
PLAN_FILE = "tfplan"


@dataclass(frozen=True)
class Credentials:
    api_url: str
    api_key: str
    secret_key: str

    def env(self) -> dict[str, str]:
        return {
            "CLOUDSTACK_API_URL": self.api_url,
            "CLOUDSTACK_API_KEY": self.api_key,
            "CLOUDSTACK_SECRET_KEY": self.secret_key,
        }


@dataclass
class Change:
    address: str
    action: str  # create | update | replace | delete

    def as_dict(self) -> dict:
        return {"address": self.address, "action": self.action}


@dataclass
class Plan:
    changes: list[Change] = field(default_factory=list)
    sha256: str = ""

    def summary(self) -> dict:
        counts = {"create": 0, "update": 0, "replace": 0, "delete": 0}
        for c in self.changes:
            counts[c.action] += 1
        return {"counts": counts, "changes": [c.as_dict() for c in self.changes]}


class TerraformError(RuntimeError):
    pass


class Terraform(Protocol):
    async def plan(self, workdir: str, creds: Credentials, log: Log, destroy: bool = False) -> Plan: ...

    async def apply(self, workdir: str, creds: Credentials, log: Log) -> None: ...

    async def outputs(self, workdir: str, creds: Credentials) -> dict: ...


def sha256_file(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# ---- the real thing --------------------------------------------------------


def summarise_show_json(doc: dict) -> list[Change]:
    """Reduce `terraform show -json tfplan` to one action per resource."""
    changes = []
    for rc in doc.get("resource_changes", []):
        actions = rc.get("change", {}).get("actions", [])
        if actions in (["no-op"], ["read"]) or not actions:
            continue
        if "create" in actions and "delete" in actions:
            action = "replace"
        else:
            action = actions[0]
        changes.append(Change(rc["address"], action))
    return changes


class RealTerraform:
    def __init__(self, settings: Settings):
        self.bin = settings.terraform_bin

    async def _run(self, args: list[str], workdir: str, creds: Credentials, log: Log | None) -> tuple[int, str]:
        env = {**os.environ, **creds.env(), "TF_IN_AUTOMATION": "1", "TF_INPUT": "0"}
        if log:
            await log(f"$ terraform {' '.join(args)}")
        proc = await asyncio.create_subprocess_exec(
            self.bin,
            *args,
            cwd=workdir,
            env=env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        assert proc.stdout is not None
        captured = []
        async for raw in proc.stdout:
            line = raw.decode(errors="replace").rstrip("\n")
            captured.append(line)
            if log:
                await log(line)
        return await proc.wait(), "\n".join(captured)

    async def plan(self, workdir: str, creds: Credentials, log: Log, destroy: bool = False) -> Plan:
        for step in (["init", "-input=false", "-no-color"], ["validate", "-no-color"]):
            rc, _ = await self._run(step, workdir, creds, log)
            if rc != 0:
                raise TerraformError(f"terraform {step[0]} failed")
        args = ["plan", "-input=false", "-no-color", f"-out={PLAN_FILE}"]
        if destroy:
            args.append("-destroy")
        rc, _ = await self._run(args, workdir, creds, log)
        if rc != 0:
            raise TerraformError("terraform plan failed")
        rc, shown = await self._run(["show", "-json", PLAN_FILE], workdir, creds, None)
        if rc != 0:
            raise TerraformError("terraform show failed")
        return Plan(summarise_show_json(json.loads(shown)), sha256_file(Path(workdir) / PLAN_FILE))

    async def apply(self, workdir: str, creds: Credentials, log: Log) -> None:
        rc, _ = await self._run(["apply", "-input=false", "-no-color", PLAN_FILE], workdir, creds, log)
        if rc != 0:
            raise TerraformError("terraform apply failed")

    async def outputs(self, workdir: str, creds: Credentials) -> dict:
        rc, raw = await self._run(["output", "-json"], workdir, creds, None)
        if rc != 0:
            raise TerraformError("terraform output failed")
        return {k: v.get("value") for k, v in json.loads(raw or "{}").items()}


# ---- the simulator ---------------------------------------------------------

_RESOURCE = re.compile(r'^resource "([a-z_]+)" "([a-zA-Z0-9_]+)" \{\n(.*?)^\}', re.M | re.S)
_ATTR = re.compile(r"^  ([a-z_]+)\s+= (.+)$", re.M)

# Attributes whose change forces a new resource. Taken from the ForceNew
# flags in the CloudStack provider source at v0.6.0, so the simulator calls
# the same changes "replace" that the real provider would.
FORCE_NEW: dict[str, set[str]] = {
    "cloudstack_instance": {"network_id", "template", "zone", "root_disk_size"},
    "cloudstack_network": {"cidr", "zone"},
    "cloudstack_ipaddress": {"network_id", "zone"},
    "cloudstack_disk": {"name", "zone"},
    "cloudstack_nic": {"network_id", "virtual_machine_id"},
    "cloudstack_ssh_keypair": {"name", "public_key"},
    "cloudstack_loadbalancer_rule": {"ip_address_id", "network_id", "private_port", "public_port"},
}

_VERB = {"create": "Creating", "update": "Modifying", "replace": "Replacing", "delete": "Destroying"}
_DONE = {"create": "Creation", "update": "Modifications", "replace": "Replacement", "delete": "Destruction"}
_STATE = "fake.tfstate.json"
_NS = uuid.UUID("6f1d3c1e-7a0b-4a51-9d55-0c0ffee0dc00")


def parse_resources(hcl: str) -> dict[str, dict]:
    out = {}
    for rtype, name, body in _RESOURCE.findall(hcl):
        out[f"{rtype}.{name}"] = {
            "hash": hashlib.sha256(body.encode()).hexdigest(),
            "attrs": dict(_ATTR.findall(body)),
        }
    return out


class FakeTerraform:
    def __init__(self, settings: Settings):
        self.delay = settings.dry_run_delay
        self.fail_at = settings.dry_run_fail_at

    async def _tick(self) -> None:
        if self.delay:
            await asyncio.sleep(self.delay)

    def _state(self, workdir: str) -> dict:
        path = Path(workdir) / _STATE
        return json.loads(path.read_text()) if path.exists() else {}

    async def plan(self, workdir: str, creds: Credentials, log: Log, destroy: bool = False) -> Plan:
        await log("$ terraform init -input=false -no-color")
        await log("Initializing provider plugins...")
        await log("- Installing cloudstack/cloudstack v0.6.0...")
        await self._tick()
        await log("$ terraform validate -no-color")
        await log("Success! The configuration is valid.")
        await log(f"$ terraform plan -input=false -no-color -out={PLAN_FILE}" + (" -destroy" if destroy else ""))
        await self._tick()
        if self.fail_at == "plan":
            await log("Error: simulated failure during terraform plan")
            raise TerraformError("terraform plan failed")

        current = self._state(workdir)
        desired = {} if destroy else parse_resources((Path(workdir) / "main.tf").read_text())
        changes: list[Change] = []
        for address, res in desired.items():
            if address not in current:
                changes.append(Change(address, "create"))
            elif current[address]["hash"] != res["hash"]:
                rtype = address.split(".")[0]
                old, new = current[address]["attrs"], res["attrs"]
                forced = any(old.get(a) != new.get(a) for a in FORCE_NEW.get(rtype, ()))
                changes.append(Change(address, "replace" if forced else "update"))
        changes += [Change(a, "delete") for a in current if a not in desired]

        plan_path = Path(workdir) / PLAN_FILE
        plan_path.write_text(
            json.dumps({"desired": desired, "changes": [c.as_dict() for c in changes]}, sort_keys=True)
        )
        for c in changes:
            await log(
                f"  {'-/+' if c.action == 'replace' else {'create': '+', 'update': '~', 'delete': '-'}[c.action]} {c.address}"
            )
        plan = Plan(changes, sha256_file(plan_path))
        n = plan.summary()["counts"]
        await log(
            f"Plan: {n['create'] + n['replace']} to add, {n['update']} to change, "
            f"{n['delete'] + n['replace']} to destroy."
        )
        return plan

    async def apply(self, workdir: str, creds: Credentials, log: Log) -> None:
        await log(f"$ terraform apply -input=false -no-color {PLAN_FILE}")
        saved = json.loads((Path(workdir) / PLAN_FILE).read_text())
        state = self._state(workdir)
        for i, change in enumerate(saved["changes"]):
            address, action = change["address"], change["action"]
            await log(f"{address}: {_VERB[action]}...")
            await self._tick()
            if self.fail_at == "apply" and i == len(saved["changes"]) // 2:
                await log(f"Error: simulated failure while {_VERB[action].lower()} {address}")
                (Path(workdir) / _STATE).write_text(json.dumps(state))
                raise TerraformError("terraform apply failed")
            if action == "delete":
                state.pop(address, None)
            else:
                state[address] = saved["desired"][address]
            await log(f"{address}: {_DONE[action]} complete")
        (Path(workdir) / _STATE).write_text(json.dumps(state))
        await log(f"Apply complete! {len(saved['changes'])} resources changed.")

    async def outputs(self, workdir: str, creds: Credentials) -> dict:
        """Synthesised from the topology, with stable ids. Public addresses
        come from 203.0.113.0/24, the range reserved for documentation."""
        state = self._state(workdir)
        topo_path = Path(workdir) / "topology.json"
        topo = json.loads(topo_path.read_text()) if topo_path.exists() else {"nodes": [], "edges": []}
        project = Path(workdir).name
        ident = lambda address: str(uuid.uuid5(_NS, f"{project}:{address}"))  # noqa: E731
        ref = lambda name: name.replace("-", "_")  # noqa: E731

        machines, networks, public_ips = {}, {}, {}
        vm_index = 0
        for node in topo["nodes"]:
            name = node["name"]
            if node["kind"] == "network" and f"cloudstack_network.{ref(name)}" in state:
                networks[name] = ident(f"cloudstack_network.{ref(name)}")
                if f"cloudstack_ipaddress.{ref(name)}" in state:
                    octet = 10 + int(hashlib.sha256(f"{project}:{name}".encode()).hexdigest(), 16) % 240
                    public_ips[name] = {
                        "id": ident(f"cloudstack_ipaddress.{ref(name)}"),
                        "address": f"203.0.113.{octet}",
                    }
            if node["kind"] == "vm" and f"cloudstack_instance.{ref(name)}" in state:
                primary = (state[f"cloudstack_instance.{ref(name)}"]["attrs"].get("network_id", "")).split(".")
                cidr = next(
                    (
                        n.get("cidr", "10.1.1.0/24")
                        for n in topo["nodes"]
                        if n["kind"] == "network" and len(primary) > 1 and ref(n["name"]) == primary[1]
                    ),
                    "10.1.1.0/24",
                )
                prefix = ".".join(cidr.split("/")[0].split(".")[:3])
                vm_index += 1
                machines[name] = {
                    "id": ident(f"cloudstack_instance.{ref(name)}"),
                    "ip": f"{prefix}.{10 + vm_index}",
                }
        return {"machines": machines, "networks": networks, "public_ips": public_ips}


def build(settings: Settings) -> Terraform:
    return FakeTerraform(settings) if settings.dry_run else RealTerraform(settings)
