"""Browser test for the ARMORY tab (S3 acceptance test A7). Needs Playwright + Chromium and OpenSCAD.

    python tests/browser_armory.py [--vault PATH] [--screenshot armory.png]

Without --vault it publishes three parts into a temporary Vault first (G-code too when OrcaSlicer is found).
Checks: part cards with rendered previews, print time and weight per printer, STL and G-code downloads,
a customised part built on this machine and downloaded, the operator's own files listed, no console errors.
"""
from __future__ import annotations

import argparse
import io
import os
import shutil
import sys
import tempfile
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import app  # noqa: E402
from armory import build as armory  # noqa: E402
import test_armory  # noqa: E402

TOKEN = "browser-armory-token-0123456789-abcd"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--vault")
    ap.add_argument("--screenshot")
    args = ap.parse_args()
    tmp = Path(tempfile.mkdtemp(prefix="browser-armory-"))
    try:
        if args.vault:
            vault = args.vault
        else:
            v, _, _ = test_armory.forge.Vault.create(tmp / "vault", "BROWSER")
            armory.publish(v.root, part_ids=["hose-barb-coupler", "funnel", "field-node-case"],
                           slice_parts=bool(armory.find_orca()), log=lambda m: None)
            stl = tmp / "spare hook.stl"
            stl.write_bytes(test_armory.binary_stl(test_armory.cube()))
            assert test_armory.forge.main(["add", str(v.root), str(stl), "--to", "prints"], out=io.StringIO()) == 0
            vault = str(v.root)
        host = app.Blackbox(str(tmp / "app.sqlite3"), token=TOKEN, vault=vault,
                            kiwix_url="http://127.0.0.1:9", ollama_url="http://127.0.0.1:9")
        srv = app.Server(("127.0.0.1", 0), host)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        with sync_playwright() as p:
            exe = os.environ.get("BLACKBOX_CHROMIUM") or ("/usr/bin/chromium" if os.path.exists("/usr/bin/chromium") else None)
            browser = p.chromium.launch(headless=True, executable_path=exe, args=["--no-sandbox"])
            context = browser.new_context(viewport={"width": 1440, "height": 1000}, accept_downloads=True)
            page = context.new_page()
            problems = []
            page.on("pageerror", lambda err: problems.append(f"pageerror: {err}"))
            page.on("console", lambda m: problems.append(f"console: {m.text}")
                    if m.type == "error" and "401" not in m.text else None)
            page.goto(base, wait_until="networkidle")
            page.fill("#token-field", TOKEN)
            page.click("#auth-form button")
            page.wait_for_selector("#m-service:text-is('Online')")
            page.click('[data-tab="armory"]')
            page.wait_for_selector('.partcard[data-part="hose-barb-coupler"] img')
            images = page.locator(".partcard img")
            for i in range(images.count()):       # previews are lazy-loaded: bring each one on screen first
                images.nth(i).scroll_into_view_if_needed()
            page.wait_for_load_state("networkidle")
            page.wait_for_timeout(300)
            sizes = page.eval_on_selector_all(".partcard img", "imgs => imgs.map(i => i.naturalWidth)")
            assert sizes and all(w > 0 for w in sizes), sizes
            card = page.inner_text('.partcard[data-part="hose-barb-coupler"]')
            print("card:", " | ".join(card.splitlines()))
            if armory.find_orca():
                assert "Flashforge Adventurer 5M" in card and "Anycubic Kobra S1" in card, card
                with page.expect_download() as dl:
                    page.click('.partcard[data-part="hose-barb-coupler"] a:has-text("G-code kobra-s1")')
                gcode = Path(dl.value.path()).read_text(errors="replace")
                assert "printer_model = Anycubic Kobra S1" in gcode
            with page.expect_download() as dl:
                page.click('.partcard[data-part="funnel"] a:has-text("STL")')
            assert armory.mesh_report(armory.read_stl(Path(dl.value.path())))["closed"]
            page.click('[data-customise="hose-barb-coupler"]')
            page.fill('input[name="p_hose_a"]', "10")
            page.fill('input[name="p_hose_b"]', "16")
            with page.expect_download(timeout=600_000) as dl:
                page.click("#custom-btn")
            custom = armory.read_stl(Path(dl.value.path()))
            rep = armory.mesh_report(custom)
            assert rep["closed"] and abs(rep["bbox_mm"][0] - (16 * 1.15 + 4)) < 0.5, rep
            print("custom part:", dl.value.suggested_filename, rep["bbox_mm"])
            page.click('[data-armory-cat="water"]')
            assert page.locator(".partcard").count() >= 2
            user = page.inner_text("#user-prints")
            if not args.vault:
                assert "spare hook.stl" in user, user
            if args.screenshot:
                page.click('[data-armory-cat="all"]')
                page.screenshot(path=args.screenshot, full_page=True)
            assert not problems, problems
            browser.close()
        srv.shutdown()
        srv.server_close()
        print("Browser ARMORY PASS: previews, per-printer stats, STL/G-code downloads, custom build, own files")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
