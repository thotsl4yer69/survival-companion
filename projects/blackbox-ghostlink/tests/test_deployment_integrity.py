"""Regression tests for release completeness and launcher isolation."""
from __future__ import annotations

import hashlib
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import blackbox_up
from tools import package_release, verify_integrity


class ReleaseIntegrityTests(unittest.TestCase):
    def test_unlisted_file_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'app.py').write_text('ok', encoding='utf8')
            (root / 'injected.py').write_text('unsafe', encoding='utf8')
            digest = hashlib.sha256((root / 'app.py').read_bytes()).hexdigest()
            (root / 'SHA256SUMS').write_text(f'{digest}  app.py\n', encoding='utf8')
            _, errors = verify_integrity.verify(root)
            self.assertTrue(any('injected.py' in e for e in errors), errors)

    def test_release_inventory_covers_current_assets(self):
        files = {p.relative_to(ROOT).as_posix() for p in package_release.files_to_package()}
        self.assertTrue({'guides.py', 'library.py', 'map.js', 'armory/build.py',
                         'vendor/maplibre/maplibre-gl.mjs',
                         'vendor/fonts/Noto Sans Regular/0-255.pbf'} <= files)


class LauncherIntegrityTests(unittest.TestCase):
    def test_owned_ollama_limits_loaded_models_and_parallelism(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)
            env = blackbox_up.ollama_env({}, state / 'models', state, 11434)
            self.assertEqual(env['OLLAMA_MAX_LOADED_MODELS'], '1')
            self.assertEqual(env['OLLAMA_NUM_PARALLEL'], '1')

    def test_corrupted_cached_runtime_is_restored_from_verified_archive(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / 'vault/runtimes/windows-amd64/test.zip'
            path.parent.mkdir(parents=True)
            with zipfile.ZipFile(path, 'w') as zf:
                zf.writestr('test.exe', b'original')
            raw = path.read_bytes()
            rec = {'path': 'runtimes/windows-amd64/test.zip', 'size': len(raw),
                   'sha256': hashlib.sha256(raw).hexdigest()}
            (root / 'vault/vault.json').write_text(json.dumps({'kind': 'blackbox-vault',
                  'items': {'runtime': {'files': [rec]}}}), encoding='utf8')
            vault = blackbox_up.Vault(root / 'vault')
            dest = blackbox_up.unpack(vault, rec['path'], rec, root / 'cache')
            (dest / 'test.exe').write_bytes(b'tampered')
            blackbox_up.unpack(vault, rec['path'], rec, root / 'cache')
            self.assertEqual((dest / 'test.exe').read_bytes(), b'original')

    def test_running_external_services_require_explicit_opt_in(self):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{}')
            def log_message(self, *args):
                return
        server = HTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        args = blackbox_up.build_parser().parse_args(['--services', 'ollama', '--ollama-port',
                                                        str(server.server_port)])
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(blackbox_up.LaunchError, 'already'):
                blackbox_up.build_plan(args, None, Path(directory), Path(directory))


@unittest.skipUnless(os.name == 'posix', 'clean Linux staging test')
class ColdInstallTests(unittest.TestCase):
    def test_clean_staged_install_serves_health_and_assets(self):
        with tempfile.TemporaryDirectory(prefix='blackbox-cold-') as directory:
            base = Path(directory)
            stage = base / 'stage'
            subprocess.run(['bash', str(ROOT / 'deploy/install_jetson.sh'), '--stage', str(stage)],
                           check=True, timeout=120)
            installed = stage / 'opt/blackbox'
            for path in ('guides.py', 'library.py', 'armory/build.py', 'map.js',
                         'vendor/maplibre/maplibre-gl.mjs'):
                self.assertTrue((installed / path).is_file(), path)
            self.assertEqual(verify_integrity.verify(installed)[1], [])
            with socket.socket() as sock:
                sock.bind(('127.0.0.1', 0))
                port = sock.getsockname()[1]
            env = dict(os.environ, BLACKBOX_HOST='127.0.0.1', BLACKBOX_PORT=str(port),
                       BLACKBOX_DB=str(base / 'state.sqlite3'), BLACKBOX_VAULT='',
                       PYTHONDONTWRITEBYTECODE='1')
            proc = subprocess.Popen([sys.executable, '-B', str(installed / 'app.py')],
                                    cwd=installed, env=env, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.PIPE)
            try:
                url = f'http://127.0.0.1:{port}'
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    if proc.poll() is not None:
                        self.fail('Installed application exited: ' + proc.stderr.read().decode(errors='replace'))
                    try:
                        with urllib.request.urlopen(url + '/api/health', timeout=1) as response:
                            if response.status == 200:
                                break
                    except (OSError, urllib.error.URLError):
                        time.sleep(.1)
                else:
                    self.fail('Installed application did not become healthy')
                for path in ('/map.js', '/vendor/maplibre/maplibre-gl.mjs'):
                    with urllib.request.urlopen(url + path, timeout=5) as response:
                        self.assertEqual(response.status, 200, path)
                        self.assertTrue(response.read(), path)
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                proc.stderr.close()


if __name__ == '__main__':
    unittest.main()
