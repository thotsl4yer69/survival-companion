"""blackbox_up.py: runtime unpacking safety, Vault discovery and process-tree shutdown (S2 acceptance test K8).

The end-to-end check with real kiwix-serve/Ollama/app is tools/launcher_smoke.py.
"""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from unittest import mock
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import blackbox_up  # noqa: E402


def tar_with(path: Path, members):
    with tarfile.open(path, "w:gz") as tar:
        for name, kind, value in members:
            info = tarfile.TarInfo(name)
            if kind == "sym":
                info.type, info.linkname = tarfile.SYMTYPE, value
                tar.addfile(info)
            elif kind == "dir":
                info.type = tarfile.DIRTYPE
                tar.addfile(info)
            else:
                info.size = len(value)
                tar.addfile(info, io.BytesIO(value))


class UnpackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="launcher-"))
        self.dest = self.tmp / "deep" / "dest"
        self.dest.mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_symlink_chain_cannot_escape(self):
        archive = self.tmp / "evil.tar.gz"
        tar_with(archive, [("p", "sym", "a/a/a/../../.."), ("a", "sym", "."), ("p/ESCAPED.txt", "file", b"x")])
        with self.assertRaises(blackbox_up.LaunchError):
            blackbox_up._extract_tar(archive, self.dest, "r:gz")
        self.assertFalse(any(self.tmp.rglob("ESCAPED.txt")))

    def test_absolute_parent_and_hardlink_escapes(self):
        for members in ([("../x", "file", b"x")], [("/etc/x", "file", b"x")], [("l", "sym", "/etc")],
                        [("d", "sym", ".."), ("d/x", "file", b"x")]):
            archive = self.tmp / "e.tar.gz"
            tar_with(archive, members)
            with self.assertRaises(blackbox_up.LaunchError, msg=members):
                blackbox_up._extract_tar(archive, self.dest, "r:gz")

    def test_normal_archive_with_internal_symlink(self):
        archive = self.tmp / "ok.tar.gz"
        tar_with(archive, [("./", "dir", None), ("./bin/", "dir", None), ("./bin/tool", "file", b"#!/bin/sh\n"),
                           ("./lib/", "dir", None), ("./lib/libx.so.1.2", "file", b"elf"),
                           ("./lib/libx.so.1", "sym", "libx.so.1.2")])
        blackbox_up._extract_tar(archive, self.dest, "r:gz")
        self.assertEqual((self.dest / "lib" / "libx.so.1").read_bytes(), b"elf")

    def test_zip_slip(self):
        archive = self.tmp / "z.zip"
        with zipfile.ZipFile(archive, "w") as zf:
            zf.writestr("../../evil.txt", "x")
        with self.assertRaises(blackbox_up.LaunchError):
            blackbox_up._extract_zip(archive, self.dest)

    def test_unpack_verifies_the_vault_record(self):
        vault = self.tmp / "V"
        (vault / "runtimes" / "linux-amd64").mkdir(parents=True)
        archive = vault / "runtimes" / "linux-amd64" / "kiwix-tools_linux-x86_64-9.tar.gz"
        exe = "kiwix-serve" + (".exe" if os.name == "nt" else "")      # find_binary looks for the native name
        tar_with(archive, [("kiwix-tools/" + exe, "file", b"#!/bin/sh\necho hi\n")])
        import hashlib
        data = archive.read_bytes()
        rec = {"path": "runtimes/linux-amd64/" + archive.name, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
        (vault / "vault.json").write_text(json.dumps({"kind": "blackbox-vault", "items": {"rt": {"files": [rec]}}}))
        v = blackbox_up.Vault(vault)
        rel, found = v.runtime("linux-amd64", "kiwix-tools")
        dest = blackbox_up.unpack(v, rel, found, self.tmp / "cache")
        self.assertIsNotNone(blackbox_up.find_binary(dest, "kiwix-serve"))
        self.assertEqual(blackbox_up.unpack(v, rel, found, self.tmp / "cache"), dest)     # idempotent
        archive.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
        with self.assertRaises(blackbox_up.LaunchError):
            blackbox_up.unpack(v, rel, found, self.tmp / "cache2")

    def test_receiver_tools_are_verified_unpacked_and_handed_to_the_app(self):
        import hashlib
        vault = self.tmp / "RV"
        folder = vault / "runtimes" / "windows-amd64"
        folder.mkdir(parents=True)
        archive = folder / "rtl-sdr-64bit-20261018.zip"
        with zipfile.ZipFile(archive, "w") as zf:
            for name in ("rtl_fm.exe", "rtl_power.exe", "rtl_test.exe", "rtl_adsb.exe", "librtlsdr.dll", "libusb-1.0.dll"):
                zf.writestr("rtl-sdr-64bit-20261018/" + name, b"MZ fake " + name.encode())
        (folder / "zadig-2.9.exe").write_bytes(b"MZ zadig")
        recs = []
        for f in (archive, folder / "zadig-2.9.exe"):
            data = f.read_bytes()
            recs.append({"path": "runtimes/windows-amd64/" + f.name, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)})
        (vault / "vault.json").write_text(json.dumps({"kind": "blackbox-vault", "items": {"rx": {"files": recs}}}))
        v = blackbox_up.Vault(vault)
        notes = []
        env = blackbox_up.receiver_env(v, "windows-amd64", self.tmp / "cache", notes)
        self.assertTrue((Path(env["BLACKBOX_SDR_DIR"]) / "rtl_fm.exe").is_file())
        self.assertEqual(Path(env["BLACKBOX_ZADIG"]).name, "zadig-2.9.exe")
        self.assertEqual(blackbox_up.receiver_env(v, "linux-arm64", self.tmp / "cache", []), {})
        data = archive.read_bytes()
        archive.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))          # a damaged archive is refused
        with self.assertRaises(blackbox_up.LaunchError):
            blackbox_up.receiver_env(blackbox_up.Vault(vault), "windows-amd64", self.tmp / "cache3", [])

    def test_find_vault(self):
        root = self.tmp / "drive"
        (root / "BLACKBOX").mkdir(parents=True)
        (root / "BLACKBOX" / "vault.json").write_text(json.dumps({"kind": "blackbox-vault", "items": {}}))
        self.assertEqual(blackbox_up.find_vault(str(root)), (root / "BLACKBOX").resolve())
        with self.assertRaises(blackbox_up.LaunchError):
            blackbox_up.find_vault(str(self.tmp))


@unittest.skipUnless(os.name == "posix", "process groups are POSIX; Windows uses a job object")
class ShutdownTests(unittest.TestCase):
    def test_runtime_and_state_folders_can_be_moved(self):
        with mock.patch.dict(os.environ, {"BLACKBOX_RUNTIME_DIR": "/x/runtime", "BLACKBOX_STATE_DIR": "/x/data"}):
            self.assertEqual(blackbox_up.data_dirs(), (Path("/x/runtime"), Path("/x/data")))

    def test_vault_ollama_is_offline_and_isolated(self):
        tmp = Path(tempfile.mkdtemp(prefix="launcher-env-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        state = tmp / "state"
        env = blackbox_up.ollama_env({"PATH": "x", "HOME": "/home/me", "USERPROFILE": r"C:\Users\me"},
                                     Path("/vault/ai/ollama"), state, 11999)
        self.assertEqual(env["OLLAMA_NO_CLOUD"], "1")            # no cloud model list from ollama.com
        self.assertEqual(env["OLLAMA_HOST"], "127.0.0.1:11999")
        self.assertEqual((env["OLLAMA_MODELS"], env["OLLAMA_NOPRUNE"]), (str(Path("/vault/ai/ollama")), "1"))
        self.assertEqual(env["HOME"], env["USERPROFILE"])         # never the user's own ~/.ollama
        self.assertEqual(Path(env["HOME"]), state / "ollama-home")
        self.assertTrue((state / "ollama-home").is_dir())
        self.assertEqual(env["PATH"], "x")

    def test_stop_kills_grandchildren(self):
        tmp = Path(tempfile.mkdtemp(prefix="launcher-stop-"))
        try:
            pidfile = tmp / "grandchild.pid"
            code = ("import subprocess, sys, time; p = subprocess.Popen([sys.executable, '-c', "
                    "'import time; time.sleep(120)']); open(sys.argv[1], 'w').write(str(p.pid)); time.sleep(120)")
            svc = blackbox_up.Service("t", [sys.executable, "-c", code, str(pidfile)], dict(os.environ),
                                      "http://127.0.0.1:9/", tmp / "t.log", 5)
            svc.start(blackbox_up._WindowsJob())
            deadline = time.monotonic() + 10
            while not pidfile.exists() and time.monotonic() < deadline:
                time.sleep(0.1)
            grandchild = int(pidfile.read_text())
            svc.stop()
            time.sleep(0.5)
            alive = Path(f"/proc/{grandchild}").exists() and "zombie" not in \
                Path(f"/proc/{grandchild}/status").read_text(errors="ignore").lower()
            self.assertFalse(alive, "grandchild survived stop()")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
