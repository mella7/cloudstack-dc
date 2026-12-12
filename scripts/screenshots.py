#!/usr/bin/env python3
"""Re-render the screenshots in docs/img and the README's demo.gif.

The tour runs in the dark theme; running-light.png is the one light copy,
for the README's <picture> to show readers on a light GitHub.

Drives the real UI in a headless browser against a dry-run portal, so the
pictures always match the code. Start from an empty portal, or the project
list will not look like a first visit:

    make clean && make dev-api      # one shell
    make dev-web                    # another
    pip install playwright pillow && python -m playwright install chromium
    python scripts/screenshots.py

Any Chromium-based browser works instead of the downloaded one:

    python scripts/screenshots.py --browser /usr/bin/brave-browser
"""

from __future__ import annotations

import argparse
import io
from pathlib import Path

from PIL import Image
from playwright.sync_api import Page, sync_playwright

OUT = Path(__file__).resolve().parent.parent / "docs" / "img"
W, H = 1440, 900
GIF_SIZE = (1080, 675)


class Camera:
    def __init__(self, page: Page, out: Path):
        self.page = page
        self.out = out
        self.frames: list[tuple[Image.Image, int]] = []

    def shot(self, name: str | None = None, hold: int = 0, settle: int = 500) -> None:
        """Save a screenshot as docs/img/<name>.png, and keep it as a GIF
        frame shown for `hold` milliseconds when hold is set."""
        self.page.wait_for_timeout(settle)
        png = self.page.screenshot()
        if name:
            (self.out / f"{name}.png").write_bytes(png)
            print(f"  {name}.png")
        if hold:
            frame = Image.open(io.BytesIO(png)).convert("RGB").resize(GIF_SIZE, Image.LANCZOS)
            self.frames.append((frame, hold))

    def gif(self, path: Path) -> None:
        if not self.frames:
            return
        # One shared palette keeps the frames from flickering against each other.
        sheet = Image.new("RGB", (GIF_SIZE[0], GIF_SIZE[1] * len(self.frames)))
        for i, (frame, _) in enumerate(self.frames):
            sheet.paste(frame, (0, GIF_SIZE[1] * i))
        palette = sheet.quantize(colors=128, method=Image.Quantize.MEDIANCUT)
        frames = [f.quantize(palette=palette, dither=Image.Dither.NONE) for f, _ in self.frames]
        frames[0].save(
            path,
            save_all=True,
            append_images=frames[1:],
            duration=[hold for _, hold in self.frames],
            loop=0,
            optimize=True,
        )
        print(f"  {path.name}, {len(frames)} frames, {path.stat().st_size // 1024} KB")


def tour(page: Page, cam: Camera, url: str, name: str) -> None:
    page.goto(url)
    cam.shot("login", settle=1200)

    page.get_by_role("button", name="alice").click()
    page.get_by_role("heading", name="Projects").wait_for()
    cam.shot("templates", settle=1000)

    page.get_by_role("button", name="Two-tier application").first.click()
    page.locator(".react-flow__node").first.wait_for()
    page.get_by_label("Project name").fill(name)
    page.locator(".react-flow__node").filter(has_text="web").first.click()
    cam.shot("designer", hold=1600, settle=900)

    # Open RDP to the world and let policy say what it thinks of that.
    page.get_by_label("Outside").fill("3389")
    page.get_by_label("Machine", exact=True).fill("3389")
    page.get_by_role("button", name="Open port", exact=True).click()
    page.locator(".checks li").filter(has_text="3389").first.wait_for()
    cam.shot("guardrail", hold=2600, settle=700)
    page.get_by_label("Close port 3389").click()
    page.locator(".checks li").filter(has_text="Ready to plan").wait_for()
    cam.shot(hold=1000, settle=500)

    page.get_by_role("button", name="Plan changes").click()
    page.get_by_role("button", name="Approve and apply").wait_for(timeout=60_000)
    cam.shot(hold=1400, settle=700)
    page.locator(".plan li").filter(has_text="cloudstack_instance.db").hover()
    cam.shot("plan", hold=2200, settle=400)

    page.get_by_role("button", name="Approve and apply").click()
    page.locator(".react-flow__edge.live").first.wait_for(timeout=30_000)
    cam.shot("applying", hold=900, settle=700)
    for _ in range(3):
        cam.shot(hold=700, settle=600)

    page.locator(".statusline").get_by_text("Running", exact=True).wait_for(timeout=120_000)
    cam.shot("running", hold=3000, settle=2500)
    # The same screen in the light theme, for readers on a light GitHub.
    page.emulate_media(color_scheme="light")
    cam.shot("running-light", settle=600)
    page.emulate_media(color_scheme="dark")
    page.get_by_role("tab", name="Machines").click()
    cam.shot("machines", settle=800)
    page.get_by_role("tab", name="Terraform").click()
    page.locator("pre.code").filter(has_text="resource").wait_for()
    cam.shot("terraform", settle=600)

    page.get_by_role("button", name="Back", exact=True).click()
    page.get_by_role("button", name="Sign out").click()
    page.get_by_role("button", name="carol").click()
    nav = page.get_by_role("navigation", name="Sections")
    nav.get_by_role("button", name="Activity").click()
    page.get_by_role("heading", name="Who holds what").wait_for()
    cam.shot("activity", settle=1000)

    # Connect a second CloudStack cloud and an OpenStack one, as an admin.
    nav.get_by_role("button", name="Clouds").click()
    page.get_by_role("heading", name="Clouds").wait_for()
    connect(
        page,
        "openstack",
        "openstack-zurich",
        {
            "Identity URL": "https://keystone.example.com:5000/v3",
            "Region": "RegionOne",
            "Project": "platform",
            "User domain": "Default",
            "Username": "cloudstack-dc",
            "Password": "example-password",
        },
    )
    connect(
        page,
        "cloudstack",
        "datacenter-2",
        {
            "API URL": "https://cloud2.example.com/client/api",
            "Zone": "zone2",
            "Admin API key": "example-admin-key",
            "Admin secret key": "example-admin-secret",
        },
        shot=cam,
    )
    page.locator(".cloud-row").filter(has_text="datacenter-2").wait_for()
    cam.shot("clouds", settle=800)


def connect(page: Page, provider: str, name: str, fields: dict[str, str], shot: Camera | None = None) -> None:
    page.get_by_role("button", name="Connect a cloud").click()
    page.locator(f".provider input[value={provider}]").check(force=True)
    page.get_by_label("Name in the portal").fill(name)
    for label, value in fields.items():
        page.get_by_label(label, exact=True).fill(value)
    page.get_by_role("button", name="Test connection").click()
    page.get_by_role("status").wait_for()
    if shot:
        shot.shot("connect", settle=500)
    page.get_by_role("button", name="Save connection").click()
    page.locator(".dialog").wait_for(state="detached")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--url", default="http://localhost:5173/")
    parser.add_argument("--browser", help="path to a Chromium-based browser to use instead of Playwright's")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.browser) if args.browser else p.chromium.launch()
        page = browser.new_page(viewport={"width": W, "height": H}, color_scheme="dark")
        cam = Camera(page, args.out)
        print(f"writing to {args.out}")
        tour(page, cam, args.url, "shop-demo")
        cam.gif(args.out / "demo.gif")
        browser.close()


if __name__ == "__main__":
    main()
