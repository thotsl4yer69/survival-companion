"""Browser test for the offline vector map (S4 acceptance test M4). Needs Playwright + Chromium.

    python tests/browser_map.py                     # tests/fixtures/maps/longgully_z10-13.pmtiles in a temp Vault
    python tests/browser_map.py --vault PATH --screenshot map.png

Checks: the Map page stacks every Vault map into one (two sources, one background); MapLibre draws it (WebGL
canvas with drawn pixels, every tile loaded); the pointer readout gives an MGA grid reference; place search and
"nearest hospital" answer from the offline index; a result can be saved as a waypoint; clicking the map drops a
pin that can set your position; measuring adds up a line; the light map keeps the overlays; a phone keeps a
usable map; every request stays on this machine and nothing logs a console error.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import urllib.parse
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import app  # noqa: E402

TOKEN = "browser-map-token-0123456789-abcdefgh"
FIXTURE = HERE / "fixtures" / "maps" / "longgully_z10-13.pmtiles"


def fixture_vault(root: Path) -> Path:
    """The Bendigo fixture plus a lower-zoom copy of it: two maps the page must stack into one."""
    sys.path.insert(0, str(HERE))
    from test_maps import map_vault
    return map_vault(root)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--vault")
    ap.add_argument("--screenshot")
    args = ap.parse_args()
    tmp = Path(tempfile.mkdtemp(prefix="browser-map-"))
    try:
        vault = args.vault or str(fixture_vault(tmp))
        host = app.Blackbox(str(tmp / "app.sqlite3"), token=TOKEN, vault=vault,
                            kiwix_url="http://127.0.0.1:9", ollama_url="http://127.0.0.1:9")
        srv = app.Server(("127.0.0.1", 0), host)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        with sync_playwright() as p:
            exe = os.environ.get("BLACKBOX_CHROMIUM") or ("/usr/bin/chromium" if os.path.exists("/usr/bin/chromium") else None)
            browser = p.chromium.launch(headless=True, executable_path=exe,
                                        args=["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
            page = browser.new_context(viewport={"width": 1440, "height": 1100}).new_page()
            problems, hosts = [], set()
            page.on("pageerror", lambda err: problems.append(f"pageerror: {err}"))
            page.on("console", lambda m: problems.append(f"console {m.type}: {m.text}")
                    if m.type == "error" and "401" not in m.text else None)
            page.on("request", lambda r: hosts.add(urllib.parse.urlsplit(r.url).hostname))
            page.goto(base, wait_until="networkidle")
            page.fill("#token-field", TOKEN)
            page.click("#auth-form button")
            page.wait_for_selector("#m-service:text-is('Online')")
            if not args.vault:
                page.evaluate("""async (t) => { await fetch('/api/waypoints', {method: 'POST', headers:
                    {'Authorization': 'Bearer ' + t, 'Content-Type': 'application/json'}, body: JSON.stringify(
                    {name: 'Long Gully water tank', latitude: -36.755, longitude: 144.265, category: 'water', notes: ''})}); }""", TOKEN)
                page.click("#refresh-btn")
                page.wait_for_load_state("networkidle")
            page.click('.navitem[data-tab="navigation"]')
            page.wait_for_selector("#vector-map-section:not([hidden]) canvas.maplibregl-canvas", timeout=60_000)
            page.wait_for_selector("#map-status:has-text('MB')", timeout=120_000)
            state = lambda: page.evaluate("async () => (await import('/map.js')).state()")
            info = state()
            assert info and info["loaded"] and info["tilesLoaded"] and info["overlay"], info
            if not args.vault:
                assert info["sources"] == 2 and info["layers"] > 100, info      # both maps stacked, one background
            from PIL import Image
            def colours():
                shot = Image.open(io.BytesIO(page.locator("#vector-map").screenshot())).convert("RGB").resize((240, 180))
                return len({(r >> 4, g >> 4, b >> 4) for r, g, b in zip(*[iter(shot.tobytes())] * 3)})
            pixels = colours()
            assert pixels > 8, f"map canvas looks blank ({pixels} colours)"
            box = page.locator("#vector-map").bounding_box()
            page.mouse.move(box["x"] + box["width"] * 0.7, box["y"] + box["height"] * 0.4)
            page.wait_for_selector("#map-readout:has-text('MGA zone 55')")

            # place search once the index is built (in the background, from the same maps)
            page.wait_for_function("""async (t) => { const r = await fetch('/api/places/status', {headers: {Authorization: 'Bearer ' + t}});
                const s = await r.json(); return s.ready && s.state !== 'building'; }""", arg=TOKEN, timeout=120_000, polling=500)
            page.fill("#place-q", "bendigo health")
            page.click("#place-form button")
            page.wait_for_selector("#map-results li")
            assert "Bendigo Health" in page.inner_text("#map-results li:first-child")
            page.wait_for_selector(".bb-popup button[data-save-place]")
            page.click(".bb-popup button[data-save-place]")
            assert page.input_value('#waypoint-form input[name="name"]') == "Bendigo Health"
            assert abs(float(page.input_value('#waypoint-form input[name="latitude"]')) + 36.76) < 0.05

            # nearest help from the map centre
            page.click('#nearby button[data-near="hospital"]')
            page.wait_for_selector("#map-side-title:has-text('Hospital or clinic')")
            dists = page.locator("#map-results .dist").all_inner_texts()
            assert dists and all(("km" in d or " m" in d) for d in dists), dists
            assert state()["resultCount"] >= 1
            page.click("#map-side-close")
            assert state()["resultCount"] == 0

            # click an empty spot: a pin with "I am here", which sets the position
            page.evaluate("async () => (await import('/map.js')).closePopup()")
            page.mouse.click(box["x"] + box["width"] * 0.85, box["y"] + box["height"] * 0.85)
            page.wait_for_selector(".bb-popup button[data-set-me]")
            lat = float(page.input_value('#waypoint-form input[name="latitude"]'))
            page.click(".bb-popup button[data-set-me]")
            page.wait_for_selector("#map-position:has-text('set by hand')")
            assert state()["me"] == 1 and abs(lat) > 30

            # measuring
            page.click("#measure-btn")
            page.mouse.click(box["x"] + box["width"] * 0.3, box["y"] + box["height"] * 0.5)
            page.mouse.click(box["x"] + box["width"] * 0.6, box["y"] + box["height"] * 0.5)
            page.wait_for_selector("#measure-total:has-text('2 points')")
            measured = page.inner_text("#measure-total")
            page.click("#measure-done")
            assert page.locator("#measure-bar[hidden]").count() == 1

            # light map keeps the overlays
            page.click("#flavor-btn")
            page.wait_for_function("async () => { const s = (await import('/map.js')).state(); return s.flavor === 'light' && s.overlay && s.loaded; }",
                                   timeout=60_000, polling=300)
            assert colours() > 8
            page.click("#flavor-btn")

            # waypoint list: distance from you, and Show on map
            page.wait_for_selector("#waypoint-list :text('from you')")
            page.click("#waypoint-list [data-show-wp]")

            # a phone keeps a usable map
            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_timeout(400)
            h = page.locator("#vector-map").bounding_box()["height"]
            assert h > 300, h
            page.set_viewport_size({"width": 1440, "height": 1100})
            info = state()
            print(f"map: {info['sources']} maps stacked, {info['layers']} layers, {pixels} colours; "
                  f"search, nearest, pin, position, measure ({measured}), light map OK")
            if args.screenshot:
                page.locator("#vector-map-section").screenshot(path=args.screenshot)
            assert hosts <= {"127.0.0.1"}, f"requests left this machine: {hosts}"
            assert not problems, problems
            browser.close()
        srv.shutdown()
        srv.server_close()
        print("Browser map PASS: stacked offline maps, search, nearest help, position, measure, light map, phone, loopback only, no errors")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
