"""`forge index`, `forge add` and `forge remove` (S2 acceptance test K7 plus the operator-file workflow).

ZIMs are written with the real libzim writer and PDFs are real PDF files, so extraction runs through the same
libzim + pypdf code as on the owner's Vault. Tests that need libzim/pypdf skip when they are not installed
(`pip install libzim pypdf`; libzim wheels need Python 3.11+). Set FORGE_TEST_EXFAT to run them on exFAT.
"""
from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pdf_fixture import make_pdf  # noqa: E402
import library  # noqa: E402


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


forge = load_module("forge_index_under_test", ROOT / "forge" / "forge.py")
HAVE_PYPDF = importlib.util.find_spec("pypdf") is not None
HAVE_LIBZIM = importlib.util.find_spec("libzim") is not None
needs_pdf = unittest.skipUnless(HAVE_PYPDF, "pip install pypdf")
needs_zim = unittest.skipUnless(HAVE_PYPDF and HAVE_LIBZIM, "pip install libzim pypdf (Python 3.11+)")

WATER_PDF = make_pdf(["Purifying Water During an Emergency",
                      "Boil water at a rolling boil for one full minute.\nLet it cool before drinking.",
                      "If boiling is impossible, add eight drops of unscented bleach per gallon.\nWait thirty minutes."])
GIARDIA_PDF = make_pdf(["Giardia Factsheet", "Giardia cysts survive in cold streams for months.\n"
                        "Filters rated one micron absolute remove the cysts reliably."])


def write_zim(path: Path, pdfs: dict, database: bool = True):
    from libzim.writer import Creator, Hint, Item, StringProvider

    class Entry(Item):
        def __init__(self, path, title, mimetype, content, front=False):
            super().__init__()
            self.p, self.t, self.m, self.c, self.front = path, title, mimetype, content, front

        def get_path(self):
            return self.p

        def get_title(self):
            return self.t

        def get_mimetype(self):
            return self.m

        def get_contentprovider(self):
            return StringProvider(self.c)

        def get_hints(self):
            return {Hint.FRONT_ARTICLE: self.front}

    rows = [f"{{'_id': '{i:05d}', 'ti': '{title}', 'dsc': 'test', 'aut': 'Test Dept', 'fp': ['{name}']}}"
            for i, (name, (title, _)) in enumerate(pdfs.items())]
    with Creator(str(path)).config_indexing(True, "eng") as creator:
        creator.set_mainpath("home")
        for key, value in (("Title", "Water Test Library"), ("Language", "eng"), ("Creator", "test"),
                           ("Publisher", "test"), ("Name", "test_water"), ("Description", "test"),
                           ("Date", "2026-11-25")):
            creator.add_metadata(key, value)
        creator.add_item(Entry("home", "home", "text/html", "<html><body><h1>Library</h1></body></html>", True))
        if database:
            creator.add_item(Entry("database.js", "database.js", "text/javascript",
                                   "var DATABASE = [\n" + ",\n".join(rows) + "\n];\n"))
        for name, (_, data) in pdfs.items():
            creator.add_item(Entry("files/" + name, "files/" + name, "application/pdf", data))


class IndexCase(unittest.TestCase):
    base_dir = None

    def setUp(self):
        parent = os.environ.get("FORGE_TEST_EXFAT") if self.base_dir == "exfat" else None
        self.tmp = Path(tempfile.mkdtemp(prefix="forge-index-", dir=parent))
        self.vault, _, _ = forge.Vault.create(self.tmp / "vault", "TEST")
        self.src = Path(tempfile.mkdtemp(prefix="forge-incoming-"))   # operator files live on the PC, not the Vault

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        shutil.rmtree(self.src, ignore_errors=True)

    def run_forge(self, *argv):
        out = io.StringIO()
        code = forge.main(list(argv), out=out)
        return code, out.getvalue()

    def track_zim(self, name="water_en_2026-11.zim", pdfs=None, database=True):
        rel = f"knowledge/zim/{name}"
        path = forge.os_path(self.vault.root, rel)
        # Build outside the Vault and move the finished file in, as a download would arrive: on Windows libzim's
        # writer leaves its full-text index temp files (*.zim_fulltext.idx, *.idx.tmp/) next to the output.
        scratch = Path(tempfile.mkdtemp(prefix="zim-build-"))
        self.addCleanup(shutil.rmtree, scratch, True)
        write_zim(scratch / name, pdfs or {"Water (1).pdf": ("Purifying Water During an Emergency", WATER_PDF),
                                           "Water (2).pdf": ("Giardia: Drinking Water Factsheet", GIARDIA_PDF)}, database)
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(scratch / name), str(path))
        vault = forge.Vault.open(self.vault.root)
        data = path.read_bytes()
        vault.record_item("zim-" + name.split("_")[0], {
            "kind": "kiwix", "title": "test", "category": "survival", "licence": "test", "commercial": "yes",
            "version": "2026-11", "files": [{"path": rel, "sha256": hashlib.sha256(data).hexdigest(),
                                             "size": len(data), "integrity": "upstream-sha256", "source": "test"}]})
        vault.write_manifest()
        return rel

    def doc(self, name, data):
        path = self.src / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def index(self):
        return library.DocIndex(forge.os_path(self.vault.root, forge.DOC_INDEX_REL))

    def verify_strict(self):
        return self.run_forge("verify", str(self.vault.root), "--strict")

    def assertVerifyPass(self):
        code, out = self.verify_strict()
        self.assertEqual(code, 0, out)        # show what verify found, not just "1 != 0"


class IndexTests(IndexCase):
    @needs_zim
    def test_index_pdfs_in_zim_and_docs(self):
        self.track_zim()
        code, out = self.run_forge("add", str(self.vault.root), str(self.doc("generator.pdf", make_pdf(
            ["Honda EU22i", "Change the engine oil after the first twenty hours."]))),
            str(self.doc("radio-plan.md", b"# Radio plan\n\nCall on channel twenty at sunrise, sunset and midnight "
                                          b"using the repeater on the ridge.")))
        self.assertEqual(code, 0, out)
        code, out = self.run_forge("index", str(self.vault.root))
        self.assertEqual(code, 0, out)
        self.assertIn("3 source(s), 4 document(s)", out)
        idx = self.index()
        hit = idx.search(["bleach", "gallon"])[0]
        self.assertEqual((hit.title, hit.page), ("Purifying Water During an Emergency", 3))
        self.assertEqual(hit.ref, {"kind": "zim", "book": "water_en_2026-11", "uuid": hit.ref["uuid"],
                                   "path": "files/Water%20(1).pdf", "page": 3})
        self.assertIn("Test Dept", hit.source)
        hit = idx.search(["oil", "twenty"])[0]
        self.assertEqual((hit.ref["kind"], hit.ref["path"], hit.page), ("file", "docs/generator.pdf", 2))
        hit = idx.search(["repeater"])[0]
        self.assertEqual((hit.title, hit.page), ("Radio plan", None))
        self.assertVerifyPass()
        manifest = (self.vault.root / "MANIFEST.sha256").read_text()
        self.assertIn("  " + forge.DOC_INDEX_REL + "\n", manifest)
        provenance = (self.vault.root / "PROVENANCE.tsv").read_text()
        self.assertIn("derived-sha256\tindex-documents", provenance)
        if shutil.which("sha256sum"):
            check = subprocess.run(["sha256sum", "-c", "--quiet", "MANIFEST.sha256"], cwd=self.vault.root)
            self.assertEqual(check.returncode, 0)

    @needs_zim
    def test_titles_fall_back_without_database_js(self):
        self.track_zim(database=False)
        self.assertEqual(self.run_forge("index", str(self.vault.root))[0], 0)
        titles = {p.title for p in self.index().search(["giardia", "boil"])}
        self.assertTrue(titles <= {"Water (1)", "Water (2)"}, titles)

    @needs_zim
    def test_incremental_update_and_removal(self):
        self.track_zim()
        self.assertEqual(self.run_forge("index", str(self.vault.root))[0], 0)
        code, out = self.run_forge("index", str(self.vault.root))
        self.assertEqual((code, "up to date" in out), (0, True), out)
        self.run_forge("add", str(self.vault.root), str(self.doc("stove.txt", b"The rocket stove burns twigs "
                                                                               b"efficiently with a tall insulated chimney.")))
        code, out = self.run_forge("index", str(self.vault.root))
        self.assertIn("[1/1] indexing docs/stove.txt", out)
        self.assertNotIn("knowledge/zim", out)
        self.assertTrue(self.index().search(["chimney"]))
        code, out = self.run_forge("remove", str(self.vault.root), "docs/stove.txt")
        self.assertEqual(code, 0, out)
        self.assertFalse(forge.os_path(self.vault.root, "docs/stove.txt").exists())
        code, out = self.run_forge("index", str(self.vault.root))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.index().search(["chimney"]), [])
        self.assertTrue(self.index().search(["giardia"]))
        self.assertVerifyPass()

    @needs_zim
    def test_interrupted_build_keeps_previous_index(self):
        self.track_zim()
        self.run_forge("index", str(self.vault.root))
        final = forge.os_path(self.vault.root, forge.DOC_INDEX_REL)
        before = final.read_bytes()
        record = json.loads((self.vault.root / "vault.json").read_text())["items"][forge.DOC_INDEX_ITEM]
        self.run_forge("add", str(self.vault.root), str(self.doc("a.md", b"# A\n\nAlpha bravo charlie delta echo foxtrot.")))
        with mock.patch.object(forge, "_index_file", side_effect=KeyboardInterrupt):
            code, out = self.run_forge("index", str(self.vault.root))
        self.assertEqual(code, forge.EXIT_INTERRUPTED, out)
        self.assertEqual(final.read_bytes(), before)
        self.assertEqual(json.loads((self.vault.root / "vault.json").read_text())["items"][forge.DOC_INDEX_ITEM], record)
        self.assertTrue(self.index().search(["giardia"]))
        code, out = self.run_forge("index", str(self.vault.root))
        self.assertEqual(code, 0, out)
        self.assertTrue(self.index().search(["foxtrot"]))

    @needs_zim
    def test_process_killed_mid_build(self):
        """kill -9 during indexing: the published index and vault.json stay intact; the rerun completes."""
        self.track_zim()
        self.run_forge("index", str(self.vault.root))
        final = forge.os_path(self.vault.root, forge.DOC_INDEX_REL)
        before = final.read_bytes()
        self.run_forge("add", str(self.vault.root), str(self.doc("slow.pdf", make_pdf(["Slow", "A hamster wheel generator gives very little power for charging radios."]))))
        driver = self.src / "driver.py"
        driver.write_text(
            "import importlib.util, sys, time\n"
            "spec = importlib.util.spec_from_file_location('f', sys.argv[1]); f = importlib.util.module_from_spec(spec)\n"
            "sys.modules['f'] = f; spec.loader.exec_module(f)\n"
            "real = f.pdf_pages\n"
            "def slow(*a):\n    print('EXTRACTING', flush=True); time.sleep(60); return real(*a)\n"
            "f.pdf_pages = slow\n"
            "sys.exit(f.main(['index', sys.argv[2]]))\n")
        proc = subprocess.Popen([sys.executable, str(driver), str(ROOT / "forge" / "forge.py"), str(self.vault.root)],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        deadline = time.monotonic() + 60
        seen = b""
        while b"EXTRACTING" not in seen and time.monotonic() < deadline:
            seen += proc.stdout.readline()
        self.assertIn(b"EXTRACTING", seen)
        proc.kill()
        proc.wait(10)
        proc.stdout.close()
        self.assertEqual(final.read_bytes(), before)
        code, out = self.run_forge("index", str(self.vault.root))
        self.assertEqual(code, 0, out)
        self.assertTrue(self.index().search(["hamster"]))
        self.assertVerifyPass()

    @needs_zim
    def test_damaged_index_is_reported_and_rebuilt(self):
        self.track_zim()
        self.run_forge("index", str(self.vault.root))
        final = forge.os_path(self.vault.root, forge.DOC_INDEX_REL)
        data = bytearray(final.read_bytes())
        data[len(data) // 2] ^= 0xFF
        final.write_bytes(bytes(data))
        code, out = self.verify_strict()
        self.assertEqual(code, 1)
        self.assertIn("MODIFIED (SHA-256 mismatch): " + forge.DOC_INDEX_REL, out)
        self.assertIn("forge index --rebuild", out)
        self.assertNotIn("run `fetch` again", out)
        code, out = self.run_forge("index", str(self.vault.root))
        self.assertEqual(code, 0, out)
        self.assertIn("does not match vault.json", out)
        self.assertVerifyPass()

    @needs_pdf
    def test_missing_libzim_and_docs_only(self):
        self.vault.record_item("zim-x", {"kind": "kiwix", "title": "t", "category": "survival", "files": [
            {"path": "knowledge/zim/x.zim", "sha256": "0" * 64, "size": 1, "integrity": "upstream-sha256"}]})
        real = forge._optional_module
        with mock.patch.object(forge, "_optional_module", side_effect=lambda n: None if n.startswith("libzim") else real(n)):
            code, out = self.run_forge("index", str(self.vault.root))
            self.assertEqual(code, 1)
            self.assertIn("--docs-only", out)
            self.assertIn("pip install", out)
            self.run_forge("add", str(self.vault.root), str(self.doc("n.md", b"# N\n\nNorth star navigation by night sky.")))
            code, out = self.run_forge("index", str(self.vault.root), "--docs-only")
        self.assertEqual(code, 0, out)
        self.assertTrue(self.index().search(["navigation"]))

    @needs_pdf
    def test_unreadable_and_textless_pdfs_do_not_stop_the_build(self):
        self.run_forge("add", str(self.vault.root), str(self.doc("broken.pdf", b"%PDF-1.4 garbage " * 50)),
                       str(self.doc("scan.pdf", make_pdf(["", ""]))), str(self.doc("ok.md", b"# OK\n\nGood text "
                                                                                    b"about solar panel wiring safety.")))
        code, out = self.run_forge("index", str(self.vault.root))
        self.assertEqual(code, 0, out)
        con = sqlite3.connect(str(forge.os_path(self.vault.root, forge.DOC_INDEX_REL)))
        status = dict(con.execute("SELECT path, status FROM docs").fetchall())
        con.close()
        self.assertEqual(status["docs/broken.pdf"], "unreadable")
        self.assertEqual(status["docs/scan.pdf"], "no-text-layer")
        self.assertEqual(self.index().stats()["without_text"], 2)

    @needs_zim
    def test_oversized_database_js_is_ignored(self):
        names = {f"Doc ({i}).pdf": (f"Title {i}", WATER_PDF if i == 0 else GIARDIA_PDF) for i in range(2)}
        path = forge.os_path(self.vault.root, "knowledge/zim/big_en_2026-11.zim")
        from libzim.writer import Creator, Hint, Item, StringProvider

        class Entry(Item):
            def __init__(self, p, m, c):
                super().__init__()
                self.p, self.m, self.c = p, m, c

            def get_path(self):
                return self.p

            def get_title(self):
                return self.p

            def get_mimetype(self):
                return self.m

            def get_contentprovider(self):
                return StringProvider(self.c)

            def get_hints(self):
                return {Hint.FRONT_ARTICLE: False}
        rows = ",".join(f"{{'_id': '{i}', 'ti': '{'x' * 200}', 'dsc': '', 'aut': '', 'fp': ['Doc (0).pdf']}}"
                        for i in range(2000))                     # > 256 KB
        with Creator(str(path)).config_indexing(False, "eng") as creator:
            creator.set_mainpath("database.js")
            creator.add_metadata("Title", "Big")
            creator.add_item(Entry("database.js", "text/javascript", "var DATABASE = [" + rows + "];"))
            for name, (_, data) in names.items():
                creator.add_item(Entry("files/" + name, "application/pdf", data))
        import libzim.reader
        self.assertEqual(forge._zimgit_titles(libzim.reader.Archive(str(path))), {})

    @needs_zim
    def test_stop_between_publish_and_record_is_recovered(self):
        self.track_zim()
        self.run_forge("add", str(self.vault.root), str(self.doc("w.md", b"# W\n\nWater wheel pump uses river current.")))
        with mock.patch.object(forge, "_record_index", side_effect=KeyboardInterrupt):
            code, out = self.run_forge("index", str(self.vault.root))
        self.assertEqual(code, forge.EXIT_INTERRUPTED)
        code, out = self.verify_strict()
        self.assertEqual(code, 1)                                   # published but not yet recorded
        code, out = self.run_forge("index", str(self.vault.root))
        self.assertEqual(code, 0, out)
        self.assertIn("interrupted run", out)
        self.assertIn("up to date", out)                            # adopted, not rebuilt
        self.assertVerifyPass()
        self.assertNotIn("pending_index", json.loads((self.vault.root / "vault.json").read_text()))

    @needs_pdf
    def test_large_pdfs_are_parsed_in_a_limited_child_process(self):
        import pypdf
        with mock.patch.object(forge, "INPROCESS_PDF_BYTES", 0):
            pages, title, status = forge.pdf_pages_isolated(pypdf, WATER_PDF)
            self.assertEqual(status, "ok")
            self.assertIn("eight drops", pages[2])
            with mock.patch.object(forge, "PDF_CHILD_SECONDS", 0.001):
                self.assertEqual(forge.pdf_pages_isolated(pypdf, WATER_PDF)[2], "timeout")

    def test_chunk_text(self):
        chunks = forge.chunk_text("Purifi-\ncation of water\nworks.\n\n" + "Long sentence here. " * 200)
        self.assertTrue(chunks[0].startswith("Purification of water works."))
        self.assertTrue(all(len(c) <= 1400 for c in chunks))
        self.assertEqual(forge.chunk_text("tiny"), [])

    def test_schema_matches_the_reader(self):
        self.assertEqual(forge.DOC_INDEX_SCHEMA, library.DOC_INDEX_SCHEMA)
        self.assertEqual(forge.DOC_INDEX_REL, library.DOC_INDEX_REL)


class AddRemoveTests(IndexCase):
    def test_add_file_and_folder(self):
        folder = self.src / "Solar kit"
        self.doc("Solar kit/wiring.pdf", WATER_PDF)
        self.doc("Solar kit/sub/panel.txt", b"panel notes")
        self.doc("Solar kit/.hidden/secret.txt", b"x")
        self.doc("Solar kit/skip.exe", b"MZ")
        code, out = self.run_forge("add", str(self.vault.root), str(folder))
        self.assertEqual(code, 0, out)
        records = forge.Vault.open(self.vault.root).file_records()
        self.assertEqual(sorted(r for r in records if r.startswith("docs/")),
                         ["docs/Solar kit/sub/panel.txt", "docs/Solar kit/wiring.pdf"])
        self.assertEqual(records["docs/Solar kit/wiring.pdf"]["integrity"], "local-sha256")
        code, out = self.verify_strict()                    # skipped files (.exe, hidden) never reach the Vault
        self.assertEqual(code, 0, out)

    def test_add_prints_section(self):
        stl = self.doc("hook.stl", b"solid hook\nendsolid hook\n")
        code, out = self.run_forge("add", str(self.vault.root), str(stl), "--to", "prints")
        self.assertEqual(code, 0, out)
        self.assertIn("armory/user/hook.stl", forge.Vault.open(self.vault.root).file_records())
        code, out = self.run_forge("add", str(self.vault.root), str(stl))
        self.assertEqual(code, 1)
        self.assertIn("not accepted for docs", out)

    def test_same_file_twice_and_replace(self):
        path = self.doc("a.txt", b"one")
        self.assertEqual(self.run_forge("add", str(self.vault.root), str(path))[0], 0)
        code, out = self.run_forge("add", str(self.vault.root), str(path))
        self.assertIn("0 file(s) added, 1 already present", out)
        path.write_bytes(b"two")
        code, out = self.run_forge("add", str(self.vault.root), str(path))
        self.assertEqual(code, 1)
        self.assertIn("--replace", out)
        code, out = self.run_forge("add", str(self.vault.root), str(path), "--replace")
        self.assertEqual(code, 0, out)
        self.assertEqual(forge.os_path(self.vault.root, "docs/a.txt").read_bytes(), b"two")
        self.assertVerifyPass()

    def test_rejects_unsafe_names_and_case_collisions(self):
        self.run_forge("add", str(self.vault.root), str(self.doc("Plan.md", b"# p\n")))
        code, out = self.run_forge("add", str(self.vault.root), str(self.doc("other/plan.md", b"# q\n")))
        self.assertEqual(code, 1)
        self.assertIn("letter case", out)
        if os.name == "posix":
            code, out = self.run_forge("add", str(self.vault.root), str(self.doc("bad:name.md", b"x")))
            self.assertEqual(code, 1)
            self.assertIn("not allowed", out)

    def test_space_check(self):
        path = self.doc("big.txt", b"x" * 1000)
        with mock.patch.object(forge.shutil, "disk_usage", return_value=mock.Mock(free=1000)):
            code, out = self.run_forge("add", str(self.vault.root), str(path))
        self.assertEqual(code, forge.EXIT_SPACE, out)

    def test_remove_only_operator_files(self):
        self.vault.record_item("zim-x", {"kind": "kiwix", "title": "t", "category": "survival", "files": [
            {"path": "knowledge/zim/x.zim", "sha256": "0" * 64, "size": 1, "integrity": "upstream-sha256"}]})
        code, out = self.run_forge("remove", str(self.vault.root), "knowledge/zim/x.zim")
        self.assertEqual(code, 1)
        self.assertIn("catalogue item", out)
        self.assertEqual(self.run_forge("remove", str(self.vault.root), "docs/none.md")[0], 1)
        self.run_forge("add", str(self.vault.root), str(self.doc("x.md", b"# x\n")))
        code, out = self.run_forge("remove", str(self.vault.root), "docs\\x.md")
        self.assertEqual(code, 0, out)
        index = json.loads((self.vault.root / "vault.json").read_text())
        self.assertNotIn("local-docs", index["items"])
        self.assertNotIn("docs/x.md", (self.vault.root / "MANIFEST.sha256").read_text())


@unittest.skipUnless(os.environ.get("FORGE_TEST_EXFAT"), "set FORGE_TEST_EXFAT to a folder on an exFAT volume")
class ExfatIndexTests(IndexTests):
    base_dir = "exfat"


@unittest.skipUnless(os.environ.get("FORGE_TEST_EXFAT"), "set FORGE_TEST_EXFAT to a folder on an exFAT volume")
class ExfatAddRemoveTests(AddRemoveTests):
    base_dir = "exfat"


if __name__ == "__main__":
    unittest.main()
