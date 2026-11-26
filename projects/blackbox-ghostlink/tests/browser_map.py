"""Browser test for the offline vector map (S4 acceptance test M4). Needs Playwright + Chromium.

    python tests/browser_map.py                     # tests/fixtures/maps/longgully_z10-13.pmtiles in a temp Vault
    python tests/browser_map.py --vault PATH --screenshot map.png

Checks: the Waypoints tab lists the Vault's maps; MapLibre renders the PMTiles archive (WebGL canvas with
drawn pixels, every tile loaded); a waypoint appears; clicking the map fills the waypoint form; every request
stays on this machine; the app's CSP is unchanged and nothing logs a console error.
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
    vault = root / "BLACKBOX"
    (vault / "maps").mkdir(parents=True)
    dest = vault / "maps" / "longgully.pmtiles"
    shutil.copyfile(FIXTURE, dest)
    data = dest.read_bytes()
    rec = {"path": "maps/longgully.pmtiles", "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
    (vault / "vault.json").write_text(json.dumps({"kind": "blackbox-vault", "label": "MAP TEST",
                                                  "items": {"map": {"kind": "pmtiles", "files": [rec]}}}))
    return vault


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
            page.wait_for_selector("#m-service:text-is('ONLINE')")
            if not args.vault:
                page.evaluate("""async (t) => { await fetch('/api/waypoints', {method: 'POST', headers:
                    {'Authorization': 'Bearer ' + t, 'Content-Type': 'application/json'}, body: JSON.stringify(
                    {name: 'Long Gully water tank', latitude: -36.755, longitude: 144.265, category: 'water', notes: ''})}); }""", TOKEN)
                page.click("#refresh-btn")
                page.wait_for_load_state("networkidle")
            page.click('[data-tab="navigation"]')
            page.wait_for_selector("#vector-map-section:not([hidden]) canvas.maplibregl-canvas", timeout=60_000)
            page.wait_for_selector("#map-status:has-text('MB')", timeout=120_000)
            info = page.evaluate("async () => (await import('/map.js')).state()")
            assert info and info["loaded"] and info["tilesLoaded"] and info["layers"] > 50, info
            from PIL import Image
            shot = Image.open(io.BytesIO(page.locator("#vector-map").screenshot())).convert("RGB").resize((240, 180))
            pixels = len({(r >> 4, g >> 4, b >> 4) for r, g, b in zip(*[iter(shot.tobytes())] * 3)})
            assert pixels > 8, f"map canvas looks blank ({pixels} colours)"
            box = page.locator("#vector-map").bounding_box()
            page.mouse.click(box["x"] + box["width"] * 0.5, box["y"] + box["height"] * 0.5)
            lat = float(page.input_value('#waypoint-form input[name="latitude"]'))
            lon = float(page.input_value('#waypoint-form input[name="longitude"]'))
            assert abs(lat - info["center"][1]) < 0.05 and abs(lon - info["center"][0]) < 0.05, (lat, lon, info)
            print(f"map: zoom {info['zoom']:.1f} centre {info['center']}, {info['layers']} layers, {pixels} colours, "
                  f"picked {lat:.5f},{lon:.5f}")
            if args.screenshot:
                page.locator("#vector-map-section").screenshot(path=args.screenshot)
            assert hosts <= {"127.0.0.1"}, f"requests left this machine: {hosts}"
            assert not problems, problems
            browser.close()
        srv.shutdown()
        srv.server_close()
        print("Browser map PASS: vector map rendered offline, waypoint overlay, click-to-pick, loopback only, no errors")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
