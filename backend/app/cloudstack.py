"""The CloudStack API, for the things Terraform is the wrong tool for.

    accounts        one CloudStack account and API key per portal user, so
                    tenancy is enforced by CloudStack and not only by this app
    static NAT      done here rather than in Terraform so the address can be
                    checked before it is used (see enable_static_nat)
    VM lifecycle    start, stop, reboot have no Terraform equivalent
    console         createConsoleEndpoint needs a login session, it does not
                    accept a signed request

The worker and the routes only see the `CloudStack` protocol. DRY_RUN wires
in FakeCloudStack, which keeps its state in a JSON file so the API process
and a separate worker process agree.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time
import urllib.parse
import uuid
from pathlib import Path
from typing import Any, Protocol

import httpx

from .config import Settings
from .terraform import Credentials

# CloudStack resource type ids for updateResourceLimit.
LIMIT_TYPES = {"machines": 0, "public_ips": 1, "networks": 6}


class CloudStackError(RuntimeError):
    pass


class CloudStack(Protocol):
    def list_zones(self) -> list[str]: ...

    def ensure_account(self, username: str, limits: dict[str, int]) -> dict: ...

    def enable_static_nat(self, network_id: str, vm_id: str, rules: list[dict]) -> dict: ...

    def disable_static_nat(self, ip_id: str) -> None: ...

    def vm_state(self, vm_id: str) -> str: ...

    def vm_action(self, vm_id: str, action: str) -> str: ...

    def console_url(self, vm_id: str, username: str, password: str) -> str: ...


def sign(params: dict[str, Any], secret: str) -> str:
    """CloudStack signs the sorted, url-encoded, lowercased query string."""
    items = sorted(((k, str(v)) for k, v in params.items()), key=lambda kv: kv[0].lower())
    # Match java.net.URLEncoder, which is what the server re-encodes with:
    # spaces as %20, "*" left alone, "~" escaped.
    enc = lambda v: urllib.parse.quote(v, safe="*").replace("~", "%7E")  # noqa: E731
    query = "&".join(f"{k}={enc(v)}" for k, v in items).lower()
    digest = hmac.new(secret.encode(), query.encode(), hashlib.sha1).digest()
    return base64.b64encode(digest).decode()


class RealCloudStack:
    def __init__(self, creds: Credentials, settings: Settings, timeout: float = 30.0):
        self.creds = creds
        self.settings = settings
        self.timeout = timeout

    # ---- transport -----------------------------------------------------

    def call(self, command: str, **params: Any) -> dict:
        query = {
            "command": command,
            "apiKey": self.creds.api_key,
            "response": "json",
            **{k: v for k, v in params.items() if v is not None},
        }
        query["signature"] = sign(query, self.creds.secret_key)
        try:
            r = httpx.get(self.creds.api_url, params=query, timeout=self.timeout)
        except httpx.HTTPError as exc:
            raise CloudStackError(f"{command}: {exc.__class__.__name__}") from exc
        body = r.json() if r.headers.get("content-type", "").startswith(("application/json", "text/javascript")) else {}
        payload = body.get(f"{command.lower()}response", body)
        if r.status_code >= 400:
            raise CloudStackError(f"{command} failed ({r.status_code}): {payload.get('errortext', 'no detail')}")
        return payload

    def call_async(self, command: str, **params: Any) -> dict:
        res = self.call(command, **params)
        return self._wait(res["jobid"]) if "jobid" in res else res

    def _wait(self, job_id: str, timeout: float = 600.0) -> dict:
        deadline = time.time() + timeout
        while time.time() < deadline:
            res = self.call("queryAsyncJobResult", jobid=job_id)
            if res.get("jobstatus") == 1:
                return res.get("jobresult", {})
            if res.get("jobstatus") == 2:
                raise CloudStackError(res.get("jobresult", {}).get("errortext", f"job {job_id} failed"))
            time.sleep(2)
        raise CloudStackError(f"job {job_id} timed out")

    # ---- connection check ----------------------------------------------

    def list_zones(self) -> list[str]:
        """The cheapest call that proves the URL, the key and the signature
        are all right, and says which zones the key can see."""
        zones = self.call("listZones", available="true").get("zone", [])
        return [z["name"] for z in zones]

    # ---- identity (called with the admin key only) ---------------------

    def ensure_account(self, username: str, limits: dict[str, int]) -> dict:
        account = f"dc-{username}"
        password = secrets.token_urlsafe(24)
        found = self.call(
            "listAccounts", name=account, domainid=self.settings.cloudstack_domain_id or None, listall="true"
        )
        if found.get("account"):
            raise CloudStackError(f"CloudStack account {account} already exists but the portal has no key for it")
        created = self.call(
            "createAccount",
            accounttype=0,
            account=account,
            username=account,
            password=password,
            email=f"{account}@portal.invalid",
            firstname=username,
            lastname="portal",
            domainid=self.settings.cloudstack_domain_id or None,
        )["account"]
        user_id = created["user"][0]["id"]
        keys = self.call("registerUserKeys", id=user_id)["userkeys"]
        # A second, platform-side copy of the quota. If the portal's own
        # check is ever wrong, CloudStack still refuses.
        for name, cap in limits.items():
            if name in LIMIT_TYPES:
                self.call(
                    "updateResourceLimit",
                    resourcetype=LIMIT_TYPES[name],
                    max=cap,
                    account=account,
                    domainid=created["domainid"],
                )
        return {
            "account": account,
            "api_key": keys["apikey"],
            "secret_key": keys["secretkey"],
            "password": password,
        }

    # ---- static NAT ----------------------------------------------------

    def enable_static_nat(self, network_id: str, vm_id: str, rules: list[dict]) -> dict:
        ip = self.call_async("associateIpAddress", networkid=network_id).get("ipaddress", {})
        if not ip.get("id"):
            raise CloudStackError("associateIpAddress returned no address")
        # When the public range is exhausted CloudStack can hand back the
        # network's own source NAT address. Mapping that one to one onto a
        # machine would take the whole network's outbound path with it.
        if ip.get("issourcenat"):
            self.call_async("disassociateIpAddress", id=ip["id"])
            raise CloudStackError(
                "CloudStack offered the network's source NAT address for static NAT; "
                "the public range is probably exhausted"
            )
        try:
            self.call("enableStaticNat", ipaddressid=ip["id"], virtualmachineid=vm_id)
            for rule in rules:
                # Ingress rules accept tcp, udp and icmp only. There is no "all".
                self.call_async(
                    "createFirewallRule",
                    ipaddressid=ip["id"],
                    protocol=rule["protocol"],
                    startport=rule["port"],
                    endport=rule["port"],
                    cidrlist=rule["cidr"],
                )
        except CloudStackError:
            self.disable_static_nat(ip["id"])
            raise
        return {"id": ip["id"], "address": ip.get("ipaddress", "")}

    def disable_static_nat(self, ip_id: str) -> None:
        for command in ("disableStaticNat", "disassociateIpAddress"):
            try:
                self.call_async(command, **({"ipaddressid": ip_id} if command == "disableStaticNat" else {"id": ip_id}))
            except CloudStackError:
                # Best effort on teardown: an address that is already gone
                # must not block the rest of the destroy.
                pass

    # ---- machines ------------------------------------------------------

    def vm_state(self, vm_id: str) -> str:
        vms = self.call("listVirtualMachines", id=vm_id).get("virtualmachine") or []
        return vms[0].get("state", "Unknown") if vms else "Missing"

    def vm_action(self, vm_id: str, action: str) -> str:
        command = {"start": "startVirtualMachine", "stop": "stopVirtualMachine", "reboot": "rebootVirtualMachine"}[
            action
        ]
        self.call_async(command, id=vm_id)
        return self.vm_state(vm_id)

    def console_url(self, vm_id: str, username: str, password: str) -> str:
        """createConsoleEndpoint rejects signed requests. It wants the cookie
        and sessionkey from a login, so this is the one place a password is
        used instead of a key."""
        with httpx.Client(timeout=self.timeout) as client:
            login = client.post(
                self.creds.api_url,
                data={
                    "command": "login",
                    "username": username,
                    "password": password,
                    "domain": "/",
                    "response": "json",
                },
            )
            session_key = login.json().get("loginresponse", {}).get("sessionkey")
            if login.status_code >= 400 or not session_key:
                raise CloudStackError("console login was refused")
            r = client.get(
                self.creds.api_url,
                params={
                    "command": "createConsoleEndpoint",
                    "virtualmachineid": vm_id,
                    "response": "json",
                    "sessionkey": session_key,
                },
            )
            endpoint = r.json().get("createconsoleendpointresponse", {}).get("consoleendpoint", {})
            if r.status_code >= 400 or not endpoint.get("url"):
                raise CloudStackError(endpoint.get("details") or "console endpoint was refused")
            return endpoint["url"]


class FakeCloudStack:
    """File-backed stand-in. Small, but it keeps the behaviours the portal
    depends on: accounts are unique, static NAT addresses are distinct from
    forwarded ones, machine state changes stick."""

    _lock = threading.Lock()

    def __init__(self, creds: Credentials, settings: Settings):
        self.path = Path(settings.workspace_root) / ".fake-cloudstack.json"
        self.fail_at = settings.dry_run_fail_at
        self.creds = creds
        self.zone = settings.zone

    def _load(self) -> dict:
        if self.path.exists():
            return json.loads(self.path.read_text())
        return {"accounts": {}, "ips": {}, "vm_state": {}}

    def _save(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data))

    def list_zones(self) -> list[str]:
        # A key starting with "bad" stands in for wrong credentials, so the
        # failure path of a connection check can be exercised in dry run.
        if self.creds.api_key.startswith("bad"):
            raise CloudStackError("listZones failed (401): unable to verify user credentials and/or request signature")
        return sorted({self.zone, "zone1", "zone2"})

    def ensure_account(self, username: str, limits: dict[str, int]) -> dict:
        with self._lock:
            data = self._load()
            account = f"dc-{username}"
            if account not in data["accounts"]:
                data["accounts"][account] = {
                    "account": account,
                    "api_key": f"fake-key-{secrets.token_hex(12)}",
                    "secret_key": f"fake-secret-{secrets.token_hex(16)}",
                    "password": secrets.token_urlsafe(18),
                    "limits": limits,
                }
                self._save(data)
            return {k: v for k, v in data["accounts"][account].items() if k != "limits"}

    def enable_static_nat(self, network_id: str, vm_id: str, rules: list[dict]) -> dict:
        if self.fail_at == "reconcile":
            raise CloudStackError(
                "CloudStack offered the network's source NAT address for static NAT; "
                "the public range is probably exhausted"
            )
        with self._lock:
            data = self._load()
            ip_id = str(uuid.uuid4())
            octet = 10 + int(hashlib.sha256(vm_id.encode()).hexdigest(), 16) % 240
            data["ips"][ip_id] = {"address": f"198.51.100.{octet}", "vm": vm_id, "rules": rules}
            self._save(data)
            return {"id": ip_id, "address": data["ips"][ip_id]["address"]}

    def disable_static_nat(self, ip_id: str) -> None:
        with self._lock:
            data = self._load()
            data["ips"].pop(ip_id, None)
            self._save(data)

    def vm_state(self, vm_id: str) -> str:
        return self._load()["vm_state"].get(vm_id, "Running")

    def vm_action(self, vm_id: str, action: str) -> str:
        with self._lock:
            data = self._load()
            data["vm_state"][vm_id] = "Stopped" if action == "stop" else "Running"
            self._save(data)
            return data["vm_state"][vm_id]

    def console_url(self, vm_id: str, username: str, password: str) -> str:
        return f"about:blank#dry-run-console-{vm_id}"


def build(creds: Credentials, settings: Settings) -> CloudStack:
    return FakeCloudStack(creds, settings) if settings.dry_run else RealCloudStack(creds, settings)
