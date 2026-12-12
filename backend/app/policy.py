"""Policy as data.

The schema says what a topology *is*. Policy says what this portal *allows*:
sizes, quotas, lifetimes and what may be exposed. It lives in a YAML file a
platform admin can change without touching code, and it is evaluated in three
places with the same function: while the user is still drawing, when a
project is submitted, and again in the worker before anything is planned.
"""

from __future__ import annotations

import ipaddress
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path

import yaml

from .config import get_settings
from .schema import Topology

WORLD = {"0.0.0.0/0"}


@dataclass(frozen=True)
class Finding:
    rule: str
    severity: str  # deny | warn
    message: str
    node_id: str | None = None

    def as_dict(self) -> dict:
        return asdict(self)


@lru_cache(maxsize=4)
def _load(path: str, mtime: float) -> dict:
    with open(path) as f:
        return yaml.safe_load(f) or {}


def load() -> dict:
    """Cached on the file's mtime, so edits are picked up without a restart."""
    path = Path(get_settings().policy_file)
    if not path.is_absolute() and not path.exists():
        path = Path(__file__).resolve().parent.parent / path
    return _load(str(path), path.stat().st_mtime)


def ttl_bounds(policy: dict | None = None) -> tuple[int, int]:
    ttl = (policy or load()).get("ttl", {})
    return int(ttl.get("default_hours", 72)), int(ttl.get("max_hours", 168))


# Role names before 2.1. A policy file written for them keeps working.
LEGACY_ROLES = {"student": "member", "instructor": "admin"}


def quota_for(role: str, policy: dict | None = None) -> dict[str, int]:
    quotas = (policy or load()).get("quotas", {})
    # Either side may be old: a new role against an old file, or the reverse.
    aliases = {**LEGACY_ROLES, **{new: old for old, new in LEGACY_ROLES.items()}}
    found = quotas.get(role) or quotas.get(aliases.get(role, "")) or quotas.get("member") or quotas.get("student")
    return dict(found or {})


def restrict_ingress_to(policy: dict | None = None) -> str | None:
    return (policy or load()).get("exposure", {}).get("restrict_ingress_to") or None


def evaluate(
    topo: Topology,
    *,
    role: str = "member",
    usage_elsewhere: dict[str, int] | None = None,
    has_ssh_key: bool = True,
    ttl_hours: int | None = None,
    policy: dict | None = None,
) -> list[Finding]:
    """usage_elsewhere is what the user already holds in their other live
    projects, so quotas are judged on the total after this change."""
    policy = policy or load()
    out: list[Finding] = []
    out += _limits(topo, policy)
    out += _allowed(topo, policy)
    out += _exposure(topo, policy)
    out += _quotas(topo, role, usage_elsewhere or {}, policy)
    out += _lifetime(ttl_hours, policy)
    out += _hygiene(topo, has_ssh_key)
    return out


def denied(findings: list[Finding]) -> list[Finding]:
    return [f for f in findings if f.severity == "deny"]


# ---- rule groups -----------------------------------------------------------


def _limits(topo: Topology, policy: dict) -> list[Finding]:
    limits = policy.get("limits", {})
    out = []
    counts = topo.counts()
    if (cap := limits.get("max_machines")) is not None and counts["machines"] > cap:
        out.append(
            Finding("limits.max_machines", "deny", f"{counts['machines']} machines in one project, the limit is {cap}")
        )
    if (cap := limits.get("max_networks")) is not None and counts["networks"] > cap:
        out.append(
            Finding("limits.max_networks", "deny", f"{counts['networks']} networks in one project, the limit is {cap}")
        )
    if (cap := limits.get("max_disk_gb_per_machine")) is not None:
        for vm in topo.of_kind("vm"):
            if (vm.disk_size_gb or 0) > cap:
                out.append(
                    Finding(
                        "limits.max_disk_gb_per_machine",
                        "deny",
                        f"{vm.name} asks for a {vm.disk_size_gb} GB disk, the limit is {cap} GB",
                        vm.id,
                    )
                )
    return out


def _allowed(topo: Topology, policy: dict) -> list[Finding]:
    allowed = policy.get("allowed", {})
    out = []
    offerings = allowed.get("service_offerings") or []
    templates = allowed.get("templates") or []
    for vm in topo.of_kind("vm"):
        if offerings and vm.service_offering and vm.service_offering not in offerings:
            out.append(
                Finding(
                    "allowed.service_offerings",
                    "deny",
                    f"{vm.name} uses the offering {vm.service_offering!r}, allowed: {', '.join(offerings)}",
                    vm.id,
                )
            )
        if templates and vm.template and vm.template not in templates:
            out.append(
                Finding(
                    "allowed.templates",
                    "deny",
                    f"{vm.name} uses the template {vm.template!r}, allowed: {', '.join(templates)}",
                    vm.id,
                )
            )
    supernets = [ipaddress.ip_network(s) for s in allowed.get("network_supernets") or []]
    if supernets:
        for net in topo.of_kind("network"):
            subnet = ipaddress.ip_network(net.cidr)
            if not any(subnet.subnet_of(s) for s in supernets):
                out.append(
                    Finding(
                        "allowed.network_supernets",
                        "deny",
                        f"{net.name} uses {net.cidr}, which is outside the private ranges this policy allows",
                        net.id,
                    )
                )
    return out


def _exposure(topo: Topology, policy: dict) -> list[Finding]:
    exp = policy.get("exposure", {})
    admin = set(exp.get("admin_ports") or [])
    admin_sev = exp.get("admin_ports_open_to_world", "deny")
    databases = set(exp.get("database_ports") or [])
    db_sev = exp.get("database_ports_public", "deny")
    narrowed = bool(exp.get("restrict_ingress_to"))
    out = []
    for vm in topo.of_kind("vm"):
        for p in vm.ports:
            if p.private_port in databases and db_sev in ("deny", "warn"):
                out.append(
                    Finding(
                        "exposure.database_ports_public",
                        db_sev,
                        f"{vm.name} publishes port {p.private_port}, a datastore port. Keep it on a private network behind the application",
                        vm.id,
                    )
                )
            elif p.private_port in admin and p.cidr in WORLD and not narrowed and admin_sev in ("deny", "warn"):
                out.append(
                    Finding(
                        "exposure.admin_ports_open_to_world",
                        admin_sev,
                        f"{vm.name} opens port {p.private_port} to 0.0.0.0/0. Set a source range on that port, for example your own address as a /32",
                        vm.id,
                    )
                )
    return out


def _quotas(topo: Topology, role: str, elsewhere: dict[str, int], policy: dict) -> list[Finding]:
    quota = quota_for(role, policy)
    counts = topo.counts()
    labels = {"machines": "machines", "networks": "networks", "public_ips": "public addresses", "disk_gb": "GB of disk"}
    out = []
    for key, cap in quota.items():
        total = counts.get(key, 0) + elsewhere.get(key, 0)
        if total > cap:
            held = elsewhere.get(key, 0)
            extra = f" ({held} already in your other projects)" if held else ""
            out.append(
                Finding(
                    f"quotas.{key}",
                    "deny",
                    f"this would bring you to {total} {labels.get(key, key)}{extra}, your quota is {cap}",
                )
            )
    return out


def _lifetime(ttl_hours: int | None, policy: dict) -> list[Finding]:
    _, maximum = ttl_bounds(policy)
    if ttl_hours is not None and ttl_hours > maximum:
        return [
            Finding("ttl.max_hours", "deny", f"a lifetime of {ttl_hours} hours was requested, the maximum is {maximum}")
        ]
    return []


def _hygiene(topo: Topology, has_ssh_key: bool) -> list[Finding]:
    out = []
    if not has_ssh_key and topo.of_kind("vm"):
        out.append(
            Finding(
                "hygiene.no_ssh_key",
                "warn",
                "you have no SSH key on your profile, so these machines will only be reachable through the console",
            )
        )
    for net in topo.of_kind("network"):
        if not topo.neighbours(net.id, "vm"):
            out.append(Finding("hygiene.empty_network", "warn", f"{net.name} has no machines on it", net.id))
    for vm in topo.of_kind("vm"):
        if vm.init != "none" and topo.public_network_of(vm.id) is None:
            out.append(
                Finding(
                    "hygiene.init_needs_egress",
                    "warn",
                    f"{vm.name} installs packages at first boot but none of its networks reach the internet",
                    vm.id,
                )
            )
    return out
