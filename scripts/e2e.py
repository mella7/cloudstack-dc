#!/usr/bin/env python3
"""End-to-end check against a running portal, over real HTTP.

The unit tests drive the app in-process. This talks to a real server, so it
also covers what they cannot: the worker loop running on its own, the SSE
transport, CORS headers, and two users working at the same time.

    make dev-api                 # one shell
    python scripts/e2e.py        # another

It signs in with the demo accounts, so it needs SEED_DEMO_USERS=true (the
default in dry run). Against a real cluster, pass accounts explicitly:

    python scripts/e2e.py --url http://portal:8000 --user alice:secret --other bob:secret --timeout 1200

Every project it creates is named e2e-* and destroyed in a finally block.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import uuid
from pathlib import Path

import httpx

TEMPLATES = Path(__file__).resolve().parent.parent / "backend" / "app" / "templates"
failures: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> bool:
    print(f"[{'  ok  ' if ok else ' FAIL '}] {label}{'  ' + detail if detail and not ok else ''}")
    if not ok:
        failures.append(label)
    return ok


def template(name: str) -> dict:
    return json.loads((TEMPLATES / f"{name}.json").read_text())["topology"]


class Session:
    def __init__(self, base: str, credentials: str):
        username, _, password = credentials.partition(":")
        self.username = username
        self.http = httpx.Client(base_url=base, timeout=30.0)
        r = self.http.post("/auth/login", json={"username": username, "password": password or username})
        r.raise_for_status()
        self.http.headers["Authorization"] = f"Bearer {r.json()['token']}"

    def wait(self, project_id: str, statuses: set[str], timeout: float) -> dict:
        deadline = time.time() + timeout
        project: dict = {}
        while time.time() < deadline:
            project = self.http.get(f"/projects/{project_id}").json()
            if project.get("status") in statuses:
                return project
            time.sleep(0.5)
        return project

    def stream(self, job_id: str, last_event_id: str | None = None, timeout: float = 600.0) -> list[tuple[str, str | None, str]]:
        headers = {"Last-Event-ID": last_event_id} if last_event_id else {}
        events, event, event_id = [], "message", None
        with self.http.stream("GET", f"/jobs/{job_id}/stream", headers=headers, timeout=timeout) as response:
            for line in response.iter_lines():
                if line.startswith("event:"):
                    event = line[6:].strip()
                elif line.startswith("id:"):
                    event_id = line[3:].strip()
                elif line.startswith("data:"):
                    events.append((event, event_id, line[5:].strip()))
                    if event == "end":
                        return events
                    event, event_id = "message", None
        return events


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8000")
    ap.add_argument("--user", default="alice:alice")
    ap.add_argument("--other", default="bob:bob")
    ap.add_argument("--timeout", type=float, default=120.0)
    args = ap.parse_args()

    name = f"e2e-{uuid.uuid4().hex[:6]}"
    health = httpx.get(f"{args.url}/health", timeout=10).json()
    print(f"        {args.url}: {'dry run' if health['dry_run'] else 'LIVE CLUSTER'}, zone {health['zone']}, identity {health['identity_mode']}\n")

    alice, bob = Session(args.url, args.user), Session(args.url, args.other)
    project_id = None
    try:
        # ---- guardrails, before anything is created ------------------------
        check("unauthenticated requests are refused", httpx.get(f"{args.url}/projects").status_code == 401)

        bad = template("two-tier")
        bad["edges"].append({"id": "x", "source": "web", "target": "db"})
        r = alice.http.post("/projects", json={"name": f"{name}-bad", "topology": bad})
        check("an illegal link is refused by the server", r.status_code == 422 and "cannot connect" in r.text)

        exposed = template("single-web")
        exposed["nodes"][2]["ports"][1]["cidr"] = "0.0.0.0/0"
        r = alice.http.post("/projects", json={"name": f"{name}-bad", "topology": exposed})
        check("SSH open to the world is blocked by policy", r.status_code == 422 and "0.0.0.0/0" in r.text)

        live = alice.http.post("/validate", json={"topology": exposed}).json()
        check("the live validation endpoint reports the same finding", not live["valid"] and live["findings"][0]["node_id"] == "web")

        # ---- plan -----------------------------------------------------------
        r = alice.http.post("/projects", json={"name": name, "topology": template("two-tier"), "ttl_hours": 24})
        if not check("project submitted", r.status_code == 201, r.text[:200]):
            return 1
        project_id = r.json()["id"]
        job_id = r.json()["job"]["id"]

        events = alice.stream(job_id, timeout=args.timeout)
        check("plan log streamed over SSE", len([e for e in events if e[0] == "log"]) > 5)
        check("stream parks at the approval gate", events[-1][0] == "end" and events[-1][2] == "awaiting_approval", str(events[-1:]))

        project = alice.wait(project_id, {"awaiting_approval", "failed"}, args.timeout)
        plan = (project.get("job") or {}).get("plan") or {}
        check("plan lists ten resources to create", plan.get("counts", {}).get("create") == 10, json.dumps(plan.get("counts")))
        check("nothing exists before approval", project["outputs"] == {} and project["applied_topology"] is None)

        check("another user cannot see the project", bob.http.get(f"/projects/{project_id}").status_code == 404)
        check("another user cannot approve the plan", bob.http.post(f"/jobs/{job_id}/approve").status_code == 404)
        r = alice.http.put(f"/projects/{project_id}", json={"name": name, "topology": template("single-web")})
        check("a second run cannot start while one is open", r.status_code == 409)

        # ---- apply ----------------------------------------------------------
        check("plan approved", alice.http.post(f"/jobs/{job_id}/approve").status_code == 200)
        last_seen = max(int(e[1]) for e in events if e[0] == "log" and e[1])
        resumed = alice.stream(job_id, last_event_id=str(last_seen), timeout=args.timeout)
        first_seq = next((int(e[1]) for e in resumed if e[0] == "log" and e[1]), None)
        check("reconnecting with Last-Event-ID resumes after the last line seen", first_seq == last_seen + 1, f"{first_seq} vs {last_seen}")
        check("apply ran to completion", any("Apply complete" in e[2] for e in resumed))

        project = alice.wait(project_id, {"running", "failed"}, args.timeout)
        if not check("project is running", project["status"] == "running", (project.get("job") or {}).get("error", "")):
            return 1
        check("both machines have addresses", set(project["outputs"]["machines"]) == {"web", "db"})
        check("published endpoints are reported", any(e["hint"].startswith("http://") for e in project["outputs"]["endpoints"]))
        check("the project has an expiry", bool(project["expires_at"]))

        tf = alice.http.get(f"/projects/{project_id}/terraform").json()["main.tf"]
        check("generated HCL pairs the forward with a firewall rule", "cloudstack_port_forward" in tf and "cloudstack_firewall" in tf)
        check("no credential assignment in the HCL", "secret_key =" not in tf and "api_key =" not in tf)

        # ---- day two --------------------------------------------------------
        vms = alice.http.get(f"/projects/{project_id}/vms").json()
        check("machines are listed with state", {v["name"] for v in vms} == {"web", "db"} and all(v["state"] for v in vms))
        check("reboot accepted", alice.http.post(f"/projects/{project_id}/vms/web/reboot").status_code == 200)
        check("console url returned", "url" in alice.http.get(f"/projects/{project_id}/vms/web/console").json())

        # ---- edit: the plan must be a diff, not a rebuild ---------------------
        edited = project["topology"]
        edited["nodes"].append({"kind": "vm", "id": "cache", "name": "cache"})
        edited["edges"].append({"id": "e9", "source": "cache", "target": "back"})
        r = alice.http.put(f"/projects/{project_id}", json={"name": name, "topology": edited})
        check("edit accepted", r.status_code == 200, r.text[:200])
        project = alice.wait(project_id, {"awaiting_approval", "failed"}, args.timeout)
        changes = {c["address"]: c["action"] for c in ((project.get("job") or {}).get("plan") or {}).get("changes", [])}
        check("the edit plans exactly one new machine", changes == {"cloudstack_instance.cache": "create"}, json.dumps(changes))
        alice.http.post(f"/jobs/{project['job']['id']}/approve")
        project = alice.wait(project_id, {"running", "failed"}, args.timeout)
        check("edit applied", project["status"] == "running" and "cache" in project["outputs"].get("machines", {}))

        # ---- records ---------------------------------------------------------
        trail = [e["action"] for e in alice.http.get(f"/audit?project_id={project_id}").json()]
        check("audit trail recorded the approvals", trail.count("plan.approved") == 2 and "project.created" in trail)
        metrics = httpx.get(f"{args.url}/metrics", timeout=10)
        check("metrics are exposed", metrics.status_code == 200 and "dc_jobs_total" in metrics.text)

    finally:
        if project_id:
            alice.http.delete(f"/projects/{project_id}")
            project = alice.wait(project_id, {"destroyed", "failed"}, args.timeout)
            check("project destroyed", project.get("status") == "destroyed", str(project.get("status")))

    print()
    if failures:
        print(f"{len(failures)} check(s) failed: {'; '.join(failures)}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
