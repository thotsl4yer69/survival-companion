"""Browser test for the Receiver page (RTL-SDR) against stand-in rtl-sdr tools. Needs Playwright + Chromium.

    python tests/browser_receiver.py [--screenshot receiver.png]

Checks: the page finds the dongle and says it is ready; a preset channel starts rtl_fm and the browser plays the
live audio through Web Audio; the signal meter moves; recording makes a WAV in the list; a band scan draws the
spectrum and its strongest channel can be tuned; aircraft tracking fills the table and the map layer; 433 MHz
sensors list; the driver-missing state walks through Zadig; a phone layout works; nothing leaves this machine
and nothing logs a console error.
"""
from __future__ import annotations

import argparse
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
sys.path.insert(0, str(HERE))
import app  # noqa: E402
from test_maps import map_vault  # noqa: E402
from test_sdr import PLUGGED, fake_tools  # noqa: E402

TOKEN = "browser-receiver-token-0123456789abc"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--screenshot")
    args = ap.parse_args()
    tmp = Path(tempfile.mkdtemp(prefix="browser-rx-"))
    old_env = dict(os.environ)
    try:
        os.environ.update({"BLACKBOX_SDR_DIR": str(fake_tools(tmp / "tools")), "BLACKBOX_STATE_DIR": str(tmp / "state"),
                           "FAKE_SDR_STATE": "ok", "FAKE_SDR_PEAKS": "96100000,103900000"})
        host = app.Blackbox(str(tmp / "app.sqlite3"), token=TOKEN, vault=str(map_vault(tmp)),
                            kiwix_url="http://127.0.0.1:9", ollama_url="http://127.0.0.1:9")
        host.receiver.usb_lister = lambda: list(PLUGGED)
        srv = app.Server(("127.0.0.1", 0), host)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        with sync_playwright() as p:
            exe = os.environ.get("BLACKBOX_CHROMIUM") or ("/usr/bin/chromium" if os.path.exists("/usr/bin/chromium") else None)
            browser = p.chromium.launch(headless=True, executable_path=exe, args=[
                "--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader",
                "--autoplay-policy=no-user-gesture-required"])
            page = browser.new_context(viewport={"width": 1440, "height": 1100}).new_page()
            problems, hosts = [], set()
            page.on("pageerror", lambda err: problems.append(f"pageerror: {err}"))
            page.on("console", lambda m: problems.append(f"console {m.type}: {m.text}")
                    if m.type == "error" and "401" not in m.text and "409" not in m.text else None)
            page.on("request", lambda r: hosts.add(urllib.parse.urlsplit(r.url).hostname))
            page.goto(base, wait_until="networkidle")
            page.fill("#token-field", TOKEN)
            page.click("#auth-form button")
            page.wait_for_selector("#m-service:text-is('Online')")
            page.click('.navitem[data-tab="receiver"]')
            page.wait_for_selector("#rx-state[data-state='ready']", timeout=30_000)
            assert "V4" in page.inner_text("#rx-headline"), page.inner_text("#rx-headline")

            # a preset channel: rtl_fm starts, the browser plays it, the meter moves
            page.click(".chan[title^='476.525']")
            page.wait_for_selector("#rx-now:not([hidden]) #rx-now-freq:has-text('476.525 MHz')")
            page.wait_for_function("rx.audio.ctx && rx.audio.ctx.state === 'running' && rx.audio.next > rx.audio.ctx.currentTime",
                                   timeout=15_000, polling=200)
            page.wait_for_function("parseFloat(document.querySelector('#rx-meter').style.width) > 20", timeout=10_000, polling=200)
            assert "Playing here" in page.inner_text("#rx-now-note")
            assert page.locator(".chan.on").count() == 1

            # record a little, stop, and the WAV is listed
            page.click("#rx-record")
            page.wait_for_selector("#rx-record[aria-pressed='true']")
            page.wait_for_timeout(1500)
            page.click("#rx-record")
            page.wait_for_selector("#rx-recs .record")
            assert "476.5250MHz-nfm.wav" in page.inner_text("#rx-recs")

            # scan FM, then tune the strongest station
            page.select_option("#rx-band", "fm")
            page.click("#rx-scan-btn")
            page.wait_for_selector("#rx-peaks li button", timeout=30_000)
            peaks = page.locator("#rx-peaks li b").all_inner_texts()
            assert "96.1" in peaks and "103.9" in peaks, peaks
            drawn = page.evaluate("""() => { const c = document.querySelector('#rx-spectrum'), g = c.getContext('2d');
                const d = g.getImageData(0, 0, c.width, c.height).data; let n = 0; for (let i = 3; i < d.length; i += 4) if (d[i]) n++; return n; }""")
            assert drawn > 2000, drawn
            page.click("#rx-peaks li button:has-text('96.1')")
            page.wait_for_selector("#rx-now-freq:has-text('96.1 MHz')")
            assert page.input_value("#rx-modesel") == "wfm"

            # aircraft: the table, then the map layer
            page.click("#rx-air-btn")
            page.wait_for_selector("#rx-air td:has-text('KLM1023')", timeout=20_000)
            assert page.locator("#rx-now[hidden]").count() == 1          # listening stopped: one activity at a time
            page.click("#rx-air-btn + [data-goto='navigation']")
            page.wait_for_selector("#vector-map-section:not([hidden]) canvas.maplibregl-canvas", timeout=60_000)
            page.wait_for_function("async () => (await import('/map.js')).state().aircraftCount >= 1", timeout=20_000, polling=500)

            # 433 MHz sensors
            page.click('.navitem[data-tab="receiver"]')
            page.click("#rx-433-btn")
            page.wait_for_selector("#rx-433 .record:has-text('Acurite-Tower')", timeout=20_000)
            page.click("#rx-stop")
            page.wait_for_selector("#rx-mode-chip:text-is('Idle')")

            # a dongle on the Windows TV driver: the page walks through Zadig
            host.receiver.windows = True
            host.receiver.usb_lister = lambda: [dict(PLUGGED[0], driver="RTL2832UBDA", driver_ok=False)]
            page.click("#rx-check")
            page.wait_for_selector("#rx-state[data-state='driver'] #rx-steps li")
            steps = page.inner_text("#rx-steps")
            assert "Zadig" in steps and "Interface 0" in steps, steps
            host.receiver.windows = os.name == "nt"
            host.receiver.usb_lister = lambda: list(PLUGGED)
            page.click("#rx-check")
            page.wait_for_selector("#rx-state[data-state='ready']")

            # phone
            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_timeout(300)
            width = page.evaluate("document.documentElement.scrollWidth")
            wide = page.evaluate("""() => [...document.querySelectorAll('#receiver *')].filter(e => e.getBoundingClientRect().right > 392
                && e.offsetParent !== null).slice(0, 6).map(e => e.tagName + '#' + e.id + '.' + e.className + ' ' + Math.round(e.getBoundingClientRect().right))""")
            assert width <= 392, f"page scrolls sideways on a phone ({width}px): {wide}"
            if args.screenshot:
                page.set_viewport_size({"width": 1440, "height": 1100})
                page.click(".chan[title^='476.525']")
                page.wait_for_selector("#rx-now:not([hidden])")
                page.wait_for_timeout(1200)
                page.locator("#receiver").screenshot(path=args.screenshot)
            assert hosts <= {"127.0.0.1"}, f"requests left this machine: {hosts}"
            assert not problems, problems
            browser.close()
        host.receiver.stop()
        srv.shutdown()
        srv.server_close()
        print("Browser receiver PASS: ready state, live audio, meter, recording, scan and tune, aircraft table and map, "
              "433 MHz sensors, Zadig guidance, phone, loopback only, no errors")
        return 0
    finally:
        os.environ.clear()
        os.environ.update(old_env)
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
