"""The portal end to end, through HTTP, with the simulators underneath."""

import json
from datetime import timedelta
from pathlib import Path

import pytest

from app import db
from app.config import get_settings
from app.models import AuditEvent, Job, LogLine, Project, User, now
from app.worker import reap_expired
from conftest import SSH_KEY, Api, drain, topology


def actions(db_session=None):
    with db.session() as s:
        return [e.action for e in s.query(AuditEvent).order_by(AuditEvent.id)]


def workspace(project_id) -> Path:
    return Path(get_settings().workspace_root) / project_id


# ---- sign-in -----------------------------------------------------------------


def test_everything_needs_a_token(client):
    for path in ("/projects", "/me", "/catalog", "/audit"):
        assert client.get(path).status_code == 401
    assert client.get("/projects", headers={"Authorization": "Bearer nonsense"}).status_code == 401
    assert client.get("/health").status_code == 200


def test_wrong_password_and_unknown_user_look_the_same(client):
    a = client.post("/auth/login", json={"username": "alice", "password": "nope"})
    b = client.post("/auth/login", json={"username": "nobody", "password": "nope"})
    assert a.status_code == b.status_code == 401 and a.json() == b.json()


def test_repeated_failures_are_throttled(client):
    for _ in range(5):
        client.post("/auth/login", json={"username": "alice", "password": "nope"})
    r = client.post("/auth/login", json={"username": "alice", "password": "alice"})
    assert r.status_code == 429


def test_refuses_to_start_against_a_real_cluster_with_dev_defaults(monkeypatch):
    monkeypatch.setenv("DRY_RUN", "false")
    get_settings.cache_clear()
    with pytest.raises(RuntimeError, match="SECRET_KEY.*SEED_DEMO_USERS"):
        get_settings().assert_safe()


# ---- plan, approve, apply ------------------------------------------------------


def test_nothing_is_created_until_the_plan_is_approved(alice):
    project = alice.submit().json()
    assert project["status"] == "planning"
    drain()
    project = alice.get(f"/projects/{project['id']}").json()
    assert project["status"] == "awaiting_approval"
    plan = project["job"]["plan"]
    assert plan["counts"] == {"create": 10, "update": 0, "replace": 0, "delete": 0}
    assert not (workspace(project["id"]) / "fake.tfstate.json").exists(), "plan must not change anything"
    assert project["outputs"] == {} and project["applied_topology"] is None

    assert alice.post(f"/jobs/{project['job']['id']}/approve").status_code == 200
    drain()
    project = alice.get(f"/projects/{project['id']}").json()
    assert project["status"] == "running" and project["job"]["status"] == "succeeded"
    assert project["applied_topology"] == project["topology"]
    assert {e["hint"] for e in project["outputs"]["endpoints"]} == {
        f"http://{project['outputs']['public_ips']['frontend']['address']}:8080",
        f"ssh -p 2222 ubuntu@{project['outputs']['public_ips']['frontend']['address']}",
    }


def test_the_approved_plan_is_the_one_that_runs(alice):
    """Tamper with the saved plan after it was reviewed. Apply must refuse."""
    project = alice.submit().json()
    drain()
    job = alice.get(f"/projects/{project['id']}").json()["job"]
    plan_file = workspace(project["id"]) / "tfplan"
    plan_file.write_text(plan_file.read_text().replace("create", "delete"))
    alice.post(f"/jobs/{job['id']}/approve")
    drain()
    after = alice.get(f"/projects/{project['id']}").json()
    assert after["job"]["status"] == "failed" and "not the one that was approved" in after["job"]["error"]
    assert not (workspace(project["id"]) / "fake.tfstate.json").exists()


def test_a_plan_cannot_be_approved_twice_or_before_it_exists(alice):
    project = alice.submit().json()
    job_id = project["job"]["id"]
    assert alice.post(f"/jobs/{job_id}/approve").status_code == 409, "still queued"
    drain()
    assert alice.post(f"/jobs/{job_id}/approve").status_code == 200
    assert alice.post(f"/jobs/{job_id}/approve").status_code == 409


def test_cancelling_a_first_plan_leaves_a_draft(alice):
    project = alice.submit().json()
    drain()
    assert alice.post(f"/jobs/{project['job']['id']}/cancel").status_code == 200
    after = alice.get(f"/projects/{project['id']}").json()
    assert after["status"] == "draft" and after["job"]["status"] == "cancelled"
    assert drain() == 0


def test_a_second_run_cannot_start_while_one_is_open(alice):
    project = alice.submit().json()
    for call in (
        lambda: alice.put(f"/projects/{project['id']}", json={"name": "demo", "topology": topology("single-web")}),
        lambda: alice.post(f"/projects/{project['id']}/retry"),
        lambda: alice.delete(f"/projects/{project['id']}"),
    ):
        assert call().status_code == 409


# ---- edits ---------------------------------------------------------------------


def test_an_edit_shows_a_real_diff_and_applies_only_that(alice):
    project = alice.deploy()
    raw = project["topology"]
    web = next(n for n in raw["nodes"] if n["name"] == "web")
    web["template"] = "debian-12"
    raw["nodes"].append({"kind": "vm", "id": "cache", "name": "cache"})
    raw["edges"].append({"id": "e9", "source": "cache", "target": "back"})

    assert alice.put(f"/projects/{project['id']}", json={"name": "demo", "topology": raw}).status_code == 200
    drain()
    job = alice.get(f"/projects/{project['id']}").json()["job"]
    changes = {c["address"]: c["action"] for c in job["plan"]["changes"]}
    assert changes == {"cloudstack_instance.web": "replace", "cloudstack_instance.cache": "create"}

    alice.post(f"/jobs/{job['id']}/approve")
    drain()
    after = alice.get(f"/projects/{project['id']}").json()
    assert after["status"] == "running" and set(after["outputs"]["machines"]) == {"web", "db", "cache"}


def test_cancelling_an_edit_puts_the_project_back_as_it_was(alice):
    project = alice.deploy()
    alice.put(f"/projects/{project['id']}", json={"name": "demo", "topology": topology("single-web")})
    drain()
    job = alice.get(f"/projects/{project['id']}").json()["job"]
    alice.post(f"/jobs/{job['id']}/cancel")
    after = alice.get(f"/projects/{project['id']}").json()
    assert after["status"] == "running" and after["topology"] == project["applied_topology"]


def test_an_edit_that_changes_nothing_needs_no_approval(alice):
    project = alice.deploy()
    alice.put(f"/projects/{project['id']}", json={"name": "demo", "topology": project["topology"]})
    drain()
    after = alice.get(f"/projects/{project['id']}").json()
    assert after["status"] == "running" and after["job"]["plan"]["empty"] is True


# ---- failure ---------------------------------------------------------------------


def set_failure(monkeypatch, where):
    monkeypatch.setenv("DRY_RUN_FAIL_AT", where)
    get_settings.cache_clear()


def test_failed_apply_keeps_state_and_a_retry_only_does_what_is_left(alice, monkeypatch):
    project = alice.submit().json()
    drain()
    job = alice.get(f"/projects/{project['id']}").json()["job"]
    set_failure(monkeypatch, "apply")
    alice.post(f"/jobs/{job['id']}/approve")
    drain()
    failed = alice.get(f"/projects/{project['id']}").json()
    assert failed["status"] == "failed" and "apply failed" in failed["job"]["error"]
    partial = json.loads((workspace(project["id"]) / "fake.tfstate.json").read_text())
    assert 0 < len(partial) < 10

    set_failure(monkeypatch, "")
    assert alice.post(f"/projects/{project['id']}/retry").status_code == 200
    drain()
    retry = alice.get(f"/projects/{project['id']}").json()["job"]
    assert retry["plan"]["counts"]["create"] == 10 - len(partial), "the retry plans against real state"
    alice.post(f"/jobs/{retry['id']}/approve")
    drain()
    assert alice.get(f"/projects/{project['id']}").json()["status"] == "running"


def test_a_failed_plan_on_a_running_project_leaves_it_running(alice, monkeypatch):
    project = alice.deploy()
    set_failure(monkeypatch, "plan")
    alice.put(f"/projects/{project['id']}", json={"name": "demo", "topology": topology("single-web")})
    drain()
    after = alice.get(f"/projects/{project['id']}").json()
    assert after["job"]["status"] == "failed"
    assert after["status"] == "running", "nothing on the cluster changed"
    assert set(after["outputs"]["machines"]) == {"web", "db"}


def test_a_crash_inside_a_stage_fails_the_job_instead_of_the_worker(alice, monkeypatch):
    from app import pipeline

    async def boom(*_a, **_k):
        raise ZeroDivisionError("bug")

    project = alice.submit().json()
    monkeypatch.setitem(__import__("app.worker", fromlist=["STAGES"]).STAGES, "planning", boom)
    drain()
    after = alice.get(f"/projects/{project['id']}").json()
    assert after["job"]["status"] == "failed" and after["job"]["error"] == "internal error: ZeroDivisionError"
    assert pipeline  # the worker loop itself is still usable
    assert drain() == 0


# ---- policy at the API -------------------------------------------------------------


def test_policy_blocks_a_submission_and_explains_itself(alice):
    raw = topology("single-web")
    raw["nodes"][2]["ports"][1]["cidr"] = "0.0.0.0/0"
    r = alice.submit(topo=raw)
    assert r.status_code == 422
    detail = r.json()["detail"]
    assert "opens port 22 to 0.0.0.0/0" in detail["message"]
    assert detail["findings"][0]["node_id"] == "web"
    assert alice.get("/projects").json() == []
    assert "policy.denied" in actions()


def test_validate_endpoint_matches_what_submission_would_say(alice):
    good = alice.post("/validate", json={"topology": topology()}).json()
    assert good["valid"] and good["errors"] == []
    assert good["usage"]["machines"] == 2 and good["quota"]["machines"] == 6

    bad = topology()
    bad["edges"].append({"id": "x", "source": "web", "target": "db"})
    r = alice.post("/validate", json={"topology": bad}).json()
    assert not r["valid"] and r["errors"] == ["cannot connect vm to vm"]

    r = alice.submit(topo=bad)
    assert r.status_code == 422 and r.json()["detail"] == "cannot connect vm to vm"


def test_quota_spans_projects_and_is_freed_by_destroy(alice):
    for name in ("one", "two", "three"):
        alice.deploy(name, topology("load-balanced"))
    r = alice.submit("four", topology("single-web"))
    assert r.status_code == 422 and "your quota is 6" in r.json()["detail"]["message"]
    assert alice.get("/me").json()["usage"]["machines"] == 6

    first = next(p for p in alice.get("/projects").json() if p["name"] == "one")
    alice.delete(f"/projects/{first['id']}")
    drain()
    assert alice.submit("four", topology("single-web")).status_code == 201


def test_the_worker_rechecks_policy_before_planning(alice, tmp_path, monkeypatch):
    """Policy can change between submission and the worker picking the job up."""
    project = alice.submit().json()
    strict = tmp_path / "strict.yaml"
    strict.write_text("limits: {max_machines: 1}\n")
    monkeypatch.setenv("POLICY_FILE", str(strict))
    get_settings.cache_clear()
    drain()
    after = alice.get(f"/projects/{project['id']}").json()
    assert after["job"]["status"] == "failed" and after["job"]["error"].startswith("blocked by policy")
    assert after["status"] == "draft"


# ---- tenancy -----------------------------------------------------------------------


def test_each_user_deploys_with_their_own_cloudstack_identity(alice, bob, monkeypatch):
    from app.terraform import FakeTerraform

    seen = {}
    original = FakeTerraform.plan

    async def spy(self, workdir, creds, log, destroy=False):
        seen[Path(workdir).name] = creds
        return await original(self, workdir, creds, log, destroy)

    monkeypatch.setattr(FakeTerraform, "plan", spy)
    a = alice.submit("mine").json()
    b = bob.submit("mine").json()
    drain()

    assert seen[a["id"]].api_key != seen[b["id"]].api_key
    for creds in seen.values():
        assert creds.api_key.startswith("fake-key-") and "ADMIN" not in creds.api_key + creds.secret_key
    assert alice.get("/me").json()["cloudstack_account"] == "dc-alice"
    with db.session() as s:
        user = s.query(User).filter(User.username == "alice").one()
        assert user.cs_secret_enc and seen[a["id"]].secret_key not in user.cs_secret_enc, "stored encrypted"


def test_shared_mode_uses_the_one_key(alice, monkeypatch):
    from app.terraform import FakeTerraform

    monkeypatch.setenv("IDENTITY_MODE", "shared")
    get_settings.cache_clear()
    seen = []
    original = FakeTerraform.plan

    async def spy(self, workdir, creds, log, destroy=False):
        seen.append(creds.api_key)
        return await original(self, workdir, creds, log, destroy)

    monkeypatch.setattr(FakeTerraform, "plan", spy)
    alice.submit()
    drain()
    assert seen == ["ADMINKEY-do-not-leak"]


def test_another_students_project_does_not_exist_as_far_as_you_can_tell(alice, bob):
    project = alice.deploy()
    pid, jid = project["id"], project["job"]["id"]
    for r in (
        bob.get(f"/projects/{pid}"),
        bob.get(f"/projects/{pid}/terraform"),
        bob.get(f"/projects/{pid}/vms"),
        bob.delete(f"/projects/{pid}"),
        bob.post(f"/projects/{pid}/vms/web/stop"),
        bob.get(f"/jobs/{jid}"),
        bob.get(f"/jobs/{jid}/logs"),
        bob.get(f"/jobs/{jid}/stream"),
        bob.post(f"/jobs/{jid}/approve"),
        bob.put(f"/projects/{pid}", json={"name": "demo", "topology": topology()}),
        bob.post(f"/projects/{pid}/extend", json={"hours": 1}),
    ):
        assert r.status_code == 404, r.request.url
    assert bob.get("/projects").json() == []
    assert all(e["project_id"] != pid for e in bob.get("/audit").json())


def test_instructors_see_everything_and_students_cannot_ask_to(alice, bob, prof):
    alice.deploy("a-project")
    bob.submit("b-project")
    assert {p["name"] for p in prof.get("/projects?scope=all").json()} == {"a-project", "b-project"}
    assert (
        alice.get("/projects?scope=all").json()[0]["owner"] == "alice"
        and len(alice.get("/projects?scope=all").json()) == 1
    )
    assert alice.get("/admin/overview").status_code == 403
    overview = prof.get("/admin/overview").json()
    assert {u["username"]: u["usage"]["machines"] for u in overview["users"]} == {"alice": 2, "bob": 2, "prof": 0}


def test_two_users_can_use_the_same_project_name_but_one_user_cannot(alice, bob):
    assert alice.submit("shared-name").status_code == 201
    assert bob.submit("shared-name").status_code == 201
    assert alice.submit("shared-name").status_code == 409


# ---- secrets ------------------------------------------------------------------------


def test_no_secret_reaches_the_logs_the_hcl_or_the_api(alice, monkeypatch):
    from app.terraform import FakeTerraform

    original = FakeTerraform.apply

    async def leaky(self, workdir, creds, log):
        # What a provider error echoing the request back would look like.
        await log(f"Error: request failed: {creds.api_url}?apiKey={creds.api_key}&signature=abc123")
        await log(f'provider config: secret_key = "{creds.secret_key}"')
        await original(self, workdir, creds, log)

    monkeypatch.setattr(FakeTerraform, "apply", leaky)
    alice.put("/me/ssh-key", json={"public_key": SSH_KEY})
    project = alice.deploy()

    with db.session() as s:
        user = s.query(User).filter(User.username == "alice").one()
        from app.security import unseal

        secrets = [
            user.cs_api_key,
            unseal(user.cs_secret_enc),
            unseal(user.cs_password_enc),
            "ADMINKEY-do-not-leak",
            "ADMINSECRET-do-not-leak",
        ]
        stored = "\n".join(line.text for line in s.query(LogLine))
    assert "apiKey=***" in stored and 'secret_key = "***"' in stored
    haystack = (
        stored
        + json.dumps(alice.get(f"/projects/{project['id']}").json())
        + json.dumps(alice.get(f"/projects/{project['id']}/terraform").json())
    )
    haystack += (workspace(project["id"]) / "main.tf").read_text() + json.dumps(alice.get("/me").json())
    for secret in secrets:
        assert secret and secret not in haystack


# ---- static NAT ------------------------------------------------------------------------


def fake_cloud():
    return json.loads((Path(get_settings().workspace_root) / ".fake-cloudstack.json").read_text())


def test_static_nat_shows_in_the_plan_gets_an_address_and_is_released_on_destroy(alice):
    project = alice.submit("gw", topology("static-nat")).json()
    drain()
    job = alice.get(f"/projects/{project['id']}").json()["job"]
    assert {"address": "static_nat.gateway-ip", "action": "create"} in job["plan"]["changes"]
    alice.post(f"/jobs/{job['id']}/approve")
    drain()

    running = alice.get(f"/projects/{project['id']}").json()
    nat = running["outputs"]["static_nats"]["gateway-ip"]
    assert nat["machine"] == "gateway" and nat["address"].startswith("198.51.100.")
    assert {e["hint"] for e in running["outputs"]["endpoints"]} == {
        f"ssh ubuntu@{nat['address']}",
        f"https://{nat['address']}",
    }
    assert len(fake_cloud()["ips"]) == 1

    alice.delete(f"/projects/{project['id']}")
    drain()
    assert alice.get(f"/projects/{project['id']}").json()["status"] == "destroyed"
    assert fake_cloud()["ips"] == {}, "an address the API acquired must not outlive the project"


def test_static_nat_is_rebuilt_when_its_rules_or_machine_change(alice):
    project = alice.deploy("gw", topology("static-nat"))
    before = project["outputs"]["static_nats"]["gateway-ip"]["address"]
    raw = project["topology"]
    raw["nodes"][2]["ports"].append({"protocol": "tcp", "public_port": 8443, "private_port": 8443, "cidr": "0.0.0.0/0"})
    alice.put(f"/projects/{project['id']}", json={"name": "gw", "topology": raw})
    drain()
    job = alice.get(f"/projects/{project['id']}").json()["job"]
    assert {"address": "static_nat.gateway-ip", "action": "replace"} in job["plan"]["changes"]
    alice.post(f"/jobs/{job['id']}/approve")
    drain()
    after = alice.get(f"/projects/{project['id']}").json()
    assert after["status"] == "running" and len(fake_cloud()["ips"]) == 1
    assert [r["port"] for r in next(iter(fake_cloud()["ips"].values()))["rules"]] == [22, 443, 8443]
    assert before


def test_a_refused_static_nat_address_fails_the_run_with_the_real_reason(alice, monkeypatch):
    project = alice.submit("gw", topology("static-nat")).json()
    drain()
    job = alice.get(f"/projects/{project['id']}").json()["job"]
    set_failure(monkeypatch, "reconcile")
    alice.post(f"/jobs/{job['id']}/approve")
    drain()
    after = alice.get(f"/projects/{project['id']}").json()
    assert after["status"] == "failed" and "source NAT address" in after["job"]["error"]


# ---- lifetime ---------------------------------------------------------------------------


def expire(project_id):
    with db.session() as s:
        s.get(Project, project_id).expires_at = now() - timedelta(minutes=1)


def test_projects_get_a_lifetime_and_are_destroyed_when_it_runs_out(alice):
    project = alice.deploy(ttl_hours=24)
    assert project["ttl_hours"] == 24 and project["expires_at"]
    assert reap_expired() == 0

    expire(project["id"])
    assert reap_expired() == 1
    assert reap_expired() == 0, "already queued"
    drain()
    after = alice.get(f"/projects/{project['id']}").json()
    assert after["status"] == "destroyed" and after["job"]["requested_by"] == "system:reaper"
    assert not workspace(project["id"]).exists()
    assert "project.expired" in actions()


def test_extending_is_capped_by_policy(alice):
    project = alice.deploy(ttl_hours=24)
    r = alice.post(f"/projects/{project['id']}/extend", json={"hours": 24 * 20})
    from datetime import datetime

    left = datetime.fromisoformat(r.json()["expires_at"].rstrip("Z")) - now()
    assert timedelta(hours=167) < left <= timedelta(hours=168)
    assert alice.submit("too-long", topology("single-web"), ttl_hours=999).status_code == 422


def test_default_lifetime_comes_from_policy(alice):
    assert alice.submit().json()["ttl_hours"] == 72


# ---- machines ------------------------------------------------------------------------------


def test_machine_controls_and_console(alice):
    project = alice.deploy()
    pid = project["id"]
    assert {(v["name"], v["state"]) for v in alice.get(f"/projects/{pid}/vms").json()} == {
        ("web", "Running"),
        ("db", "Running"),
    }
    assert alice.post(f"/projects/{pid}/vms/web/stop").json()["state"] == "Stopped"
    assert {v["name"]: v["state"] for v in alice.get(f"/projects/{pid}/vms").json()}["web"] == "Stopped"
    assert alice.post(f"/projects/{pid}/vms/web/start").json()["state"] == "Running"
    assert alice.post(f"/projects/{pid}/vms/web/melt").status_code == 400
    assert alice.post(f"/projects/{pid}/vms/ghost/stop").status_code == 404
    assert "url" in alice.get(f"/projects/{pid}/vms/web/console").json()
    assert {"machine.stop", "machine.start", "machine.console"} <= set(actions())


def test_an_instructor_acting_on_a_students_machine_is_recorded_as_the_instructor(alice, prof):
    project = alice.deploy()
    assert prof.post(f"/projects/{project['id']}/vms/web/reboot").status_code == 200
    with db.session() as s:
        event = s.query(AuditEvent).filter(AuditEvent.action == "machine.reboot").one()
        assert event.actor == "prof" and event.project_id == project["id"]


# ---- logs, audit, metrics ---------------------------------------------------------------------


def sse(text):
    """Parse an SSE body into (event, id, data) tuples."""
    events = []
    for block in text.replace("\r\n", "\n").strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.split("\n") if ": " in line)
        if fields:
            events.append((fields.get("event"), fields.get("id"), fields.get("data")))
    return events


def test_the_log_stream_replays_and_resumes_from_last_event_id(alice):
    project = alice.deploy()
    job_id = project["job"]["id"]
    events = sse(alice.get(f"/jobs/{job_id}/stream").text)
    logs = [e for e in events if e[0] == "log"]
    assert [int(e[1]) for e in logs] == list(range(1, len(logs) + 1)), "every line, in order, numbered"
    assert events[-1] == ("end", None, "succeeded")
    assert any("Apply complete" in e[2] for e in logs)

    resumed = sse(alice.c.get(f"/jobs/{job_id}/stream", headers={**alice.h, "Last-Event-ID": "5"}).text)
    assert [int(e[1]) for e in resumed if e[0] == "log"] == list(range(6, len(logs) + 1))


def test_the_stream_stops_at_the_approval_gate(alice):
    project = alice.submit().json()
    drain()
    events = sse(alice.get(f"/jobs/{project['job']['id']}/stream").text)
    assert events[-1] == ("end", None, "awaiting_approval")
    assert any(e[2] == "plan ready, waiting for approval" for e in events)


def test_the_audit_trail_tells_the_whole_story(alice):
    project = alice.deploy()
    alice.delete(f"/projects/{project['id']}")
    drain()
    trail = [e["action"] for e in reversed(alice.get(f"/audit?project_id={project['id']}").json())]
    assert trail == [
        "project.created",
        "plan.approved",
        "deploy.succeeded",
        "project.destroy_requested",
        "destroy.succeeded",
    ]
    assert "identity.provisioned" in actions()


def test_metrics_endpoint(alice, client, monkeypatch):
    alice.deploy()
    raw = topology("single-web")
    raw["nodes"][2]["ports"][1]["cidr"] = "0.0.0.0/0"
    alice.submit("blocked", raw)
    body = client.get("/metrics").text
    assert 'dc_jobs_total{kind="deploy",result="succeeded"}' in body
    assert 'dc_projects{status="running"} 1.0' in body
    assert 'dc_policy_denials_total{rule="exposure.admin_ports_open_to_world"}' in body
    assert 'dc_job_stage_seconds_count{kind="deploy",stage="apply"}' in body

    monkeypatch.setenv("METRICS_TOKEN", "scrape-me")
    get_settings.cache_clear()
    assert client.get("/metrics").status_code == 401
    assert client.get("/metrics", headers={"Authorization": "Bearer scrape-me"}).status_code == 200


# ---- odds and ends ---------------------------------------------------------------------------


def test_ssh_key_on_the_profile_reaches_the_machines(alice):
    assert alice.put("/me/ssh-key", json={"public_key": "garbage"}).status_code == 422
    assert alice.put("/me/ssh-key", json={"public_key": SSH_KEY}).json()["has_ssh_key"] is True
    project = alice.submit().json()
    hcl = alice.get(f"/projects/{project['id']}/terraform").json()["main.tf"]
    assert SSH_KEY in hcl and "keypair          = cloudstack_ssh_keypair.owner.name" in hcl


def test_destroying_something_that_was_never_built(alice):
    project = alice.submit().json()
    drain()
    alice.post(f"/jobs/{project['job']['id']}/cancel")
    assert alice.delete(f"/projects/{project['id']}").status_code == 200
    drain()
    assert alice.get(f"/projects/{project['id']}").json()["status"] == "destroyed"
    assert alice.submit().status_code == 201, "the name is free again"


def test_catalog_lists_templates_and_the_users_limits(alice, prof):
    cat = alice.get("/catalog").json()
    assert [t["id"] for t in cat["templates"]] == ["load-balanced", "single-web", "static-nat", "two-tier"]
    assert cat["policy"]["quota"]["machines"] == 6 and cat["dry_run"] is True
    assert prof.get("/catalog").json()["policy"]["quota"]["machines"] == 30


def test_layout_is_stored_but_is_not_part_of_the_contract(alice):
    project = alice.submit(layout={"web": {"x": 10, "y": 20}}).json()
    assert project["layout"] == {"web": {"x": 10.0, "y": 20.0}}
    with db.session() as s:
        assert "layout" not in s.get(Job, project["job"]["id"]).topology


# ---- the live worker loop ---------------------------------------------------------------------


def wait_for(api, project_id, statuses, timeout=15.0):
    import time

    deadline = time.time() + timeout
    while time.time() < deadline:
        project = api.get(f"/projects/{project_id}").json()
        if project["status"] in statuses:
            return project
        time.sleep(0.05)
    raise AssertionError(f"still {project['status']} after {timeout}s")


def test_the_in_process_worker_runs_jobs_without_being_driven(monkeypatch):
    """Every other test drives the worker by hand. This one starts the app
    the way production does and only talks HTTP."""
    from fastapi.testclient import TestClient

    from app.main import app

    monkeypatch.setenv("WORKER_ENABLED", "true")
    monkeypatch.setenv("WORKER_POLL_SECONDS", "0.02")
    get_settings.cache_clear()
    with TestClient(app) as client:
        alice = Api(client, "alice")
        bob = Api(client, "bob")
        a = alice.submit("live").json()
        b = bob.submit("live", topology("single-web")).json()
        a = wait_for(alice, a["id"], {"awaiting_approval"})
        b = wait_for(bob, b["id"], {"awaiting_approval"})
        alice.post(f"/jobs/{a['job']['id']}/approve")
        bob.post(f"/jobs/{b['job']['id']}/approve")
        assert wait_for(alice, a["id"], {"running", "failed"})["status"] == "running"
        assert wait_for(bob, b["id"], {"running", "failed"})["status"] == "running"
        alice.delete(f"/projects/{a['id']}")
        assert wait_for(alice, a["id"], {"destroyed", "failed"})["status"] == "destroyed"
