#!/usr/bin/env python3
"""Render every starter template to HCL so `terraform validate` can check it
against the real provider schema. Used by CI and by `make validate-hcl`.

    python scripts/render_samples.py build/samples
"""

from __future__ import annotations

import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.generator import MAIN_TF, RenderContext, render  # noqa: E402
from app.schema import Topology  # noqa: E402

KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIJ3example0000000000000000000000000000000000 ci@example"


def main() -> int:
    out = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "build/samples")
    templates = sorted((ROOT / "backend/app/templates").glob("*.json"))
    for path in templates:
        tpl = json.loads(path.read_text())
        ctx = RenderContext(
            project="sample",
            zone="zone1",
            template="ubuntu-22.04-cloudinit",
            service_offering="Small Instance",
            network_offering="DefaultIsolatedNetworkOfferingWithSourceNatService",
            disk_offering="Custom",
            ssh_public_key=KEY,
        )
        target = out / tpl["id"]
        target.mkdir(parents=True, exist_ok=True)
        (target / MAIN_TF).write_text(render(Topology.model_validate(tpl["topology"]), ctx))
        print(f"rendered {target / MAIN_TF}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
