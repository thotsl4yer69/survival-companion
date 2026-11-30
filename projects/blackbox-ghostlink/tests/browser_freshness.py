"""Real-Chromium regression tests for map updates, failure handling and guide races.

Uses a disposable Vault/database and the real HTTP server. One request is deliberately
aborted and another delayed to exercise failure paths; no hardware or live data is used.
"""
import hashlib
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
import app
import test_library

TOKEN = 'browser-freshness-token-0123456789'


def main():
    with tempfile.TemporaryDirectory(prefix='blackbox-freshness-') as td:
        vault = test_library.build_vault(Path(td))
        maps = vault / 'maps'
        maps.mkdir()
        dest = maps / 'longgully.pmtiles'
        shutil.copyfile(ROOT / 'tests/fixtures/maps/longgully_z10-13.pmtiles', dest)
        index = json.loads((vault / 'vault.json').read_text())
        index['items']['map'] = {'kind': 'pmtiles', 'files': [{'path': 'maps/longgully.pmtiles',
            'size': dest.stat().st_size, 'sha256': hashlib.sha256(dest.read_bytes()).hexdigest()}]}
        (vault / 'vault.json').write_text(json.dumps(index))
        host = app.Blackbox(str(Path(td) / 'app.sqlite3'), token=TOKEN, vault=str(vault),
                            kiwix_url='http://127.0.0.1:9', ollama_url='http://127.0.0.1:9')
        real_documents = host.guides.documents
        def delayed_documents(query='', source='', offset=0, limit=50):
            if query == 'generator':
                time.sleep(1.5)
            return real_documents(query, source, offset, limit)
        host.guides.documents = delayed_documents
        server = app.Server(('127.0.0.1', 0), host)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True, executable_path=os.environ.get('BLACKBOX_CHROMIUM'),
                    args=['--no-sandbox', '--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader'])
                page = browser.new_page(viewport={'width': 1440, 'height': 1100})
                page.goto(f'http://127.0.0.1:{server.server_address[1]}', wait_until='networkidle')
                page.fill('#token-field', TOKEN)
                page.click('#auth-form button')
                page.wait_for_selector('#m-service:text-is("Online")')
                page.click('.navitem[data-tab="navigation"]')
                page.wait_for_selector('#map-status:has-text("MB")', timeout=120000)
                page.fill('#waypoint-form input[name=name]', 'Fresh point')
                page.fill('#waypoint-form input[name=latitude]', '-36.755')
                page.fill('#waypoint-form input[name=longitude]', '144.265')
                page.click('#waypoint-form button[type=submit]')
                page.locator('#waypoint-list').get_by_text('Fresh point', exact=True).wait_for()
                for _ in range(50):
                    if page.evaluate("async () => (await import('/map.js')).state().waypointCount") == 1:
                        break
                    page.wait_for_timeout(100)
                else:
                    raise AssertionError('new waypoint did not reach vector overlay')
                page.once('dialog', lambda d: d.accept())
                page.locator('#waypoint-list [data-action=delete-waypoints]').click()
                for _ in range(50):
                    if page.evaluate("async () => (await import('/map.js')).state().waypointCount") == 0:
                        break
                    page.wait_for_timeout(100)
                else:
                    raise AssertionError('deleted waypoint remained in vector overlay')
                # A refreshed signed URL for the same map must replace the old source.
                changed = page.evaluate("""async () => {const m=await import('/map.js'); const old=m.state().sourceUrl;
                    const c=await (await fetch('/api/maps',{headers:{Authorization:'Bearer '+sessionStorage.getItem('blackbox_access_token')}})).json();
                    c.maps[0].url += '&renewed=1'; await m.show(document.querySelector('#vector-map'), c, []);
                    return m.state().sourceUrl !== old; }""")
                assert changed, 'renewed map URL was not applied'
                page.click('.navitem[data-tab="guides"]')
                page.wait_for_selector('#doc-list li a')
                page.fill('#doc-filter input[name=q]', 'generator')
                page.wait_for_timeout(400)
                page.fill('#doc-filter input[name=q]', 'giardia')
                page.wait_for_timeout(2500)
                assert 'Giardia field manual' in page.inner_text('#doc-list'), page.inner_text('#doc-list')
                assert 'Generator manual' not in page.inner_text('#doc-list')
                page.click('.navitem[data-tab="overview"]')
                page.route('**/api/telemetry', lambda route: route.abort())
                page.click('#refresh-btn')
                page.wait_for_selector('#freshness[data-state="error"]')
                assert page.locator('#readiness-word').inner_text() != 'All clear'
                assert 'unavailable' in page.locator('#telemetry-list').inner_text().lower()
                assert 'last updated' in page.locator('#freshness').inner_text().lower()
                page.unroute('**/api/telemetry')
                page.click('#refresh-btn')
                page.wait_for_selector('#freshness[data-state="fresh"]')
                browser.close()
            print('PASS: real Chromium waypoint updates, map URL renewal, delayed filter, failed refresh and recovery')
        finally:
            server.shutdown()
            server.server_close()


if __name__ == '__main__':
    main()
