import copy

import pytest

from app import policy
from app.schema import Topology
from conftest import topology


def rules(findings, severity=None):
    return {f.rule for f in findings if severity is None or f.severity == severity}


def check(raw, **kw):
    return policy.evaluate(Topology.model_validate(raw), **kw)


def test_starter_templates_pass_the_shipped_policy():
    for name in ("single-web", "two-tier", "load-balanced", "static-nat"):
        assert not policy.denied(check(topology(name))), name


def test_ssh_open_to_the_world_is_denied_and_the_message_says_what_to_do():
    raw = topology("single-web")
    raw["nodes"][2]["ports"][1]["cidr"] = "0.0.0.0/0"
    blocked = policy.denied(check(raw))
    assert [f.rule for f in blocked] == ["exposure.admin_ports_open_to_world"]
    assert blocked[0].node_id == "web" and "/32" in blocked[0].message


def test_narrowing_ingress_in_policy_makes_world_open_ssh_moot():
    raw = topology("single-web")
    raw["nodes"][2]["ports"][1]["cidr"] = "0.0.0.0/0"
    p = copy.deepcopy(policy.load())
    p["exposure"]["restrict_ingress_to"] = "10.200.240.0/22"
    assert not policy.denied(check(raw, policy=p))


def test_publishing_a_datastore_port_is_denied_even_with_a_narrow_source():
    raw = topology("single-web")
    raw["nodes"][2]["ports"].append(
        {"protocol": "tcp", "public_port": 15432, "private_port": 5432, "cidr": "10.0.0.0/8"}
    )
    assert "exposure.database_ports_public" in rules(check(raw), "deny")


def test_per_project_limits():
    raw = topology("single-web")
    for i in range(6):
        raw["nodes"].append({"kind": "vm", "id": f"x{i}", "name": f"extra-{i}"})
        raw["edges"].append({"id": f"x{i}", "source": f"x{i}", "target": "net"})
    assert "limits.max_machines" in rules(check(raw, role="admin"), "deny")

    raw = topology("two-tier")
    raw["nodes"][4]["disk_size_gb"] = 500
    assert "limits.max_disk_gb_per_machine" in rules(check(raw), "deny")


def test_offering_allow_list_and_private_ranges():
    raw = topology("single-web")
    raw["nodes"][2]["service_offering"] = "Huge Instance"
    raw["nodes"][1]["cidr"] = "8.8.8.0/24"
    assert {"allowed.service_offerings", "allowed.network_supernets"} <= rules(check(raw), "deny")


def test_quota_counts_what_the_user_already_holds():
    raw = topology("two-tier")
    assert not policy.denied(check(raw, usage_elsewhere={"machines": 4}))
    blocked = policy.denied(check(raw, usage_elsewhere={"machines": 5}))
    assert [f.rule for f in blocked] == ["quotas.machines"]
    assert "5 already in your other projects" in blocked[0].message
    assert not policy.denied(check(raw, role="admin", usage_elsewhere={"machines": 5}))


def test_lifetime_ceiling():
    assert "ttl.max_hours" in rules(check(topology(), ttl_hours=1000), "deny")
    assert not policy.denied(check(topology(), ttl_hours=168))


def test_warnings_do_not_block():
    raw = topology("two-tier")
    raw["nodes"][4]["init"] = "postgres"
    raw["nodes"].append({"kind": "network", "id": "spare", "name": "spare", "cidr": "10.7.0.0/24"})
    findings = check(raw, has_ssh_key=False)
    assert rules(findings, "warn") == {"hygiene.no_ssh_key", "hygiene.empty_network", "hygiene.init_needs_egress"}
    assert not policy.denied(findings)


def test_policy_file_is_reloaded_when_it_changes(tmp_path, monkeypatch):
    from app.config import get_settings

    path = tmp_path / "policy.yaml"
    path.write_text("limits: {max_machines: 1}\n")
    monkeypatch.setenv("POLICY_FILE", str(path))
    get_settings.cache_clear()
    assert "limits.max_machines" in rules(check(topology()))

    path.write_text("limits: {max_machines: 9}\n")
    import os

    os.utime(path, (path.stat().st_atime + 5, path.stat().st_mtime + 5))
    assert "limits.max_machines" not in rules(check(topology()))


@pytest.mark.parametrize(
    "role,expected",
    # student and instructor are the names before 2.1, kept for old policy files and databases
    [("member", 6), ("admin", 30), ("student", 6), ("instructor", 30), ("unknown-role", 6)],
)
def test_quota_by_role(role, expected):
    assert policy.quota_for(role)["machines"] == expected
