"""Browser test for the v0.5.1+ UX fixes, against fake kiwix-serve/Ollama and a test Vault.

Covers: the Needs-attention deck and quick ask, the two-phase answer from the deck, cited-first sources,
markdown rendering of notes (reader and previews), building the ARMORY part library from the app (real
OpenSCAD when installed, else a stand-in build), the empty-map guidance, the phone tab strip and the
metric captions. Run: BLACKBOX_CHROMIUM=/usr/bin/google-chrome python3 tests/browser_ux.py [--shots DIR]
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import urllib.request
from pathlib import Path
from unittest import mock

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
import app  # noqa: E402
import test_library as fakes  # noqa: E402

TOKEN = "browser-ux-token-0123456789-abcdefgh"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--shots", default=None, help="save screenshots in this folder")
    args = ap.parse_args()
    shots = Path(args.shots) if args.shots else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="browser-ux-"))
    servers = []
    patches = []
    try:
        vault = fakes.build_vault(tmp)
        k, o = fakes.serve(fakes.FakeKiwix), fakes.serve(fakes.FakeOllama)
        servers += [k, o]
        fakes.FakeOllama.stream_delay = 0.3
        real_openscad = bool(app.armory.find_openscad())
        if not real_openscad:            # stand-in build: same progress calls, no files
            def fake_publish(vault_root, *, slice_parts, log, progress):
                parts = app.armory.load_parts()
                for i, pid in enumerate(sorted(parts)):
                    progress({"done": i, "total": len(parts), "part": pid, "title": parts[pid]["title"], "slicing": False})
                    log(f"  {pid}: stand-in")
                    threading.Event().wait(0.15)
                progress({"done": len(parts), "total": len(parts), "part": "", "title": "", "slicing": False})
                return 0
            patches = [mock.patch.object(app.armory, "find_openscad", return_value="/usr/bin/openscad"),
                       mock.patch.object(app.armory, "publish", side_effect=fake_publish)]
            for p in patches:
                p.start()
        host = app.Blackbox(str(tmp / "app.sqlite3"), token=TOKEN, vault=str(vault),
                            kiwix_url=f"http://127.0.0.1:{k.server_address[1]}",
                            ollama_url=f"http://127.0.0.1:{o.server_address[1]}")
        srv = app.Server(("127.0.0.1", 0), host)
        servers.append(srv)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

        def post(path, body):
            req = urllib.request.Request(base + path, json.dumps(body).encode(),
                                         {"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json"})
            opener.open(req, timeout=10).read()

        today = datetime.date.today()
        post("/api/supplies", {"name": "Drinking water", "quantity": 18, "unit": "L", "minimum": 40})
        post("/api/supplies", {"name": "AA batteries", "quantity": 24, "unit": "ea", "minimum": 12,
                               "expiry": (today + datetime.timedelta(days=12)).isoformat()})
        post("/api/supplies", {"name": "Wound dressings", "quantity": 4, "unit": "ea", "minimum": 2,
                               "expiry": (today - datetime.timedelta(days=3)).isoformat()})
        post("/api/supplies", {"name": "Rice", "quantity": 8, "unit": "kg", "minimum": 5,
                               "expiry": (today + datetime.timedelta(days=200)).isoformat()})
        post("/api/notes", {"title": "Generator test", "body": "Ran **20 min** under load. Fuel 3/4."})
        post("/api/waypoints", {"name": "Rally point", "latitude": -36.76, "longitude": 144.27, "category": "shelter"})
        host.store.execute("INSERT INTO messages(direction,sender,recipient,body,status) VALUES(?,?,?,?,?)",
                           ("outgoing", "BLACKBOX", "broadcast", "At rally point 1400", "requires-manual-review"))

        with sync_playwright() as p:
            exe = os.environ.get("BLACKBOX_CHROMIUM") or ("/usr/bin/chromium" if os.path.exists("/usr/bin/chromium") else None)
            browser = p.chromium.launch(headless=True, executable_path=exe, args=["--no-sandbox"])
            problems = []
            page = browser.new_context(viewport={"width": 1440, "height": 900}).new_page()
            page.on("pageerror", lambda err: problems.append(f"pageerror: {err}"))
            page.on("console", lambda msg: problems.append(f"console {msg.type}: {msg.text}")
                    if msg.type == "error" and "401" not in msg.text else None)
            page.goto(base, wait_until="networkidle")
            page.fill("#token-field", TOKEN)
            page.click("#auth-form button")
            page.wait_for_selector("#m-service:text-is('Online')")

            # ---- deck: needs attention, bad first; metric caption fixed; no slogan hero
            page.wait_for_selector("#attention-list li.att.bad")
            items = page.eval_on_selector_all("#attention-list li.att", "els => els.map(e => [e.className, e.innerText])")
            text = " | ".join(t for _, t in items)
            assert "bad" in items[0][0] and "Wound dressings\nExpired 3 days ago" in items[0][1], items
            for expect in ("AA batteries\nExpires in 12 days", "Drinking water\nBelow minimum: 18 L on hand, minimum 40 L",
                           "1 message to review before resending"):
                assert expect in text, (expect, text)
            assert "Rice" not in text, text
            assert page.locator(".hero").count() == 0
            review = page.inner_text("#m-review").strip() + "|" + page.inner_text("#m-review + small").strip()
            assert review == "1 need manual review|Sent by the radio is not proof it arrived", review
            assert page.inner_text("#readiness-word") == "Act now", page.inner_text("#readiness-word")
            assert page.get_attribute("#readiness", "data-level") == "act"
            assert "Generator test" in page.inner_text("#recent-notes") and "**" not in page.inner_text("#recent-notes")
            assert "Rally point" in page.inner_text("#recent-waypoints")
            if shots:
                page.screenshot(path=str(shots / "deck.png"))
            page.click("#attention-list li.att.bad [data-goto='supplies']")
            assert page.locator("#supplies.page.active").count() == 1
            assert page.inner_text("#page-title") == "Stockpile", page.inner_text("#page-title")
            page.click('[data-tab="overview"]')

            # ---- quick ask from the deck: quoted answer first, then the model answer
            page.wait_for_selector("#ask-model option[value='qwen3:4b']", state="attached")
            page.fill("#quick-ask input[name=question]", "How do I kill Giardia in water?")
            page.click("#quick-ask button")
            assert page.locator("#knowledge.page.active").count() == 1
            page.wait_for_selector(".answer h4:has-text('Quoted from the library')", timeout=20_000)
            page.wait_for_selector("#ask-progress:has-text('qwen3:4b')", timeout=10_000)
            quoted = page.inner_text(".answer")
            assert "Carbon monoxide" not in quoted, "an off-topic sentence was quoted: " + quoted
            page.wait_for_selector(".answer h4:has-text('Answer written by')", timeout=60_000)
            listed = page.locator("#knowledge-results > ol.sources > li").count()
            folded = page.locator(".moresrc ol.sources > li").count()
            assert listed == 1 and folded >= 1, (listed, folded)
            assert page.locator(".moresrc").get_attribute("open") is None
            if shots:
                page.screenshot(path=str(shots / "answer.png"))

            # ---- local notes: markdown rendered, never shown raw
            previews = page.inner_text("#knowledge-list")
            assert "**" not in previews and "\n#" not in previews and not previews.startswith("#"), previews[:300]
            page.click(".doccard[data-doc]")
            page.wait_for_selector("#reader:not([hidden])")
            body = page.inner_text("#reader-body")
            assert "**" not in body and "\n# " not in body, body[:300]
            assert page.locator("#reader-body h4, #reader-body h5, #reader-body ul, #reader-body ol").count() >= 1
            title = page.inner_text("#reader-title")
            assert not body.strip().lower().startswith(title.strip().lower()), "title repeated in the note body"
            page.keyboard.press("Escape")
            page.wait_for_selector("#reader", state="hidden")

            # ---- ARMORY: build the part library from the app
            page.click('[data-tab="armory"]')
            page.wait_for_selector("#armory-build:not([hidden]) #armory-build-btn:text-is('Build parts now')")
            assert "Not built yet: run" not in page.inner_text("#armory-grid")
            page.click("#armory-build-btn")
            for _ in range(150):                  # page CSP forbids eval, so poll from here
                progress = page.inner_text("#armory-build-text")
                if re.search(r"Part \d+ of \d+", progress):
                    break
                page.wait_for_timeout(200)
            assert " of " in progress, progress
            if shots:
                page.screenshot(path=str(shots / "armory-building.png"))
            page.wait_for_selector("#armory-build", state="hidden", timeout=600_000)
            chip = page.inner_text("#armory-chip")
            if real_openscad:
                assert "not built yet" not in chip, chip
                page.wait_for_selector("#armory-grid .partcard img")
                assert page.locator("#armory-grid .partcard img").count() >= 5
                assert page.locator("#armory-grid a.btn:has-text('STL')").count() >= 5
            print("armory:", chip, "(real OpenSCAD build)" if real_openscad else "(stand-in build)")
            if shots:
                page.screenshot(path=str(shots / "armory-built.png"))

            # ---- Guides: topics, a topic's sources and starter questions, every document A to Z
            page.click('.navitem[data-tab="guides"]')
            page.wait_for_selector("#guide-topics .topic[data-topic='water']")
            assert page.locator("#guide-topics .topic").count() >= 12
            page.wait_for_selector("#doc-list li a")
            assert "documents" in page.inner_text("#doc-count")
            page.click("#guide-topics .topic[data-topic='water']")
            page.wait_for_selector("#guide-topic .guidehead h3:text-is('Water')")
            assert page.locator("#guide-topic [data-ask]").count() >= 2
            page.fill("#doc-filter input[name=q]", "zzzz-no-such-title")
            page.wait_for_selector("#doc-list .empty")
            page.fill("#doc-filter input[name=q]", "")
            page.wait_for_selector("#doc-list li a")
            page.locator("#guide-topic [data-ask]").first.click()
            assert page.locator("#knowledge.page.active").count() == 1
            page.wait_for_selector(".answer h4", timeout=30_000)
            if shots:
                page.click('.navitem[data-tab="guides"]')
                page.screenshot(path=str(shots / "guides.png"))

            # ---- map: plain guidance when the Vault has no map
            page.click('[data-tab="navigation"]')
            page.wait_for_selector("#map-empty:not([hidden])")
            guide = page.inner_text("#map-empty")
            for expect in ("map-victoria-z15", "map-australia-z10", "forge.cmd fetch", str(vault)):
                assert expect in guide, (expect, guide)
            assert page.locator("#vector-map-section[hidden]").count() == 1

            # ---- phone: the tab strip scrolls the chosen tab into view
            phone = browser.new_context(viewport={"width": 390, "height": 844}).new_page()
            phone.on("pageerror", lambda err: problems.append(f"phone pageerror: {err}"))
            phone.goto(base, wait_until="networkidle")
            phone.fill("#token-field", TOKEN)
            phone.click("#auth-form button")
            phone.wait_for_selector("#m-service:text-is('Online')")
            assert phone.locator(".bottomnav").is_visible() and not phone.locator(".sidebar").is_visible()
            phone.click("#more-btn")                               # the rest of the pages, as a sheet
            assert phone.locator(".sidebar").is_visible()
            phone.locator('.navitem[data-tab="system"]').click()
            assert not phone.locator(".sidebar").is_visible(), "the sheet closes after choosing a page"
            assert phone.locator("#system.page.active").count() == 1 and phone.inner_text("#page-title") == "System"
            phone.locator('.bottomnav [data-tab="supplies"]').click()
            assert phone.locator("#supplies.page.active").count() == 1
            assert "active" in phone.get_attribute('.bottomnav [data-tab="supplies"]', "class")
            phone.locator('.bottomnav [data-tab="overview"]').click()
            order = phone.eval_on_selector_all("#overview > *", "els => els.map(e => e.className)")
            assert order[0].startswith("readiness"), order
            if shots:
                phone.locator('.bottomnav [data-tab="overview"]').click()
                phone.screenshot(path=str(shots / "phone.png"), full_page=True)
            assert not problems, problems
            browser.close()
        print("Browser UX PASS: needs-attention deck, quick ask (quoted then model), cited-first sources, "
              "markdown notes, ARMORY build from the app, empty-map guidance, phone tab strip, no JS errors")
        return 0
    finally:
        for p in patches:
            p.stop()
        for s in servers:
            s.shutdown()
            s.server_close()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
