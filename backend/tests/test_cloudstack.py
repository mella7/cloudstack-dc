"""The real API client, against a scripted CloudStack."""

import urllib.parse

import httpx
import pytest

from app.cloudstack import CloudStackError, RealCloudStack, sign
from app.config import Settings
from app.terraform import Credentials

CREDS = Credentials("http://cs.invalid/client/api", "KEY", "SECRET")


class Scripted:
    """Stands in for httpx.get. Records every command and answers from a
    table, so the tests assert on the sequence of API calls."""

    def __init__(self, answers):
        self.answers = answers
        self.calls = []

    def __call__(self, url, params=None, timeout=None):
        command = params["command"]
        self.calls.append((command, dict(params)))
        answer = self.answers.get(command, {})
        if callable(answer):
            answer = answer(params)
        status = answer.pop("_status", 200) if isinstance(answer, dict) else 200
        return httpx.Response(
            status, json={f"{command.lower()}response": answer}, headers={"content-type": "application/json"}
        )

    @property
    def commands(self):
        return [c for c, _ in self.calls]


@pytest.fixture
def api(monkeypatch):
    def install(answers):
        scripted = Scripted(answers)
        monkeypatch.setattr(httpx, "get", scripted)
        monkeypatch.setattr("time.sleep", lambda _s: None)
        return scripted, RealCloudStack(CREDS, Settings())

    return install


def test_signature_ignores_parameter_order_and_case_of_keys():
    a = sign({"command": "listVirtualMachines", "apiKey": "k", "response": "json"}, "s")
    b = sign({"response": "json", "apiKey": "k", "command": "listVirtualMachines"}, "s")
    assert a == b
    assert a != sign({"command": "listNetworks", "apiKey": "k", "response": "json"}, "s")
    assert a != sign({"command": "listVirtualMachines", "apiKey": "k", "response": "json"}, "other")


def test_signature_encodes_like_the_server_does():
    """Spaces as %20 not +, and the signed string is lowercased."""
    assert sign({"name": "Small Instance"}, "s") == sign({"name": "SMALL INSTANCE"}, "s")
    assert sign({"name": "a b"}, "s") != sign({"name": "a+b"}, "s")


def test_every_request_is_signed_and_never_carries_the_secret(api):
    scripted, cs = api({"listVirtualMachines": {"virtualmachine": [{"state": "Running"}]}})
    assert cs.vm_state("vm-1") == "Running"
    _, params = scripted.calls[0]
    assert params["apiKey"] == "KEY" and params["signature"]
    assert "SECRET" not in urllib.parse.urlencode(params)


def test_account_bootstrap_creates_keys_and_platform_side_limits(api):
    scripted, cs = api(
        {
            "listAccounts": {},
            "createAccount": {"account": {"domainid": "dom-1", "user": [{"id": "user-9"}]}},
            "registerUserKeys": {"userkeys": {"apikey": "AK", "secretkey": "SK"}},
        }
    )
    got = cs.ensure_account("alice", {"machines": 6, "networks": 4, "public_ips": 3, "disk_gb": 200})
    assert (got["account"], got["api_key"], got["secret_key"]) == ("dc-alice", "AK", "SK") and len(got["password"]) > 20
    assert scripted.commands[:3] == ["listAccounts", "createAccount", "registerUserKeys"]
    created = scripted.calls[1][1]
    assert created["accounttype"] == 0, "a normal user account, never an admin one"
    limits = {p["resourcetype"]: p["max"] for c, p in scripted.calls if c == "updateResourceLimit"}
    assert limits == {0: 6, 6: 4, 1: 3}


def test_bootstrap_refuses_to_adopt_an_account_it_has_no_key_for(api):
    _, cs = api({"listAccounts": {"account": [{"name": "dc-alice"}]}})
    with pytest.raises(CloudStackError, match="already exists"):
        cs.ensure_account("alice", {})


def test_static_nat_happy_path(api):
    scripted, cs = api(
        {
            "associateIpAddress": {"ipaddress": {"id": "ip-1", "ipaddress": "198.51.100.7", "issourcenat": False}},
            "enableStaticNat": {"success": "true"},
            "createFirewallRule": {"firewallrule": {"id": "fw"}},
        }
    )
    rules = [
        {"protocol": "tcp", "port": 22, "cidr": "10.0.0.0/8"},
        {"protocol": "tcp", "port": 443, "cidr": "0.0.0.0/0"},
    ]
    assert cs.enable_static_nat("net-1", "vm-1", rules) == {"id": "ip-1", "address": "198.51.100.7"}
    assert scripted.commands == ["associateIpAddress", "enableStaticNat", "createFirewallRule", "createFirewallRule"]
    assert {p["protocol"] for c, p in scripted.calls if c == "createFirewallRule"} == {"tcp"}


def test_static_nat_refuses_the_source_nat_address_and_gives_it_back(api):
    """When the public range is exhausted CloudStack can offer the network's
    own source NAT address. Using it would take the network offline."""
    scripted, cs = api({"associateIpAddress": {"ipaddress": {"id": "ip-snat", "issourcenat": True}}})
    with pytest.raises(CloudStackError, match="source NAT address"):
        cs.enable_static_nat("net-1", "vm-1", [])
    assert scripted.commands == ["associateIpAddress", "disassociateIpAddress"]
    assert "enableStaticNat" not in scripted.commands


def test_static_nat_is_rolled_back_when_a_firewall_rule_fails(api):
    scripted, cs = api(
        {
            "associateIpAddress": {"ipaddress": {"id": "ip-1", "ipaddress": "198.51.100.7"}},
            "enableStaticNat": {},
            "createFirewallRule": {"_status": 431, "errortext": "invalid protocol"},
        }
    )
    with pytest.raises(CloudStackError, match="invalid protocol"):
        cs.enable_static_nat("net-1", "vm-1", [{"protocol": "tcp", "port": 22, "cidr": "0.0.0.0/0"}])
    assert scripted.commands[-2:] == ["disableStaticNat", "disassociateIpAddress"]


def test_teardown_is_best_effort(api):
    _, cs = api(
        {
            "disableStaticNat": {"_status": 431, "errortext": "gone"},
            "disassociateIpAddress": {"_status": 431, "errortext": "gone"},
        }
    )
    cs.disable_static_nat("ip-1")


def test_async_jobs_are_polled_to_completion(api):
    polls = iter([{"jobstatus": 0}, {"jobstatus": 0}, {"jobstatus": 1, "jobresult": {}}])
    scripted, cs = api(
        {
            "rebootVirtualMachine": {"jobid": "job-1"},
            "queryAsyncJobResult": lambda _p: next(polls),
            "listVirtualMachines": {"virtualmachine": [{"state": "Running"}]},
        }
    )
    assert cs.vm_action("vm-1", "reboot") == "Running"
    assert scripted.commands.count("queryAsyncJobResult") == 3


def test_a_failed_async_job_surfaces_cloudstacks_own_message(api):
    _, cs = api(
        {
            "stopVirtualMachine": {"jobid": "job-1"},
            "queryAsyncJobResult": {"jobstatus": 2, "jobresult": {"errortext": "host is in maintenance"}},
        }
    )
    with pytest.raises(CloudStackError, match="host is in maintenance"):
        cs.vm_action("vm-1", "stop")


def test_a_connection_check_lists_the_zones_the_key_can_see(api):
    scripted, cs = api({"listZones": {"count": 2, "zone": [{"name": "zone1"}, {"name": "zone2"}]}})
    assert cs.list_zones() == ["zone1", "zone2"]
    assert scripted.calls[0][1]["available"] == "true"
    assert "signature" in scripted.calls[0][1]


def test_a_wrong_key_fails_the_check_with_the_servers_reason(api):
    _, cs = api({"listZones": {"_status": 401, "errortext": "unable to verify user credentials"}})
    with pytest.raises(CloudStackError, match="unable to verify user credentials"):
        cs.list_zones()
