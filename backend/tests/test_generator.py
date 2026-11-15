import re

import pytest

from app.generator import RenderContext, q, render, static_nat_plan, tf_id
from app.schema import Topology
from app.terraform import parse_resources
from conftest import SSH_KEY, topology


def ctx(**kw) -> RenderContext:
    base = dict(
        project="demo",
        zone="zone1",
        template="ubuntu-22.04",
        service_offering="Small Instance",
        network_offering="IsolatedWithSourceNat",
        disk_offering="Custom",
    )
    return RenderContext(**{**base, **kw})


def hcl(name="two-tier", **kw) -> str:
    return render(Topology.model_validate(topology(name)), ctx(**kw))


def test_two_tier_resources():
    assert sorted(parse_resources(hcl())) == [
        "cloudstack_disk.db_data",
        "cloudstack_egress_firewall.frontend",
        "cloudstack_firewall.web",
        "cloudstack_instance.db",
        "cloudstack_instance.web",
        "cloudstack_ipaddress.frontend",
        "cloudstack_network.backend",
        "cloudstack_network.frontend",
        "cloudstack_nic.web_backend",
        "cloudstack_port_forward.web",
    ]


def test_only_internet_facing_networks_get_egress_and_an_address():
    out = hcl()
    assert 'resource "cloudstack_egress_firewall" "frontend"' in out
    assert 'resource "cloudstack_egress_firewall" "backend"' not in out
    assert 'resource "cloudstack_ipaddress" "backend"' not in out


def test_primary_nic_is_the_public_network_and_the_rest_are_nic_resources():
    res = parse_resources(hcl())
    assert res["cloudstack_instance.web"]["attrs"]["network_id"] == "cloudstack_network.frontend.id"
    assert res["cloudstack_nic.web_backend"]["attrs"]["network_id"] == "cloudstack_network.backend.id"


def test_every_port_forward_has_a_matching_firewall_rule():
    """A forward without an ingress rule is accepted and then drops traffic."""
    for name in ("single-web", "two-tier", "load-balanced"):
        res = parse_resources(hcl(name))
        forwards = {a.split(".")[1] for a in res if a.startswith("cloudstack_port_forward.")}
        firewalls = {a.split(".")[1] for a in res if a.startswith("cloudstack_firewall.")}
        assert forwards and forwards <= firewalls


def test_firewall_and_forward_use_the_same_address_and_ports():
    out = hcl("single-web")
    fw = re.search(r'resource "cloudstack_firewall" "web" \{(.*?)^\}', out, re.S | re.M).group(1)
    pf = re.search(r'resource "cloudstack_port_forward" "web" \{(.*?)^\}', out, re.S | re.M).group(1)
    assert "cloudstack_ipaddress.frontend.id" in fw and "cloudstack_ipaddress.frontend.id" in pf
    assert (
        set(re.findall(r'ports     = \["(\d+)"\]', fw))
        == set(re.findall(r"public_port        = (\d+)", pf))
        == {"8080", "2222"}
    )


def test_disk_uses_the_attribute_names_the_provider_actually_has():
    """Regression: the first version rendered disk_offering_id and zone_id,
    which `terraform validate` rejects for cloudstack_disk."""
    attrs = parse_resources(hcl())["cloudstack_disk.db_data"]["attrs"]
    assert {"name", "attach", "disk_offering", "size", "virtual_machine_id", "zone"} == set(attrs)


def test_balancer_rule_and_members():
    res = parse_resources(hcl("load-balanced"))
    lb = res["cloudstack_loadbalancer_rule.lb"]["attrs"]
    assert lb["member_ids"] == "[cloudstack_instance.web_1.id, cloudstack_instance.web_2.id]"
    assert lb["ip_address_id"] == "cloudstack_ipaddress.frontend.id"
    assert "cloudstack_firewall.lb_lb" in res


def test_static_nat_machine_is_left_to_the_api():
    topo = Topology.model_validate(topology("static-nat"))
    res = parse_resources(render(topo, ctx()))
    assert not any(
        a.startswith(
            ("cloudstack_port_forward", "cloudstack_firewall", "cloudstack_ipaddress", "cloudstack_static_nat")
        )
        for a in res
    )
    plan = static_nat_plan(topo, ctx())
    assert plan == [
        {
            "name": "gateway-ip",
            "machine": "gateway",
            "network": "dmz",
            "rules": [
                {"protocol": "tcp", "port": 22, "cidr": "10.0.0.0/8"},
                {"protocol": "tcp", "port": 443, "cidr": "0.0.0.0/0"},
            ],
        }
    ]


def test_ssh_key_becomes_a_keypair_on_every_machine():
    without = hcl()
    assert "cloudstack_ssh_keypair" not in without and "keypair" not in without
    res = parse_resources(hcl(ssh_public_key=SSH_KEY))
    assert res["cloudstack_ssh_keypair.owner"]["attrs"]["public_key"] == f'"{SSH_KEY}"'
    for address, r in res.items():
        if address.startswith("cloudstack_instance."):
            assert r["attrs"]["keypair"] == "cloudstack_ssh_keypair.owner.name"


def test_init_preset_becomes_cloud_init():
    out = hcl("single-web")
    assert "user_data        = <<-EOT" in out and "#cloud-config" in out and "- nginx" in out
    assert "user_data" not in re.search(r'resource "cloudstack_instance" "db" \{(.*?)^\}', hcl(), re.S | re.M).group(1)


def test_policy_can_narrow_every_ingress_rule():
    out = hcl("load-balanced", restrict_ingress_to="10.200.240.0/22")
    cidrs = set(re.findall(r'resource "cloudstack_firewall".*?cidr_list = \["([^"]+)"\]', out, re.S))
    assert set(re.findall(r'cidr_list = \["([^"]+)"\]', out)) - {"10.1.1.0/24"} == {"10.200.240.0/22"}
    assert cidrs


def test_credentials_are_never_rendered():
    out = hcl(ssh_public_key=SSH_KEY)
    provider = re.search(r'provider "cloudstack" \{(.*?)\}', out, re.S).group(1)
    assert not re.search(r"^\s*(api_url|api_key|secret_key)\s*=", provider, re.M)


@pytest.mark.parametrize(
    "hostile",
    [
        'Small" }\nresource "null_resource" "pwn" {',
        '${file("/etc/passwd")}',
        "%{ for x in [] }",
        'a\\" b',
    ],
)
def test_hostile_strings_stay_inside_their_quotes(hostile):
    """The schema refuses these, so this exercises the escaper directly: it
    is the second lock on the same door."""
    literal = q(hostile)
    assert literal.startswith('"') and literal.endswith('"')
    inner = literal[1:-1]
    assert "\n" not in inner
    assert not re.search(r'(?<!\\)(\\\\)*"', inner), "an unescaped quote would close the string"
    assert not re.search(r"(?<!\$)\$\{", inner) and not re.search(r"(?<!%)%\{", inner)


def test_schema_refuses_hostile_offering_names_before_they_reach_the_generator():
    from pydantic import ValidationError

    raw = topology("single-web")
    raw["nodes"][2]["service_offering"] = 'Small" }'
    with pytest.raises(ValidationError):
        Topology.model_validate(raw)


def test_tf_id():
    assert tf_id("web-01") == "web_01"
