from __future__ import annotations

import asyncio
import copy
import json
from pathlib import Path

import pytest

TEMPLATES = Path(__file__).resolve().parent.parent / "app" / "templates"
SSH_KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIJ3example0000000000000000000000000000000000 alice@laptop"


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("DRY_RUN", "true")
    monkeypatch.setenv("DRY_RUN_DELAY", "0")
    monkeypatch.setenv("DRY_RUN_FAIL_AT", "")
    monkeypatch.setenv("WORKER_ENABLED", "false")
    monkeypatch.setenv("WORKSPACE_ROOT", str(tmp_path / "workspaces"))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/test.db")
    monkeypatch.setenv("CLOUDSTACK_API_KEY", "ADMINKEY-do-not-leak")
    monkeypatch.setenv("CLOUDSTACK_SECRET_KEY", "ADMINSECRET-do-not-leak")
    monkeypatch.setenv("IDENTITY_MODE", "per_user")

    from app import db
    from app.config import get_settings
    from app.routes import auth

    get_settings.cache_clear()
    db.reset_engine()
    auth._FAILURES.clear()
    yield
    get_settings.cache_clear()
    db.reset_engine()


def template(name: str) -> dict:
    return copy.deepcopy(json.loads((TEMPLATES / f"{name}.json").read_text()))


def topology(name: str = "two-tier") -> dict:
    return template(name)["topology"]


def drain() -> int:
    """Run the worker until nothing is claimable. Jobs parked for approval
    stay parked, exactly as they would with a live worker."""
    from app.worker import Worker

    return asyncio.run(Worker().drain())


class Api:
    """A signed-in client plus the handful of flows every test needs."""

    def __init__(self, client, username: str = "alice"):
        self.c = client
        self.username = username
        r = client.post("/auth/login", json={"username": username, "password": username})
        assert r.status_code == 200, r.text
        self.h = {"Authorization": f"Bearer {r.json()['token']}"}

    def get(self, path, **kw):
        return self.c.get(path, headers=self.h, **kw)

    def post(self, path, **kw):
        return self.c.post(path, headers=self.h, **kw)

    def put(self, path, **kw):
        return self.c.put(path, headers=self.h, **kw)

    def delete(self, path, **kw):
        return self.c.delete(path, headers=self.h, **kw)

    def submit(self, name="demo", topo=None, **extra):
        return self.post("/projects", json={"name": name, "topology": topo or topology(), **extra})

    def deploy(self, name="demo", topo=None, **extra) -> dict:
        """Submit, plan, approve, apply. Returns the running project."""
        r = self.submit(name, topo, **extra)
        assert r.status_code == 201, r.text
        project = r.json()
        drain()
        job = self.get(f"/projects/{project['id']}").json()["job"]
        assert job["status"] == "awaiting_approval", job
        assert self.post(f"/jobs/{job['id']}/approve").status_code == 200
        drain()
        return self.get(f"/projects/{project['id']}").json()


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        yield c


@pytest.fixture
def alice(client):
    return Api(client, "alice")


@pytest.fixture
def bob(client):
    return Api(client, "bob")


@pytest.fixture
def carol(client):
    """The demo admin."""
    return Api(client, "carol")
