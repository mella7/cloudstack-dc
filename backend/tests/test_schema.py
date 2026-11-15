import pytest
from pydantic import ValidationError

from app.schema import ProjectWrite, SshKeyRequest, Topology
from conftest import SSH_KEY, topology


def net(id, name, cidr="10.1.1.0/24"):
    return {"kind": "network", "id": id, "name": name, "cidr": cidr}


def vm(id, name, **kw):
    return {"kind": "vm", "id": id, "name": name, **kw}


INET = {"kind": "internet", "id": "inet", "name": "internet"}


def build(nodes, links):
    return {"nodes": nodes, "edges": [{"id": f"e{i}", "source": a, "target": b} for i, (a, b) in enumerate(links)]}


def port(public, private=80, proto="tcp"):
    return {"protocol": proto, "public_port": public, "private_port": private}


def test_every_starter_template_is_valid():
    for name in ("single-web", "two-tier", "load-balanced", "static-nat"):
        assert Topology.model_validate(topology(name))


def test_public_network_becomes_the_primary_nic():
    topo = Topology.model_validate(topology("two-tier"))
    web = next(n for n in topo.of_kind("vm") if n.name == "web")
    assert [n.name for n in topo.networks_of(web.id)] == ["frontend", "backend"]
    assert topo.public_network_of(web.id).name == "frontend"


@pytest.mark.parametrize(
    "a,b", [("vm", "vm"), ("network", "network"), ("vm", "internet"), ("internet", "publicip"), ("network", "publicip")]
)
def test_illegal_links_are_refused(a, b):
    nodes = [
        {"kind": a, "id": "x", "name": "internet" if a == "internet" else "alpha"},
        {"kind": b, "id": "y", "name": "internet" if b == "internet" else "beta"},
    ]
    with pytest.raises(ValidationError, match="cannot connect"):
        Topology.model_validate(build(nodes, [("x", "y")]))


def test_machine_needs_a_network():
    with pytest.raises(ValidationError, match="not attached to a network"):
        Topology.model_validate(build([vm("a", "lonely")], []))


def test_published_ports_need_a_route_out():
    raw = build([net("n", "private"), vm("a", "web", ports=[port(8080)])], [("a", "n")])
    with pytest.raises(ValidationError, match="none of its networks reach the internet"):
        Topology.model_validate(raw)


def test_a_machine_gets_one_front_door():
    raw = build(
        [INET, net("n1", "one"), net("n2", "two", "10.1.2.0/24"), vm("a", "web")],
        [("n1", "inet"), ("n2", "inet"), ("a", "n1"), ("a", "n2")],
    )
    with pytest.raises(ValidationError, match="one front door"):
        Topology.model_validate(raw)


def test_machines_on_one_network_share_a_public_port_namespace():
    raw = build(
        [INET, net("n", "front"), vm("a", "web-a", ports=[port(8080)]), vm("b", "web-b", ports=[port(8080)])],
        [("n", "inet"), ("a", "n"), ("b", "n")],
    )
    with pytest.raises(ValidationError, match="both publish tcp port 8080"):
        Topology.model_validate(raw)


def test_a_balancer_port_collides_with_a_forwarded_port_too():
    raw = topology("load-balanced")
    raw["nodes"][3]["ports"].append(port(80))
    with pytest.raises(ValidationError, match="both publish tcp port 80"):
        Topology.model_validate(raw)


def test_static_nat_machines_do_not_share_the_namespace():
    raw = build(
        [
            INET,
            net("n", "front"),
            vm("a", "web-a", ports=[port(443, 443)]),
            vm("b", "web-b", ports=[port(443, 443)]),
            {"kind": "publicip", "id": "ip", "name": "dedicated"},
        ],
        [("n", "inet"), ("a", "n"), ("b", "n"), ("a", "ip")],
    )
    assert Topology.model_validate(raw)


def test_overlapping_networks_on_one_machine():
    raw = build(
        [net("n1", "one", "10.1.0.0/16"), net("n2", "two", "10.1.2.0/24"), vm("a", "router")],
        [("a", "n1"), ("a", "n2")],
    )
    with pytest.raises(ValidationError, match="overlapping ranges"):
        Topology.model_validate(raw)


@pytest.mark.parametrize("cidr", ["10.1.1.1/24", "999.1.1.0/24", "10.1.1.0", "10.0.0.0/8", "fd00::/64"])
def test_bad_cidrs_are_refused(cidr):
    with pytest.raises(ValidationError):
        Topology.model_validate(build([net("n", "front", cidr)], []))


def test_balancer_must_sit_on_a_public_network_with_its_members():
    raw = topology("load-balanced")
    raw["edges"] = [e for e in raw["edges"] if not (e["source"] == "front" and e["target"] == "inet")]
    with pytest.raises(ValidationError, match="does not reach the internet|none of its networks"):
        Topology.model_validate(raw)

    raw = topology("load-balanced")
    raw["nodes"].append(net("other", "elsewhere", "10.9.9.0/24"))
    raw["nodes"].append(vm("stray", "stray"))
    raw["edges"] += [
        {"id": "x1", "source": "stray", "target": "other"},
        {"id": "x2", "source": "stray", "target": "lb"},
    ]
    with pytest.raises(ValidationError, match="is not on frontend"):
        Topology.model_validate(raw)


def test_public_address_needs_exactly_one_machine():
    raw = topology("static-nat")
    raw["edges"] = [e for e in raw["edges"] if e["target"] != "ip"]
    with pytest.raises(ValidationError, match="exactly one machine"):
        Topology.model_validate(raw)


def test_names_are_dns_safe_and_unique():
    with pytest.raises(ValidationError, match="lowercase"):
        Topology.model_validate(build([net("n", "Front End")], []))
    with pytest.raises(ValidationError, match="both called"):
        Topology.model_validate(build([net("a", "same"), net("b", "same", "10.2.0.0/24")], []))
    with pytest.raises(ValidationError, match="lowercase"):
        ProjectWrite.model_validate({"name": "My Project", "topology": topology()})


def test_counts_include_the_shared_address():
    assert Topology.model_validate(topology("two-tier")).counts() == {
        "machines": 2,
        "networks": 2,
        "public_ips": 1,
        "disk_gb": 20,
    }
    assert Topology.model_validate(topology("static-nat")).counts()["public_ips"] == 1


@pytest.mark.parametrize(
    "key,ok",
    [
        (SSH_KEY, True),
        ("", True),
        ("ssh-rsa " + "A" * 200 + " me@host", True),
        ("not a key", False),
        ('ssh-ed25519 AAAA" } resource "x" "y" {', False),
        (SSH_KEY + "\nmalicious", False),
    ],
)
def test_ssh_key_format(key, ok):
    if ok:
        assert SshKeyRequest(public_key=key).public_key == key.strip()
    else:
        with pytest.raises(ValidationError):
            SshKeyRequest(public_key=key)
