"""Clouds a project can live on.

Each provider is described once here: the fields its connection form needs,
which of them are secrets, and whether the portal can deploy to it. The UI
renders its forms from this description, so adding a field is a one-place
change.

Apache CloudStack is the provider the generator, the pipeline and the
identity model are built for. Connections to OpenStack, Proxmox VE and AWS
can be saved now; their adapters ship in the next release, and the check
says so instead of pretending to connect.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import cloudstack
from .config import Settings, get_settings
from .models import Cloud, Project, iso, now
from .security import seal, unseal
from .terraform import Credentials

BUILTIN_ID = "primary"


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    # endpoint and region map to their own columns, setting to plain JSON,
    # secret to the sealed blob.
    kind: str
    required: bool = True
    placeholder: str = ""
    help: str = ""


@dataclass(frozen=True)
class Provider:
    id: str
    label: str
    summary: str
    deploys: bool
    region_label: str
    fields: list[Field] = field(default_factory=list)

    def public(self) -> dict:
        return asdict(self)


PROVIDERS: dict[str, Provider] = {
    p.id: p
    for p in (
        Provider(
            id="cloudstack",
            label="Apache CloudStack",
            summary="Isolated networks, machines, load balancers and static NAT, through Terraform and the API.",
            deploys=True,
            region_label="Zone",
            fields=[
                Field("endpoint", "API URL", "endpoint", placeholder="https://cloud.example.com/client/api"),
                Field("region", "Zone", "region", placeholder="zone1"),
                Field("api_key", "Admin API key", "secret"),
                Field("secret_key", "Admin secret key", "secret"),
                Field(
                    "domain_id",
                    "Domain ID",
                    "setting",
                    required=False,
                    help="Portal users get their own accounts in this domain. Empty means ROOT.",
                ),
                Field("template", "Default template", "setting", required=False, placeholder="ubuntu-22.04-cloudinit"),
                Field("service_offering", "Default size", "setting", required=False, placeholder="Small Instance"),
                Field(
                    "network_offering",
                    "Network offering",
                    "setting",
                    required=False,
                    placeholder="DefaultIsolatedNetworkOfferingWithSourceNatService",
                ),
                Field("disk_offering", "Disk offering", "setting", required=False, placeholder="Custom"),
            ],
        ),
        Provider(
            id="openstack",
            label="OpenStack",
            summary="Projects on any OpenStack cloud with Keystone v3, through Nova, Neutron and Cinder.",
            deploys=False,
            region_label="Region",
            fields=[
                Field("endpoint", "Identity URL", "endpoint", placeholder="https://keystone.example.com:5000/v3"),
                Field("region", "Region", "region", placeholder="RegionOne"),
                Field("project_name", "Project", "setting", placeholder="platform"),
                Field("user_domain", "User domain", "setting", placeholder="Default"),
                Field("username", "Username", "setting", placeholder="cloudstack-dc"),
                Field("password", "Password", "secret"),
            ],
        ),
        Provider(
            id="proxmox",
            label="Proxmox VE",
            summary="Virtual machines and bridges on a Proxmox VE cluster, through its API with a scoped token.",
            deploys=False,
            region_label="Node",
            fields=[
                Field("endpoint", "API URL", "endpoint", placeholder="https://pve.example.com:8006/api2/json"),
                Field("region", "Node", "region", placeholder="pve1"),
                Field("token_id", "API token ID", "setting", placeholder="portal@pve!cloudstack-dc"),
                Field("token_secret", "Token secret", "secret"),
                Field(
                    "verify_tls",
                    "Verify TLS certificate",
                    "setting",
                    required=False,
                    placeholder="true",
                    help="Set to false only for a self-signed certificate on a private network.",
                ),
            ],
        ),
        Provider(
            id="aws",
            label="Amazon Web Services",
            summary="VPCs, subnets, EC2 instances and Elastic IPs in one AWS region.",
            deploys=False,
            region_label="Region",
            fields=[
                Field("region", "Region", "region", placeholder="eu-central-1"),
                Field("access_key_id", "Access key ID", "secret"),
                Field("secret_access_key", "Secret access key", "secret"),
                Field(
                    "role_arn",
                    "Role to assume",
                    "setting",
                    required=False,
                    placeholder="arn:aws:iam::123456789012:role/cloudstack-dc",
                    help="Optional. The portal assumes this role for every deploy.",
                ),
            ],
        ),
    )
}


class CloudInputError(ValueError):
    pass


@dataclass
class Connection:
    """A connection as typed into the form, split by where each value goes."""

    provider: str
    endpoint: str
    region: str
    settings: dict[str, str]
    secrets: dict[str, str]


def parse(provider_id: str, values: dict[str, str]) -> Connection:
    provider = PROVIDERS.get(provider_id)
    if provider is None:
        raise CloudInputError(f"unknown provider {provider_id}")
    known = {f.key for f in provider.fields}
    unknown = sorted(set(values) - known)
    if unknown:
        raise CloudInputError(f"{provider.label} has no field called {', '.join(unknown)}")
    conn = Connection(provider_id, "", "", {}, {})
    for f in provider.fields:
        value = (values.get(f.key) or "").strip()
        if f.required and not value:
            raise CloudInputError(f"{f.label} is required")
        if f.kind == "endpoint":
            if not value.startswith(("https://", "http://")):
                raise CloudInputError(f"{f.label} must start with https:// or http://")
            conn.endpoint = value.rstrip("/")
        elif f.kind == "region":
            conn.region = value
        elif f.kind == "secret":
            conn.secrets[f.key] = value
        elif value:
            conn.settings[f.key] = value
    return conn


# ---- the primary cloud --------------------------------------------------


def sync_builtin(db: Session, s: Settings | None = None) -> Cloud:
    """Mirror the cloud from the environment into the table. Its keys stay
    in the environment and are never copied into the database."""
    s = s or get_settings()
    cloud = db.get(Cloud, BUILTIN_ID)
    if cloud is None:
        cloud = Cloud(id=BUILTIN_ID, provider="cloudstack", builtin=True, created_by="system")
        db.add(cloud)
    taken = db.scalars(select(Cloud).where(Cloud.name == s.primary_cloud_name, Cloud.id != BUILTIN_ID)).first()
    cloud.name = s.primary_cloud_name if taken is None else f"{s.primary_cloud_name} (server)"
    cloud.endpoint = s.cloudstack_api_url
    cloud.region = s.zone
    cloud.settings = {
        "domain_id": s.cloudstack_domain_id,
        "template": s.template,
        "service_offering": s.service_offering,
        "network_offering": s.network_offering,
        "disk_offering": s.disk_offering,
    }
    db.commit()
    return cloud


def get(db: Session, cloud_id: str | None) -> Cloud | None:
    return db.get(Cloud, cloud_id or BUILTIN_ID)


def for_project(db: Session, project: Project) -> Cloud:
    cloud = get(db, project.cloud_id)
    return cloud if cloud is not None else sync_builtin(db)


# ---- what a cloud means for the rest of the portal ----------------------


def secrets(cloud: Cloud) -> dict[str, str]:
    if cloud.builtin:
        s = get_settings()
        return {"api_key": s.cloudstack_api_key, "secret_key": s.cloudstack_secret_key}
    return json.loads(unseal(cloud.secrets_enc)) if cloud.secrets_enc else {}


def settings_for(cloud: Cloud | None) -> Settings:
    """The server settings, with this cloud's endpoint, zone and offerings
    in place of the primary ones. Everything downstream that takes Settings
    (generator context, CloudStack client) then works on this cloud."""
    s = get_settings()
    if cloud is None or cloud.builtin:
        return s
    keys = secrets(cloud)
    extra = cloud.settings or {}
    return s.model_copy(
        update={
            "cloudstack_api_url": cloud.endpoint,
            "cloudstack_api_key": keys.get("api_key", ""),
            "cloudstack_secret_key": keys.get("secret_key", ""),
            "cloudstack_domain_id": extra.get("domain_id", ""),
            "zone": cloud.region,
            "template": extra.get("template") or s.template,
            "service_offering": extra.get("service_offering") or s.service_offering,
            "network_offering": extra.get("network_offering") or s.network_offering,
            "disk_offering": extra.get("disk_offering") or s.disk_offering,
        }
    )


def admin_credentials(cloud: Cloud | None) -> Credentials:
    s = settings_for(cloud)
    return Credentials(s.cloudstack_api_url, s.cloudstack_api_key, s.cloudstack_secret_key)


def next_release(provider: Provider) -> str:
    return f"The {provider.label} adapter ships in the next release."


# ---- checking a connection ----------------------------------------------


@dataclass
class CheckResult:
    # ok is None when the provider cannot be checked yet.
    ok: bool | None
    message: str
    zones: list[str] = field(default_factory=list)

    @property
    def state(self) -> str:
        return {True: "connected", False: "failed", None: "next_release"}[self.ok]

    def as_dict(self) -> dict:
        return {"ok": self.ok, "state": self.state, "message": self.message, "zones": self.zones}


def check(conn: Connection, saving: bool = False) -> CheckResult:
    provider = PROVIDERS[conn.provider]
    if not provider.deploys:
        then = "Saved; projects can go here once it ships." if saving else "The connection can be saved now."
        return CheckResult(None, f"{next_release(provider)} {then}")
    creds = Credentials(conn.endpoint, conn.secrets.get("api_key", ""), conn.secrets.get("secret_key", ""))
    try:
        zones = cloudstack.build(creds, get_settings()).list_zones()
    except cloudstack.CloudStackError as exc:
        return CheckResult(False, f"Could not connect: {exc}")
    if conn.region not in zones:
        listed = ", ".join(zones) if zones else "none"
        return CheckResult(False, f"Connected, but there is no zone called {conn.region}. Zones here: {listed}", zones)
    return CheckResult(True, f"Connected. Zone {conn.region} is available.", zones)


def connection_of(cloud: Cloud) -> Connection:
    return Connection(cloud.provider, cloud.endpoint, cloud.region, dict(cloud.settings or {}), secrets(cloud))


def record_check(cloud: Cloud, result: CheckResult) -> None:
    cloud.check_ok = result.ok
    cloud.check_message = result.message
    cloud.checked_at = now()


def seal_secrets(values: dict[str, str]) -> str:
    return seal(json.dumps(values)) if values else ""


# ---- presentation -------------------------------------------------------


def public(cloud: Cloud, projects: int = 0) -> dict:
    """Everything the UI shows. Secrets are reported as set or not, never
    sent back."""
    provider = PROVIDERS.get(cloud.provider)
    keys = secrets(cloud) if (cloud.builtin or cloud.secrets_enc) else {}
    return {
        "id": cloud.id,
        "name": cloud.name,
        "provider": cloud.provider,
        "provider_label": provider.label if provider else cloud.provider,
        "endpoint": cloud.endpoint,
        "region": cloud.region,
        "region_label": provider.region_label if provider else "Region",
        "settings": cloud.settings or {},
        "secrets_set": sorted(k for k, v in keys.items() if v),
        "builtin": cloud.builtin,
        "deployable": bool(provider and provider.deploys),
        "created_by": cloud.created_by,
        "created_at": iso(cloud.created_at),
        "check": {
            "ok": cloud.check_ok,
            "state": "untested"
            if cloud.checked_at is None
            else {True: "connected", False: "failed", None: "next_release"}[cloud.check_ok],
            "message": cloud.check_message,
            "at": iso(cloud.checked_at),
        },
        "projects": projects,
    }


def summary(cloud: Cloud) -> dict:
    """The short form for anyone choosing where a project goes."""
    provider = PROVIDERS.get(cloud.provider)
    return {
        "id": cloud.id,
        "name": cloud.name,
        "provider": cloud.provider,
        "provider_label": provider.label if provider else cloud.provider,
        "region": cloud.region,
        "deployable": bool(provider and provider.deploys),
        "builtin": cloud.builtin,
    }
