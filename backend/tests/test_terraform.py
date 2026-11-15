"""The simulator's plan semantics, and the real binary where one is available.

The real-binary tests run when DC_TERRAFORM_BIN points at terraform or tofu
with the CloudStack provider installable. They never contact a cluster: a
plan for brand new resources needs no API call.
"""

import asyncio
import json
import os
import shutil
import subprocess

import pytest

from app.config import Settings
from app.generator import RenderContext, q, render
from app.schema import Topology
from app.terraform import Credentials, FakeTerraform, RealTerraform, TerraformError, sha256_file, summarise_show_json
from conftest import SSH_KEY, topology

CREDS = Credentials("http://127.0.0.1:9/client/api", "dummy", "dummy")
CTX = RenderContext(
    "demo", "zone1", "ubuntu-22.04", "Small Instance", "IsolatedWithSourceNat", "Custom", ssh_public_key=SSH_KEY
)
REAL_BIN = os.environ.get("DC_TERRAFORM_BIN", "")
needs_binary = pytest.mark.skipif(
    not (REAL_BIN and shutil.which(REAL_BIN)), reason="set DC_TERRAFORM_BIN to run against a real binary"
)


def write(ws, raw):
    (ws / "topology.json").write_text(json.dumps(raw))
    (ws / "main.tf").write_text(render(Topology.model_validate(raw), CTX))


def run(coro):
    return asyncio.run(coro)


async def quiet(_line):
    pass


@pytest.fixture
def fake():
    return FakeTerraform(Settings(dry_run_delay=0))


def actions(plan):
    return {c.address: c.action for c in plan.changes}


def test_first_plan_creates_everything_and_apply_makes_the_next_plan_empty(tmp_path, fake):
    write(tmp_path, topology())
    plan = run(fake.plan(str(tmp_path), CREDS, quiet))
    assert set(actions(plan).values()) == {"create"} and len(plan.changes) == 11
    run(fake.apply(str(tmp_path), CREDS, quiet))
    assert run(fake.plan(str(tmp_path), CREDS, quiet)).changes == []


def test_edits_are_classified_like_the_real_provider_would(tmp_path, fake):
    raw = topology()
    write(tmp_path, raw)
    run(fake.plan(str(tmp_path), CREDS, quiet))
    run(fake.apply(str(tmp_path), CREDS, quiet))

    web = next(n for n in raw["nodes"] if n["name"] == "web")
    web["template"] = "debian-12"  # ForceNew on cloudstack_instance
    web["ports"].append({"protocol": "tcp", "public_port": 8443, "private_port": 443, "cidr": "0.0.0.0/0"})
    raw["nodes"] = [n for n in raw["nodes"] if n["name"] != "db"]
    raw["edges"] = [e for e in raw["edges"] if "db" not in (e["source"], e["target"])]
    write(tmp_path, raw)

    got = actions(run(fake.plan(str(tmp_path), CREDS, quiet)))
    assert got == {
        "cloudstack_instance.web": "replace",
        "cloudstack_firewall.web": "update",
        "cloudstack_port_forward.web": "update",
        "cloudstack_instance.db": "delete",
        "cloudstack_disk.db_data": "delete",
    }


def test_destroy_plan_lists_everything_in_state(tmp_path, fake):
    write(tmp_path, topology())
    run(fake.plan(str(tmp_path), CREDS, quiet))
    run(fake.apply(str(tmp_path), CREDS, quiet))
    plan = run(fake.plan(str(tmp_path), CREDS, quiet, destroy=True))
    assert set(actions(plan).values()) == {"delete"} and len(plan.changes) == 11


def test_plan_hash_changes_when_the_plan_does(tmp_path, fake):
    write(tmp_path, topology())
    first = run(fake.plan(str(tmp_path), CREDS, quiet))
    assert first.sha256 == sha256_file(tmp_path / "tfplan")
    write(tmp_path, topology("single-web"))
    assert run(fake.plan(str(tmp_path), CREDS, quiet)).sha256 != first.sha256


def test_failed_apply_keeps_what_was_created(tmp_path):
    fake = FakeTerraform(Settings(dry_run_delay=0, dry_run_fail_at="apply"))
    write(tmp_path, topology())
    run(fake.plan(str(tmp_path), CREDS, quiet))
    with pytest.raises(TerraformError):
        run(fake.apply(str(tmp_path), CREDS, quiet))
    state = json.loads((tmp_path / "fake.tfstate.json").read_text())
    assert 0 < len(state) < 11, "a partial apply leaves partial state, like the real thing"


def test_show_json_is_reduced_to_one_action_per_resource():
    doc = {
        "resource_changes": [
            {"address": "a.x", "change": {"actions": ["create"]}},
            {"address": "a.y", "change": {"actions": ["delete", "create"]}},
            {"address": "a.z", "change": {"actions": ["no-op"]}},
            {"address": "a.w", "change": {"actions": ["update"]}},
            {"address": "data.q", "change": {"actions": ["read"]}},
        ]
    }
    assert [(c.address, c.action) for c in summarise_show_json(doc)] == [
        ("a.x", "create"),
        ("a.y", "replace"),
        ("a.w", "update"),
    ]


# ---- against a real terraform / tofu binary ---------------------------------


@needs_binary
@pytest.mark.parametrize("name", ["single-web", "two-tier", "load-balanced", "static-nat"])
def test_real_plan_of_every_template(tmp_path, name):
    """init, validate against the real provider schema, plan, show -json,
    hash. Everything short of touching a cluster."""
    raw = topology(name)
    write(tmp_path, raw)
    tf = RealTerraform(Settings(terraform_bin=REAL_BIN))
    lines = []

    async def log(line):
        lines.append(line)

    plan = run(tf.plan(str(tmp_path), CREDS, log))
    assert "Success! The configuration is valid." in "\n".join(lines)
    assert plan.sha256 == sha256_file(tmp_path / "tfplan")
    planned = {c.address for c in plan.changes}
    expected = set(__import__("app.terraform", fromlist=["x"]).parse_resources((tmp_path / "main.tf").read_text()))
    assert planned == expected and {c.action for c in plan.changes} == {"create"}


@needs_binary
def test_real_validate_rejects_what_the_schema_does_not_have(tmp_path):
    write(tmp_path, topology())
    hcl = (tmp_path / "main.tf").read_text().replace("  disk_offering      =", "  disk_offering_id   =")
    (tmp_path / "main.tf").write_text(hcl)
    lines = []

    async def log(line):
        lines.append(line)

    with pytest.raises(TerraformError, match="validate"):
        run(RealTerraform(Settings(terraform_bin=REAL_BIN)).plan(str(tmp_path), CREDS, log))
    assert "disk_offering_id" in "\n".join(lines)


@needs_binary
@pytest.mark.parametrize(
    "hostile",
    ['Small" }\nresource "null" "x" {', '${file("/etc/passwd")}', "%{ if true }x%{ endif }", 'back\\slash "quote"'],
)
def test_escaper_round_trips_through_a_real_parser(tmp_path, hostile):
    """Whatever goes into q() must come back out of Terraform as the same
    string, not as syntax."""
    (tmp_path / "main.tf").write_text(f'output "v" {{\n  value = {q(hostile)}\n}}\n')
    env = {**os.environ, "TF_IN_AUTOMATION": "1"}
    for args in (["init", "-input=false"], ["apply", "-auto-approve", "-input=false"]):
        done = subprocess.run([REAL_BIN, *args], cwd=tmp_path, env=env, capture_output=True, text=True)
        assert done.returncode == 0, done.stdout + done.stderr
    out = subprocess.run([REAL_BIN, "output", "-json"], cwd=tmp_path, env=env, capture_output=True, text=True)
    assert json.loads(out.stdout)["v"]["value"] == hostile
