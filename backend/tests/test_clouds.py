"""Connecting clouds: who may, what is stored, what a check says, and that a
project really runs on the cloud it was created on."""

from __future__ import annotations

from sqlalchemy import select, text

from app import db
from app.models import Cloud, CloudAccount, User
from app.security import hash_password
from conftest import Api, drain, topology

STACK = {
    "endpoint": "https://cloud.example.com/client/api",
    "region": "zone2",
    "api_key": "SECONDKEY-do-not-leak",
    "secret_key": "SECONDSECRET-do-not-leak",
    "template": "debian-12-cloudinit",
}
AWS = {"region": "eu-central-1", "access_key_id": "AKIAEXAMPLE", "secret_access_key": "AWSSECRET-do-not-leak"}


def connect(admin: Api, name="second", provider="cloudstack", values=None):
    return admin.post("/clouds", json={"name": name, "provider": provider, "values": values or STACK})


def test_only_admins_see_or_connect_clouds(alice, carol):
    assert alice.get("/clouds").status_code == 403
    assert connect(alice).status_code == 403
    assert carol.get("/clouds").status_code == 200


def test_the_primary_cloud_comes_from_the_environment(carol):
    [primary] = carol.get("/clouds").json()
    assert primary["builtin"] and primary["provider"] == "cloudstack"
    assert primary["name"] == "Primary" and primary["region"] == "zone1"
    # Its keys are reported as set, never sent back.
    assert primary["secrets_set"] == ["api_key", "secret_key"]
    assert "ADMIN" not in str(primary)
    assert carol.delete(f"/clouds/{primary['id']}").status_code == 409


def test_providers_describe_their_own_forms(carol):
    providers = {p["id"]: p for p in carol.get("/clouds/providers").json()}
    assert set(providers) == {"cloudstack", "openstack", "proxmox", "aws"}
    assert providers["cloudstack"]["deploys"] is True
    secret_fields = {f["key"] for f in providers["aws"]["fields"] if f["kind"] == "secret"}
    assert secret_fields == {"access_key_id", "secret_access_key"}


def test_a_cloudstack_connection_is_checked_before_saving(carol):
    ok = carol.post("/clouds/test", json={"provider": "cloudstack", "values": STACK}).json()
    assert ok["ok"] is True and ok["state"] == "connected" and "zone2" in ok["zones"]

    wrong_zone = carol.post("/clouds/test", json={"provider": "cloudstack", "values": {**STACK, "region": "mars"}})
    assert wrong_zone.json()["ok"] is False
    assert "no zone called mars" in wrong_zone.json()["message"]

    bad_key = carol.post("/clouds/test", json={"provider": "cloudstack", "values": {**STACK, "api_key": "bad-key"}})
    assert bad_key.json()["state"] == "failed" and "Could not connect" in bad_key.json()["message"]
    # A check stores nothing.
    assert len(carol.get("/clouds").json()) == 1


def test_missing_and_unknown_fields_are_refused_in_words(carol):
    missing = carol.post("/clouds/test", json={"provider": "cloudstack", "values": {**STACK, "api_key": ""}})
    assert missing.status_code == 422 and missing.json()["detail"] == "Admin API key is required"
    odd = carol.post("/clouds/test", json={"provider": "aws", "values": {**AWS, "zone": "x"}})
    assert odd.status_code == 422 and "no field called zone" in odd.json()["detail"]
    scheme = carol.post("/clouds/test", json={"provider": "cloudstack", "values": {**STACK, "endpoint": "cloud:8080"}})
    assert scheme.status_code == 422 and "https://" in scheme.json()["detail"]


def test_other_providers_are_saved_and_say_when_they_arrive(carol, alice):
    check = carol.post("/clouds/test", json={"provider": "aws", "values": AWS}).json()
    assert check["ok"] is None and check["state"] == "next_release"
    assert "Amazon Web Services adapter ships in the next release" in check["message"]

    saved = connect(carol, "aws-prod", "aws", AWS)
    assert saved.status_code == 201
    cloud = saved.json()
    assert cloud["deployable"] is False and cloud["check"]["state"] == "next_release"

    # It is listed for people choosing a cloud, marked as not deployable...
    listed = {c["name"]: c for c in alice.get("/catalog").json()["clouds"]}
    assert listed["aws-prod"]["deployable"] is False
    # ...and a project cannot be put on it.
    r = alice.submit("on-aws", cloud_id=cloud["id"])
    assert r.status_code == 422 and "next release" in r.json()["detail"]


def test_secrets_are_sealed_at_rest_and_never_returned(carol):
    cloud = connect(carol).json()
    assert cloud["secrets_set"] == ["api_key", "secret_key"]
    assert "SECOND" not in str(cloud) and "SECOND" not in str(carol.get("/clouds").json())
    with db.session() as s:
        row = s.get(Cloud, cloud["id"])
        assert "SECOND" not in row.secrets_enc and row.secrets_enc
        assert row.settings == {"template": "debian-12-cloudinit"}


def test_a_project_runs_on_the_cloud_it_was_created_on(carol, alice):
    cloud = connect(carol).json()
    project = alice.deploy("elsewhere", cloud_id=cloud["id"])
    assert project["cloud"]["name"] == "second"

    # Generated with that cloud's zone and template, not the primary's.
    hcl = alice.get(f"/projects/{project['id']}/terraform").json()["main.tf"]
    assert '"zone2"' in hcl and "debian-12-cloudinit" in hcl

    # alice got her own account on that cloud, separate from the primary.
    with db.session() as s:
        account = s.scalars(select(CloudAccount).where(CloudAccount.username == "alice")).one()
        assert account.cloud_id == cloud["id"] and account.api_key

    # The keys of that cloud never reach a stored log line.
    with db.session() as s:
        logged = " ".join(row[0] for row in s.execute(text("SELECT text FROM log_lines")))
        assert "SECOND" not in logged

    # It cannot be moved, and the cloud cannot be removed while it runs.
    moved = alice.put(
        f"/projects/{project['id']}", json={"name": "elsewhere", "topology": topology(), "cloud_id": "primary"}
    )
    assert moved.status_code == 409
    assert carol.delete(f"/clouds/{cloud['id']}").status_code == 409

    alice.delete(f"/projects/{project['id']}")
    drain()
    assert carol.delete(f"/clouds/{cloud['id']}").json() == {"removed": "second"}


def test_projects_without_a_cloud_land_on_the_primary(alice):
    project = alice.deploy("plain")
    assert project["cloud"]["id"] == "primary" and project["cloud"]["builtin"]


def test_cloud_names_are_unique(carol):
    assert connect(carol).status_code == 201
    assert connect(carol).status_code == 409


def test_connecting_and_removing_is_audited(carol):
    cloud = connect(
        carol,
        "audited",
        "proxmox",
        {
            "endpoint": "https://pve.example.com:8006/api2/json",
            "region": "pve1",
            "token_id": "portal@pve!dc",
            "token_secret": "PVESECRET-do-not-leak",
        },
    ).json()
    carol.post(f"/clouds/{cloud['id']}/test")
    carol.delete(f"/clouds/{cloud['id']}")
    events = [e for e in carol.get("/audit").json() if e["action"].startswith("cloud.")]
    assert [e["action"] for e in events] == ["cloud.removed", "cloud.checked", "cloud.connected"]
    assert "PVESECRET" not in str(events)


def test_old_databases_get_the_new_roles_and_column(client):
    """A database from before 2.1: roles student/instructor and no cloud_id."""
    with db.session() as s:
        s.add(User(username="legacy", role="student", password_hash=hash_password("legacy")))
    with db.engine().begin() as conn:
        conn.execute(text("ALTER TABLE projects DROP COLUMN cloud_id"))
    db.upgrade()
    with db.session() as s:
        assert s.scalars(select(User).where(User.username == "legacy")).one().role == "member"
    with db.engine().begin() as conn:
        columns = {row[1] for row in conn.execute(text("PRAGMA table_info(projects)"))}
    assert "cloud_id" in columns
