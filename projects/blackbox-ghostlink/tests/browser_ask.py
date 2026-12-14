"""Browser test for the Ask panel (S2 acceptance test K9). Requires Playwright with Chromium.

    python tests/browser_ask.py                      # fake kiwix-serve/Ollama from tests/test_library.py
    BLACKBOX_LIVE_VAULT=/media/VAULT python tests/browser_ask.py --live   # real Vault, kiwix-serve and Ollama
    python tests/browser_ask.py --screenshot ask.png

Checks: the library card lists the Vault's ZIMs and model; asking returns a cited answer; clicking a
citation highlights its source; "Open source" opens the passage's page through /library/ with a sandboxing
CSP; the app page logs no console errors.
"""
from __future__ import annotations

import argparse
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
import test_library as fakes  # noqa: E402

TOKEN = "browser-ask-token-0123456789-abcdefgh"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true", help="use BLACKBOX_LIVE_VAULT with real kiwix-serve/Ollama")
    ap.add_argument("--question", default=None)
    ap.add_argument("--screenshot", default=None)
    args = ap.parse_args()
    tmp = Path(tempfile.mkdtemp(prefix="browser-ask-"))
    servers = []
    try:
        if args.live:
            vault = os.environ["BLACKBOX_LIVE_VAULT"]
            kiwix = os.environ.get("BLACKBOX_KIWIX_URL", "http://127.0.0.1:8790")
            ollama = os.environ.get("BLACKBOX_OLLAMA_URL", "http://127.0.0.1:11434")
            question = args.question or "How long should I boil water to make it safe?"
            expect_book = None
        else:
            vault = str(fakes.build_vault(tmp))
            k, o = fakes.serve(fakes.FakeKiwix), fakes.serve(fakes.FakeOllama)
            servers += [k, o]
            kiwix, ollama = (f"http://127.0.0.1:{s.server_address[1]}" for s in (k, o))
            question = args.question or "How do I kill Giardia in water?"
            expect_book = "Survival Wiki"
        host = app.Blackbox(str(tmp / "app.sqlite3"), token=TOKEN, vault=vault, kiwix_url=kiwix, ollama_url=ollama)
        srv = app.Server(("127.0.0.1", 0), host)
        servers.append(srv)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        with sync_playwright() as p:
            exe = os.environ.get("BLACKBOX_CHROMIUM") or ("/usr/bin/chromium" if os.path.exists("/usr/bin/chromium") else None)
            browser = p.chromium.launch(headless=True, executable_path=exe, args=["--no-sandbox"])
            context = browser.new_context(viewport={"width": 1440, "height": 1000})
            page = context.new_page()
            problems = []
            page.on("pageerror", lambda err: problems.append(f"pageerror: {err}"))
            page.on("console", lambda msg: problems.append(f"console {msg.type}: {msg.text}")
                    if msg.type == "error" and "401" not in msg.text else None)
            page.goto(base, wait_until="networkidle")
            page.fill("#token-field", TOKEN)
            page.click("#auth-form button")
            page.wait_for_selector("#m-service:text-is('Online')")
            page.click('[data-tab="knowledge"]')
            page.wait_for_selector("#library-list .statusrow")
            card = page.inner_text("#library-list")
            assert "Offline library (kiwix-serve)" in card, card
            if expect_book:
                assert expect_book in card, card
            chosen = page.input_value("#ask-model")
            assert chosen, "the installed answer model should be chosen by default"
            print("library card:", " | ".join(card.splitlines()[:8]), "| answer model:", chosen)
            if not args.live:
                fakes.FakeOllama.stream_delay = 0.25     # slow enough to see the quoted answer first
            page.fill('#knowledge-form input[name="question"]', question)
            page.click("#ask-btn")
            # phase 1: the quoted answer and a progress strip, within seconds
            page.wait_for_selector(".answer h4:has-text('Quoted from the library')", timeout=30_000)
            page.wait_for_selector("#ask-progress:has-text('Writing a fuller answer')", timeout=10_000)
            page.wait_for_selector("#ask-btn:text-is('Ask')", timeout=10_000)
            print("quoted first:", page.inner_text(".answer p")[:160].replace("\n", " "))
            if not args.live:
                page.wait_for_selector("#ask-progress-detail:has-text('tokens')", timeout=30_000)
                # cancel keeps the quoted answer; retry writes the model answer
                page.click("#ask-cancel")
                page.wait_for_selector("#ask-progress:has-text('Model answer cancelled')", timeout=5_000)
                assert "Quoted from the library" in page.inner_text(".answer h4")
                page.click("#ask-retry")
            # phase 2: the model's answer replaces the quoted one
            page.wait_for_selector(".answer h4:has-text('Answer written by')", timeout=600_000)
            assert not page.locator("#ask-progress").count(), "progress strip should go once the answer is in"
            heading = page.inner_text(".answer h4")
            cited = {int(c) for c in page.eval_on_selector_all(".answer .cite", "els => els.map(e => e.dataset.cite)")}
            listed = {int(n) for n in page.eval_on_selector_all(
                "#knowledge-results > ol.sources > li", "els => els.map(e => e.id.slice(4))")}
            assert cited == listed, (cited, listed)       # cited sources first; the rest folded away
            if page.locator(".moresrc").count():
                assert not page.locator(".moresrc").get_attribute("open") and "not cited" in page.inner_text(".moresrc summary")
            cites = page.locator(".answer .cite")
            assert cites.count() >= 1, page.inner_text(".answer")
            print("answer:", page.inner_text(".answer p")[:300])
            cites.first.click()
            page.wait_for_selector(".sources li.hit")
            links = page.locator(".sources a.btn", has_text="Open source")
            assert links.count() >= 1
            for i in range(links.count()):        # every cited source link must open (PDFs via Range)
                href = links.nth(i).get_attribute("href")
                assert href and href.startswith("/library/"), href
                response = context.request.get(base + href.split("#")[0], headers={"Range": "bytes=0-2047"})
                assert response.status in (200, 206), (href, response.status)
                ctype = response.headers.get("content-type", "")
                if "html" in ctype:
                    csp = response.headers.get("content-security-policy", "")
                    assert csp.startswith("sandbox") and "allow-same-origin" not in csp, csp
                print(f"source {i + 1} opens: HTTP {response.status} {ctype}")
            page.evaluate("document.querySelectorAll('.moresrc').forEach(d => { d.open = true; })")
            article = page.locator('.sources li[data-kind="article"] a.btn')
            if article.count():                   # a click opens the page in a new, sandboxed tab
                with page.expect_popup() as info:
                    article.first.click()
                popup = info.value
                popup.on("pageerror", lambda err: problems.append(f"source tab pageerror: {err}"))
                popup.wait_for_load_state("domcontentloaded")
                isolated = popup.evaluate("""() => { let storage;
                    try { sessionStorage.length; storage = 'readable'; } catch (e) { storage = 'blocked'; }
                    return [self.origin, storage]; }""")
                assert isolated == ["null", "blocked"], isolated   # sandboxed: cannot read the app's token
                assert "/library/" in popup.url and popup.title(), popup.url
                print("article tab:", popup.title())
            if args.screenshot:
                page.screenshot(path=args.screenshot, full_page=True)
            assert not problems, problems
            browser.close()
        print("Browser ask PASS: library card, cited answer, citation highlight, source opens sandboxed, no JS errors")
        return 0
    finally:
        for s in servers:
            s.shutdown()
            s.server_close()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
