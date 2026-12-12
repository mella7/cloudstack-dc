"""The topology contract.

Topology JSON is the source of truth for a project. Terraform is a build
artifact: it is regenerated from the topology on every run and never read
back. Everything the canvas can express is described here, and the link
table is mirrored in the frontend so an illegal cable is refused while it is
being dragged. The backend refuses it again, because the API is reachable
without the UI.
"""

from __future__ import annotations

import ipaddress
import re
from typing import Annotated, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,30}$")
# Offering and template names are free text in CloudStack. They are escaped
# when rendered, and also restricted here so nothing exotic reaches the HCL.
LABEL_RE = re.compile(r"^[\w .\-+()/:]{1,80}$")
SSH_KEY_RE = re.compile(
    r"^(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp(256|384|521)|sk-ssh-ed25519@openssh\.com) "
    r"[A-Za-z0-9+/]{40,}={0,3}( [\w@.\-+ ]{0,80})?$"
)

# Edges are undirected. A pair is legal if the set of the two kinds is here.
ALLOWED_LINKS: set[frozenset[str]] = {
    frozenset({"vm", "network"}),
    frozenset({"network", "internet"}),
    frozenset({"vm", "loadbalancer"}),
    frozenset({"network", "loadbalancer"}),
    frozenset({"vm", "publicip"}),
}

InitPreset = Literal["none", "nginx", "docker", "postgres"]


def _cidr(value: str) -> str:
    try:
        net = ipaddress.ip_network(value, strict=True)
    except ValueError as exc:
        raise ValueError(f"not a valid CIDR: {value}") from exc
    if net.version != 4:
        raise ValueError("only IPv4 is supported")
    return str(net)


class PortRule(BaseModel):
    """One inbound rule, drawn as a chip on the machine. It becomes an
    ingress firewall rule plus a port forward."""

    protocol: Literal["tcp", "udp"] = "tcp"
    public_port: int = Field(ge=1, le=65535)
    private_port: int = Field(ge=1, le=65535)
    cidr: str = "0.0.0.0/0"

    _check_cidr = field_validator("cidr")(_cidr)


class BaseNode(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    name: str

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        if not NAME_RE.match(v):
            raise ValueError("name must be 2 to 31 lowercase letters, digits or hyphens, starting with a letter")
        return v


class VmNode(BaseNode):
    kind: Literal["vm"] = "vm"
    template: str | None = None
    service_offering: str | None = None
    disk_size_gb: int | None = Field(default=None, ge=1, le=2000)
    init: InitPreset = "none"
    ports: list[PortRule] = Field(default_factory=list)

    @field_validator("template", "service_offering")
    @classmethod
    def _label(cls, v: str | None) -> str | None:
        if v is not None and not LABEL_RE.match(v):
            raise ValueError("contains characters that are not allowed in an offering or template name")
        return v

    @model_validator(mode="after")
    def _unique_public_ports(self) -> VmNode:
        seen = {(p.protocol, p.public_port) for p in self.ports}
        if len(seen) != len(self.ports):
            raise ValueError(f"machine {self.name}: the same public port is opened twice")
        return self


class NetworkNode(BaseNode):
    kind: Literal["network"] = "network"
    cidr: str = "10.1.1.0/24"
    network_offering: str | None = None

    _check_cidr = field_validator("cidr")(_cidr)

    @field_validator("cidr")
    @classmethod
    def _size(cls, v: str) -> str:
        prefix = ipaddress.ip_network(v).prefixlen
        if not 16 <= prefix <= 28:
            raise ValueError("network prefix must be between /16 and /28")
        return v

    @field_validator("network_offering")
    @classmethod
    def _label(cls, v: str | None) -> str | None:
        if v is not None and not LABEL_RE.match(v):
            raise ValueError("contains characters that are not allowed in an offering name")
        return v


class InternetNode(BaseNode):
    """Singleton. Wiring a network to it gives that network an egress rule
    and makes it eligible for public addresses."""

    kind: Literal["internet"] = "internet"
    name: str = "internet"


class PublicIpNode(BaseNode):
    """A dedicated address mapped one to one onto a machine (static NAT)."""

    kind: Literal["publicip"] = "publicip"


class LoadBalancerNode(BaseNode):
    kind: Literal["loadbalancer"] = "loadbalancer"
    algorithm: Literal["roundrobin", "leastconn", "source"] = "roundrobin"
    public_port: int = Field(default=80, ge=1, le=65535)
    private_port: int = Field(default=80, ge=1, le=65535)


TopologyNode = Annotated[
    VmNode | NetworkNode | InternetNode | PublicIpNode | LoadBalancerNode,
    Field(discriminator="kind"),
]


class Edge(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    source: str
    target: str


class Topology(BaseModel):
    nodes: list[TopologyNode] = Field(max_length=200)
    edges: list[Edge] = Field(default_factory=list, max_length=600)

    # ---- lookups -------------------------------------------------------

    def by_id(self, node_id: str) -> TopologyNode:
        for n in self.nodes:
            if n.id == node_id:
                return n
        raise KeyError(node_id)

    def of_kind(self, kind: str) -> list:
        return [n for n in self.nodes if n.kind == kind]

    def neighbours(self, node_id: str, kind: str | None = None) -> list:
        out = []
        for e in self.edges:
            other = e.target if e.source == node_id else e.source if e.target == node_id else None
            if other is None:
                continue
            node = self.by_id(other)
            if kind is None or node.kind == kind:
                out.append(node)
        return out

    def is_public(self, network_id: str) -> bool:
        return bool(self.neighbours(network_id, "internet"))

    def networks_of(self, vm_id: str) -> list[NetworkNode]:
        """Networks of a machine, internet-facing one first.

        The first network becomes the primary NIC. Port forwards and load
        balancer rules target the primary address, so the public network has
        to be the primary one.
        """
        nets = self.neighbours(vm_id, "network")
        return sorted(nets, key=lambda n: (not self.is_public(n.id), n.name))

    def public_network_of(self, vm_id: str) -> NetworkNode | None:
        return next((n for n in self.networks_of(vm_id) if self.is_public(n.id)), None)

    def has_static_nat(self, vm_id: str) -> bool:
        return bool(self.neighbours(vm_id, "publicip"))

    def needs_shared_ip(self, network_id: str) -> bool:
        """True when something on this network is published through the
        network's shared public address: a port forward or a balancer."""
        if not self.is_public(network_id):
            return False
        if self.neighbours(network_id, "loadbalancer"):
            return True
        for vm in self.neighbours(network_id, "vm"):
            if vm.ports and not self.has_static_nat(vm.id):
                return True
        return False

    def counts(self) -> dict[str, int]:
        vms = self.of_kind("vm")
        return {
            "machines": len(vms),
            "networks": len(self.of_kind("network")),
            "public_ips": len(self.of_kind("publicip"))
            + sum(1 for n in self.of_kind("network") if self.needs_shared_ip(n.id)),
            "disk_gb": sum(v.disk_size_gb or 0 for v in vms),
        }

    # ---- whole-graph rules ---------------------------------------------

    @model_validator(mode="after")
    def _validate_graph(self) -> Topology:
        ids = [n.id for n in self.nodes]
        if len(set(ids)) != len(ids):
            raise ValueError("duplicate node id")
        names = [n.name for n in self.nodes]
        if len(set(names)) != len(names):
            dup = next(n for n in names if names.count(n) > 1)
            raise ValueError(f"two nodes are both called {dup}")
        if len(self.of_kind("internet")) > 1:
            raise ValueError("only one internet node is allowed")

        index = {n.id: n for n in self.nodes}
        seen: set[frozenset[str]] = set()
        for e in self.edges:
            if e.source not in index or e.target not in index:
                raise ValueError(f"link {e.id} points at a node that does not exist")
            if e.source == e.target:
                raise ValueError(f"link {e.id} connects a node to itself")
            pair = frozenset({e.source, e.target})
            if pair in seen:
                raise ValueError(f"{index[e.source].name} and {index[e.target].name} are linked twice")
            seen.add(pair)
            a, b = index[e.source].kind, index[e.target].kind
            if frozenset({a, b}) not in ALLOWED_LINKS:
                raise ValueError(f"cannot connect {a} to {b}")

        for vm in self.of_kind("vm"):
            self._check_vm(vm)
        for lb in self.of_kind("loadbalancer"):
            self._check_balancer(lb)
        for ip in self.of_kind("publicip"):
            if len(self.neighbours(ip.id, "vm")) != 1:
                raise ValueError(f"public address {ip.name} must be wired to exactly one machine")
        self._check_public_ports()
        return self

    def _check_vm(self, vm: VmNode) -> None:
        nets = self.neighbours(vm.id, "network")
        if not nets:
            raise ValueError(f"machine {vm.name} is not attached to a network")
        public = [n for n in nets if self.is_public(n.id)]
        if len(public) > 1:
            raise ValueError(f"machine {vm.name} is on two internet-facing networks; a machine gets one front door")
        if vm.ports and not public:
            raise ValueError(f"machine {vm.name} opens ports but none of its networks reach the internet")
        statics = self.neighbours(vm.id, "publicip")
        if len(statics) > 1:
            raise ValueError(f"machine {vm.name} has more than one public address")
        if statics and not public:
            raise ValueError(f"machine {vm.name} has a public address but none of its networks reach the internet")
        subnets = [ipaddress.ip_network(n.cidr) for n in nets]
        for i, a in enumerate(subnets):
            for b in subnets[i + 1 :]:
                if a.overlaps(b):
                    raise ValueError(f"machine {vm.name} is on two networks with overlapping ranges ({a} and {b})")

    def _check_balancer(self, lb: LoadBalancerNode) -> None:
        nets = self.neighbours(lb.id, "network")
        if len(nets) != 1:
            raise ValueError(f"balancer {lb.name} must be attached to exactly one network")
        net = nets[0]
        if not self.is_public(net.id):
            raise ValueError(f"balancer {lb.name} is on {net.name}, which does not reach the internet")
        members = self.neighbours(lb.id, "vm")
        if not members:
            raise ValueError(f"balancer {lb.name} has no machines behind it")
        for vm in members:
            if net.id not in {n.id for n in self.neighbours(vm.id, "network")}:
                raise ValueError(f"machine {vm.name} is behind {lb.name} but is not on {net.name}")

    def _check_public_ports(self) -> None:
        """Machines on one network share that network's public address, so
        their public ports share one namespace."""
        used: dict[tuple[str, str, int], str] = {}

        def claim(net_id: str, proto: str, port: int, owner: str) -> None:
            key = (net_id, proto, port)
            if key in used:
                raise ValueError(
                    f"{owner} and {used[key]} both publish {proto} port {port} on {self.by_id(net_id).name}"
                )
            used[key] = owner

        for vm in self.of_kind("vm"):
            net = self.public_network_of(vm.id)
            if net is None or self.has_static_nat(vm.id):
                continue
            for p in vm.ports:
                claim(net.id, p.protocol, p.public_port, vm.name)
        for lb in self.of_kind("loadbalancer"):
            net = self.neighbours(lb.id, "network")[0]
            claim(net.id, "tcp", lb.public_port, lb.name)


# ---- request bodies -------------------------------------------------------


class Position(BaseModel):
    x: float
    y: float


class ProjectWrite(BaseModel):
    name: str
    topology: Topology
    layout: dict[str, Position] = Field(default_factory=dict)
    ttl_hours: int | None = Field(default=None, ge=1, le=24 * 365)
    # Where the project lives. Omitted means the primary cloud.
    cloud_id: str | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        if not NAME_RE.match(v):
            raise ValueError(
                "project name must be 2 to 31 lowercase letters, digits or hyphens, starting with a letter"
            )
        return v


class ValidateRequest(BaseModel):
    topology: dict
    project_id: str | None = None


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class SshKeyRequest(BaseModel):
    public_key: str = Field(max_length=2000)

    @field_validator("public_key")
    @classmethod
    def _key(cls, v: str) -> str:
        v = v.strip()
        if v and not SSH_KEY_RE.match(v):
            raise ValueError(
                "that does not look like an OpenSSH public key (expected e.g. ssh-ed25519 AAAA... you@host)"
            )
        return v


class ExtendRequest(BaseModel):
    hours: int = Field(ge=1, le=24 * 30)
