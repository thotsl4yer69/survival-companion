"""S2 FIELD-KNOWLEDGE tests: retrieval, citation checks, signed source links and the app endpoints.

Fake kiwix-serve / Ollama servers below exist only in this test file; they reproduce the real wire formats
captured from kiwix-serve 3.8.2 and Ollama 0.40.17 (AND-semantics search, OPDS catalogue, chat/embed JSON).
LiveLibraryTests run against real services when BLACKBOX_LIVE_VAULT is set (see campaign/STATUS.md).
"""
from __future__ import annotations

import hashlib
import http.server
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import app  # noqa: E402
import library  # noqa: E402
from pdf_fixture import make_pdf  # noqa: E402

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


NOREDIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())


# --------------------------------------------------------------------------- fake services (tests only)

ARTICLES = {
    ("survival_en_2026-01", "Water_purification"): ("Water purification", """
<html><head><title>Water purification</title><script>stealToken()</script></head><body>
<nav>Main menu Random article</nav><h1>Water purification</h1>
<p>Water purification is the process of removing undesirable chemicals and biological contaminants from water.
Boiling water at a rolling boil for 1 minute kills most pathogens, including Giardia cysts.</p>
<h2>Chlorination</h2><p>Unscented household bleach can disinfect clear water: add 2 drops per litre and wait 30 minutes
before drinking. Cloudy water needs twice the dose.</p>
<div class="reflist"><p>Reference junk that must not be indexed water boil boil boil.</p></div>
<img src="./_assets_/drop.png"></body></html>"""),
    ("survival_en_2026-01", "Fire_starting"): ("Fire starting", """
<html><head><title>Fire starting</title></head><body><h1>Fire starting</h1>
<p>A ferrocerium rod throws hot sparks onto dry tinder such as birch bark or cotton wool with petroleum jelly.
Build the fire in a sheltered spot and keep water nearby.</p></body></html>"""),
}
BOOKS = [{"id": "11111111-2222-3333-4444-555555555555", "book": "survival_en_2026-01", "title": "Survival Wiki",
          "name": "survival_en", "language": "eng"}]


def words_of(html):
    return set(re.findall(r"[a-z0-9]+", re.sub(r"<[^>]+>", " ", html).lower()))


class FakeKiwix(http.server.BaseHTTPRequestHandler):
    calls: list = []

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="text/xml", headers=None):
        body = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        FakeKiwix.calls.append(self.path)
        if url.path == "/catalog/v2/entries":
            entries = "".join(f"""<entry><id>urn:uuid:{b['id']}</id><title>{b['title']}</title><name>{b['name']}</name>
<language>{b['language']}</language><category>test</category><tags>_ftindex:yes</tags><articleCount>2</articleCount>
<mediaCount>1</mediaCount><link type="text/html" href="/content/{b['book']}" /></entry>""" for b in BOOKS)
            return self._send(200, f'<?xml version="1.0" encoding="UTF-8"?><feed xmlns="http://www.w3.org/2005/Atom">'
                                   f'<totalResults>{len(BOOKS)}</totalResults>{entries}</feed>', "application/atom+xml")
        if url.path == "/search":
            q = urllib.parse.parse_qs(url.query)
            ids = q.get("books.id", [])
            if any(i not in {b["id"] for b in BOOKS} for i in ids):
                return self._send(400, "<error>No such book</error>")
            want = set(re.findall(r"[a-z0-9]+", q.get("pattern", [""])[0].lower()))
            hits = [(book, path, title) for (book, path), (title, html) in ARTICLES.items()
                    if want and want <= words_of(html)]                     # kiwix joins words with AND
            size = int(q.get("pageLength", ["25"])[0])
            items = "".join(f"<item><title>{t}</title><link>/content/{b}/{p}</link><description>...<b>{' '.join(want)}</b>..."
                            f"</description><book><title>Survival Wiki</title></book><wordCount>99</wordCount></item>"
                            for b, p, t in hits[:size])
            return self._send(200, '<?xml version="1.0" encoding="UTF-8"?><rss version="2.0" '
                                   'xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/"><channel>'
                                   f"<opensearch:totalResults>{len(hits)}</opensearch:totalResults>{items}</channel></rss>",
                              "application/rss+xml")
        m = re.fullmatch(r"/content/([^/]+)/?(.*)", url.path)
        if m:
            book, entry = m.group(1), urllib.parse.unquote(m.group(2))
            if entry == "":
                return self._send(302, b"", headers={"Location": f"/content/{book}/Water_purification"})
            if entry == "outside":
                return self._send(302, b"", headers={"Location": "https://evil.example/"})
            if (book, entry) in ARTICLES:
                return self._send(200, ARTICLES[(book, entry)][1], "text/html",
                                  {"Content-Security-Policy": "sandbox allow-scripts allow-same-origin"})
            if entry == "_assets_/drop.png":
                return self._send(200, b"\x89PNG fake", "image/png")
            if entry == "files/Manual (1).pdf":
                data = b"%PDF-" + bytes(range(256)) * 8
                rng = self.headers.get("Range")
                if rng:
                    a, b = rng.split("=")[1].split("-")
                    a, b = int(a), int(b) if b else len(data) - 1
                    if a >= len(data):
                        return self._send(416, b"", "text/plain", {"Content-Range": f"bytes */{len(data)}"})
                    return self._send(206, data[a:b + 1], "application/pdf",
                                      {"Content-Range": f"bytes {a}-{b}/{len(data)}", "Accept-Ranges": "bytes"})
                return self._send(200, data, "application/pdf", {"Accept-Ranges": "bytes"})
            if entry == "app.js":
                return self._send(200, b"alert(document.cookie)", "application/javascript")
            if entry == "files/Инструкция по воде.pdf":
                return self._send(200, b"%PDF-1.4 unicode", "application/pdf")
            if entry == "weird.bin":
                return self._send(200, b"MZ", "application/x-msdownload")
            return self._send(404, "not found", "text/plain")
        return self._send(404, "not found", "text/plain")


class FakeOllama(http.server.BaseHTTPRequestHandler):
    reply = "Boil water at a rolling boil for 1 minute to kill Giardia [1]."
    thinking = ""
    done_reason = "stop"
    reject_think = False
    stream_delay = 0.0      # seconds before each streamed chunk (simulates a slow model)
    load_delay = 0.0        # seconds before the first streamed byte (simulates loading the model)
    aborted = 0             # streamed replies the client hung up on (what makes the real Ollama stop)
    chunked = False         # HTTP/1.1 chunked transfer, as the real Ollama streams
    chats: list = []
    verifies: list = []     # entailment-check requests (format schema); kept apart from the answer requests
    verdict = "entailed"    # what the verifier says about every claim
    models = [{"name": "qwen3:4b", "size": 2500000000, "details": {"family": "qwen3"}},
              {"name": "all-minilm:22m", "size": 46000000, "details": {"family": "bert"}}]

    def log_message(self, *a):
        pass

    def _json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/api/tags":
            return self._json(200, {"models": FakeOllama.models})
        if self.path == "/api/version":
            return self._json(200, {"version": "0.40.17"})
        self._json(404, {"error": "not found"})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/api/show":
            caps = ["embedding"] if "minilm" in body["model"] else ["completion"]
            return self._json(200, {"capabilities": caps})
        if self.path == "/api/embed":
            def vec(t):
                t = t.lower()
                return [t.count("boil") + 0.1, t.count("bleach") + 0.1, t.count("fire") + 0.1]
            return self._json(200, {"embeddings": [vec(x) for x in body["input"]]})
        if self.path == "/api/chat":
            if isinstance(body.get("format"), dict):
                FakeOllama.verifies.append(body)
                items = json.loads(body["messages"][-1]["content"])
                content = json.dumps({"results": [{"id": it["id"], "label": FakeOllama.verdict} for it in items]})
                if body.get("stream"):
                    return self._stream(content, thinking="")
                return self._json(200, {"message": {"role": "assistant", "content": content}, "done": True,
                                        "done_reason": "stop", "eval_count": 10, "prompt_eval_count": 100})
            FakeOllama.chats.append(body)
            if FakeOllama.reject_think and "think" in body:
                return self._json(400, {"error": f'"{body["model"]}" does not support thinking'})
            if body.get("stream"):
                return self._stream()
            message = {"role": "assistant", "content": FakeOllama.reply}
            if FakeOllama.thinking:
                message["thinking"] = FakeOllama.thinking
            return self._json(200, {"message": message, "done": True, "done_reason": FakeOllama.done_reason,
                                    "eval_count": 20, "prompt_eval_count": 300, "total_duration": 1000})
        self._json(404, {"error": "not found"})


    def _stream(self, reply=None, thinking=None):
        """NDJSON like Ollama's stream=true: thinking chunks, then the answer a few words at a time."""
        reply = FakeOllama.reply if reply is None else reply
        thinking = FakeOllama.thinking if thinking is None else thinking
        pieces = [{"thinking": w + " "} for w in thinking.split()]
        words = reply.split(" ")
        pieces += [{"content": " ".join(words[i:i + 3]) + (" " if i + 3 < len(words) else "")}
                   for i in range(0, len(words), 3)]
        chunked = FakeOllama.chunked

        def emit(obj, split=False):
            data = (json.dumps(obj) + "\n").encode()
            if chunked:      # split a line across chunks too: the client must join them
                halves = [data[:len(data) // 2], data[len(data) // 2:]] if split else [data]
                for h in halves:
                    self.wfile.write(b"%x\r\n" % len(h) + h + b"\r\n")
            else:
                self.wfile.write(data)
            self.wfile.flush()

        try:
            if chunked:
                self.protocol_version = "HTTP/1.1"
                self.close_connection = True
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            if chunked:
                self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            time.sleep(FakeOllama.load_delay)
            for n, piece in enumerate(pieces):
                time.sleep(FakeOllama.stream_delay)
                emit({"message": {"role": "assistant", "content": "", **piece}, "done": False}, split=n % 2 == 1)
            emit({"message": {"role": "assistant", "content": ""}, "done": True, "done_reason": FakeOllama.done_reason,
                  "eval_count": len(pieces), "prompt_eval_count": 300, "total_duration": 1000})
            if chunked:
                self.wfile.write(b"0\r\n\r\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            FakeOllama.aborted += 1


def serve(handler):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def dead_url():
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return f"http://127.0.0.1:{s.getsockname()[1]}"


def build_vault(root: Path) -> Path:
    """A Vault with one tracked doc, one untracked file and a document index (as forge index writes it)."""
    vault = root / "BLACKBOX"
    (vault / "docs").mkdir(parents=True)
    (vault / "knowledge" / "index").mkdir(parents=True)
    pdf = make_pdf(["Generator manual", "Change the oil every 100 hours of running time."])
    (vault / "docs" / "generator.pdf").write_bytes(pdf)
    (vault / "docs" / "untracked.pdf").write_bytes(pdf)
    sys.path.insert(0, str(ROOT / "forge"))
    import forge  # noqa
    db = sqlite3.connect(str(vault / "knowledge" / "index" / "documents.sqlite3"))
    db.executescript(forge.INDEX_SCHEMA_SQL)
    db.executemany("INSERT INTO meta VALUES(?,?)", [("schema", str(library.DOC_INDEX_SCHEMA)), ("built_utc", "x")])
    db.execute("INSERT INTO sources VALUES('knowledge/zim/survival_en_2026-01.zim','zim','f','survival_en_2026-01',"
               "?, 'Survival Wiki',1,1,0,'x')", (BOOKS[0]["id"],))
    db.execute("INSERT INTO docs(id,source,path,title,author,pages) VALUES(1,'knowledge/zim/survival_en_2026-01.zim',"
               "'files/Manual (1).pdf','Giardia field manual','EPA',3)")
    db.execute("INSERT INTO passages(text,title,doc_id,page) VALUES(?,?,1,2)",
               ("Giardia cysts are killed by boiling water for one minute; iodine is less reliable against Giardia "
                "in cold water so allow a longer contact time.", "Giardia field manual"))
    db.execute("INSERT INTO sources VALUES('docs/generator.pdf','file','g','','','Vault documents',1,1,0,'x')")
    db.execute("INSERT INTO docs(id,source,path,title,pages) VALUES(2,'docs/generator.pdf','docs/generator.pdf',"
               "'Generator manual',2)")
    db.execute("INSERT INTO passages(text,title,doc_id,page) VALUES(?,?,2,2)",
               ("Change the generator oil every 100 hours of running time and check the spark plug.", "Generator manual"))
    db.commit()
    db.close()
    sha = hashlib.sha256(pdf).hexdigest()
    index = {"schema": 1, "kind": "blackbox-vault", "vault_id": "t", "label": "TEST", "items": {
        "local-docs": {"kind": "local", "files": [{"path": "docs/generator.pdf", "sha256": sha, "size": len(pdf)}]}}}
    (vault / "vault.json").write_text(json.dumps(index))
    return vault


# --------------------------------------------------------------------------- unit tests

class TextTests(unittest.TestCase):
    def test_words_terms_numbers(self):
        self.assertEqual(library.content_words("How do I purify the water, and how long to boil water?"),
                         ["purify", "water", "long", "boil"])
        self.assertEqual(library.stem("purifies"), "purify")
        self.assertEqual(library.terms("Boiling bottles"), ["boil", "bottle"])
        self.assertEqual(library.numbers("Use 1,000 ml or 2.50 L; wait 30 minutes"), {"1000", "2.5", "30"})
        self.assertEqual(library.numbers("add one minute per thousand metres"), {"1", "1000"})

    def test_sentence_split_keeps_trailing_citation(self):
        self.assertEqual(library.split_sentences("Boil it for 1 minute. [2] Then cool it [3].\n1. Store it [1]"),
                         ["Boil it for 1 minute [2].", "Then cool it [3].", "1. Store it [1]"])
        self.assertEqual(library.split_sentences("Use 2.5 L. Then [1, 2]."), ["Use 2.5 L.", "Then [1, 2]."])

    def test_passages_are_bounded(self):
        text = ("Word " * 30 + ". ") * 60
        parts = library.split_passages(text)
        self.assertTrue(parts)
        self.assertTrue(all(len(p) <= library.PASSAGE_MAX for p in parts))
        self.assertEqual(library.split_passages("too short"), [])

    def test_html_extraction_skips_scripts_nav_and_references(self):
        title, blocks = library.html_blocks(ARTICLES[("survival_en_2026-01", "Water_purification")][1].encode())
        text = " ".join(t for _, t in blocks)
        self.assertEqual(title, "Water purification")
        self.assertIn("rolling boil", text)
        self.assertNotIn("stealToken", text)
        self.assertNotIn("Main menu", text)
        self.assertNotIn("Reference junk", text)
        self.assertIn(("Chlorination", blocks[-1][1]), blocks)

    def test_html_extraction_survives_broken_markup(self):
        title, blocks = library.html_blocks(b"<div class='navbox'><div>x</div><p>never closed <b>bold")
        self.assertEqual(blocks, [])
        title, blocks = library.html_blocks(b"<p>ok text here</p><script>if(a<b){}</script><p>after</p>")
        self.assertEqual([t for _, t in blocks], ["ok text here", "after"])


class CitationTests(unittest.TestCase):
    def setUp(self):
        self.passages = [
            library.Passage("document", "Water", "Manual", "Boil water for 1 minute to kill Giardia cysts.", {"kind": "x"}),
            library.Passage("article", "Bleach", "Wiki", "Add 2 drops of bleach per litre and wait 30 minutes.", {"kind": "y"}),
        ]

    def test_valid_answer(self):
        sentences, checks = library.check_answer("Boil water for 1 minute [1]. Add 2 drops of bleach per litre [2].",
                                                 self.passages)
        self.assertEqual([s["refs"] for s in sentences], [[1], [2]])
        self.assertEqual(checks, {"cited": 2, "uncited": 0, "invalid_refs": 0, "weak": 0, "unsupported_numbers": 0,
                                  "refusal_lines": 0})

    def test_invalid_weak_numbers_uncited(self):
        sentences, checks = library.check_answer(
            "Boil water for 10 minutes [1]. Use a solar still near volcanoes for safety [2]. "
            "Quantum filters remove everything always [7]. Nobody knows this without any citation here.", self.passages)
        self.assertEqual(checks["invalid_refs"], 1)
        self.assertEqual(checks["unsupported_numbers"], 1)
        self.assertIn("number-not-in-source:10", sentences[0]["flags"])
        self.assertIn("weak-support", sentences[1]["flags"])
        self.assertIn("invalid-citation", sentences[2]["flags"])
        self.assertIn("uncited", sentences[3]["flags"])

    def test_multi_refs_and_refusal(self):
        sentences, checks = library.check_answer("Boil or bleach the water [1, 2].", self.passages)
        self.assertEqual(sentences[0]["refs"], [1, 2])
        sentences, checks = library.check_answer(library.NOT_COVERED, self.passages)
        self.assertEqual(checks["uncited"], 0)


class LinkTests(unittest.TestCase):
    def test_sign_and_check(self):
        signer = library.LinkSigner(b"k" * 32)
        exp, mac = signer.sign("c:book")
        self.assertTrue(signer.check("c:book", exp, mac))
        self.assertFalse(signer.check("c:other", exp, mac))
        self.assertFalse(signer.check("c:book", exp, "A" * 22))
        self.assertFalse(signer.check("c:book", exp, mac, now=exp + 1))
        self.assertFalse(library.LinkSigner(b"x" * 32).check("c:book", exp, mac))
        url = signer.book_url("survival_en", "files/Manual%20(1).pdf", page=3)
        self.assertRegex(url, r"^/library/c/\d+/[A-Za-z0-9_-]{22}/survival_en/files/Manual%20\(1\)\.pdf#page=3$")
        self.assertIn("/library/d/", signer.file_url("docs/a b.pdf"))

    def test_clean_content_path(self):
        self.assertEqual(library.clean_content_path("files/Water (1).pdf"), "files/Water%20(1).pdf")
        self.assertEqual(library.clean_content_path("A/B%20C"), "A/B%20C")
        for bad in ("../x", "a/../../x", "%2e%2e/search", "..%2Fsearch", "/abs", "a\\b", "a/./b", "x%00y"):
            self.assertIsNone(library.clean_content_path(bad), bad)

    def test_content_policy(self):
        for ctype in ("text/html", "text/html; charset=utf-8", "image/svg+xml", "application/xhtml+xml", "text/xml"):
            mode, headers = library.content_policy(ctype)
            self.assertEqual(mode, "sandbox")
            self.assertIn("sandbox", headers["Content-Security-Policy"])
            self.assertNotIn("allow-same-origin", headers["Content-Security-Policy"])
            self.assertNotIn("allow-scripts", headers["Content-Security-Policy"])
        self.assertEqual(library.content_policy("application/pdf"), ("inline", {}))
        self.assertEqual(library.content_policy("image/webp")[0], "inline")
        self.assertEqual(library.content_policy("application/x-msdownload")[0], "attachment")

    def test_local_urls_only(self):
        for ok in ("http://127.0.0.1:8790", "http://localhost:11434/", "http://192.168.1.20:8790", "http://[::1]:1"):
            library.check_local_url(ok, "x")
        for bad in ("https://127.0.0.1:1", "http://8.8.8.8:80", "http://example.com:80", "http://u:p@127.0.0.1:1",
                    "http://127.0.0.1:1/api", "http://127.0.0.1:0", "ftp://127.0.0.1"):
            with self.assertRaises(ValueError, msg=bad):
                library.check_local_url(bad, "x")


class VaultFileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.vault = build_vault(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_find_vault(self):
        self.assertEqual(library.find_vault(str(self.tmp)), self.vault.resolve())
        self.assertEqual(library.find_vault(str(self.vault)), self.vault.resolve())
        self.assertIsNone(library.find_vault(str(self.tmp / "nope")))
        self.assertIsNone(library.find_vault(""))

    def test_resolve_only_tracked_files(self):
        files = library.VaultFiles(self.vault)
        self.assertIsNotNone(files.resolve("docs/generator.pdf", ("docs/",)))
        for bad in ("docs/untracked.pdf", "vault.json", "docs/../vault.json", "docs/generator.pdf/..", "docs\\x"):
            self.assertIsNone(files.resolve(bad, ("docs/",)), bad)
        self.assertIsNone(files.resolve("docs/generator.pdf", ("armory/",)))
        if os.name == "posix":
            (self.vault / "docs" / "generator.pdf").unlink()
            (self.vault / "docs" / "generator.pdf").symlink_to(self.vault / "vault.json")
            self.assertIsNone(files.resolve("docs/generator.pdf", ("docs/",)))

    def test_doc_index_read_only_mode(self):
        idx = library.DocIndex(self.vault / library.DOC_INDEX_REL)
        with mock.patch("library.os.access", return_value=False):
            found = idx.search(["giardia"])
        self.assertEqual(found[0].page, 2)
        self.assertEqual(found[0].ref["path"], "files/Manual%20(1).pdf")
        self.assertEqual(idx.stats()["documents"], 2)

    def test_doc_index_wrong_schema(self):
        db = sqlite3.connect(str(self.vault / library.DOC_INDEX_REL))
        db.execute("UPDATE meta SET value='99' WHERE key='schema'")
        db.commit()
        db.close()
        with self.assertRaises(library.ServiceError):
            library.DocIndex(self.vault / library.DOC_INDEX_REL).search(["giardia"])


# --------------------------------------------------------------------------- library + app against fakes

class FakeServiceCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.kiwix = serve(FakeKiwix)
        cls.ollama = serve(FakeOllama)
        cls.kiwix_url = f"http://127.0.0.1:{cls.kiwix.server_address[1]}"
        cls.ollama_url = f"http://127.0.0.1:{cls.ollama.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        for srv in (cls.kiwix, cls.ollama):
            srv.shutdown()
            srv.server_close()

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.vault = build_vault(self.tmp)
        FakeOllama.reply = "Boil water at a rolling boil for 1 minute to kill Giardia [1]."
        FakeOllama.thinking = ""
        FakeOllama.done_reason = "stop"
        FakeOllama.reject_think = False
        FakeOllama.stream_delay = FakeOllama.load_delay = 0.0
        FakeOllama.aborted = 0
        FakeOllama.chunked = False
        FakeOllama.chats = []
        FakeOllama.verifies = []
        FakeOllama.verdict = "entailed"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def lib(self, **kw):
        args = dict(vault=str(self.vault), kiwix_url=self.kiwix_url, ollama_url=self.ollama_url)
        args.update(kw)
        return library.Library(**args)


class LibraryTests(FakeServiceCase):
    def test_status_all_up(self):
        s = self.lib().status()
        self.assertTrue(s["vault"]["present"])
        self.assertEqual([b["title"] for b in s["kiwix"]["books"]], ["Survival Wiki"])
        self.assertEqual(s["documents"]["documents"], 2)
        self.assertEqual((s["ollama"]["chat_model"], s["ollama"]["embed_model"]), ("qwen3:4b", "all-minilm:22m"))

    def test_status_everything_down(self):
        started = time.monotonic()
        s = library.Library(vault=str(self.tmp / "missing"), kiwix_url=dead_url(), ollama_url=dead_url()).status()
        # quick even on Windows, where a closed loopback port used to cost ~2 s per probe
        self.assertLess(time.monotonic() - started, 2.0)
        self.assertFalse(s["vault"]["present"] or s["kiwix"]["reachable"] or s["documents"]["present"]
                         or s["ollama"]["reachable"])

    def test_dead_loopback_service_fails_fast(self):
        started = time.monotonic()
        with self.assertRaisesRegex(library.ServiceError, "unreachable"):
            library.http_request(dead_url() + "/api/tags", timeout=10)
        self.assertLess(time.monotonic() - started, 1.5)
        self.assertIsNone(library.loopback_closed("http://192.168.1.10:1/x"))     # not loopback: not probed
        self.assertIsNone(library.loopback_closed(self.ollama_url + "/api/tags"))    # running: no reason

    def test_relaxed_kiwix_search_finds_long_questions(self):
        lib = self.lib()
        hits = lib.kiwix.search(["safest", "way", "boil", "water", "giardia"], 10)   # AND of all words finds nothing
        self.assertEqual([h["path"] for h in hits], ["Water_purification"])

    def test_retrieval_merges_sources_and_ranks(self):
        lib = self.lib(local_search=lambda words, n: [{"slug": "water", "title": "Water notes",
                                                         "body": "My own note: boil water from the creek for one minute "
                                                                 "before drinking, the tank water is fine."}])
        passages, diag = lib.retrieve("How long do I boil water to kill Giardia?")
        kinds = {p.kind for p in passages}
        self.assertEqual(kinds, {"local", "document", "article"})
        self.assertEqual(diag["embedding"], "all-minilm:22m")
        self.assertFalse(diag["errors"])
        self.assertTrue(all(p.score > 0 for p in passages))

    def test_model_answer_accepted(self):
        r = self.lib().ask("How do I kill Giardia in water?")
        self.assertEqual(r["mode"], "model")
        self.assertEqual(r["model"], "qwen3:4b")
        self.assertTrue(r["sentences"][0]["refs"])
        chat = FakeOllama.chats[-1]
        self.assertNotIn("think", chat)           # left to the model: thinking-only Qwen3 ignores False
        self.assertEqual((chat["options"]["num_predict"], chat["options"]["num_ctx"]), (2048, 8192))
        self.assertIn("[1]", chat["messages"][1]["content"])

    def test_uncited_model_answer_falls_back(self):
        FakeOllama.reply = "Just boil it well and let it cool, trust me."
        r = self.lib().ask("How do I kill Giardia in water?")
        self.assertEqual(r["mode"], "extractive")
        self.assertTrue(any("cites no source" in n for n in r["notes"]), r["notes"])
        self.assertTrue(all(s["refs"] for s in r["sentences"]))

    def test_refusal_quotes_passages(self):
        FakeOllama.reply = library.NOT_COVERED
        r = self.lib().ask("How do I kill Giardia in water?")
        self.assertEqual(r["mode"], "extractive")
        self.assertTrue(any("do not answer" in n for n in r["notes"]))

    def test_trailing_refusal_dropped_from_cited_answer(self):
        FakeOllama.reply = "Boil water for 1 minute [1]. " + library.NOT_COVERED
        r = self.lib().ask("How do I kill Giardia in water?")
        self.assertEqual(r["mode"], "model")
        self.assertNotIn(library.NOT_COVERED, r["answer"])

    def test_invalid_reference_withholds_the_answer(self):
        # A citation to a source that does not exist fails the answer gate: the passages are quoted instead.
        FakeOllama.reply = "Boil water for 1 minute [1]. Iodine works on everything [9]."
        r = self.lib().ask("How do I kill Giardia in water?")
        self.assertEqual(r["mode"], "extractive")
        self.assertIn("safety_warning", r)
        self.assertTrue(any("missing a valid citation" in n for n in r["notes"]), r["notes"])

    def test_answer_the_verifier_does_not_entail_is_withheld(self):
        FakeOllama.verdict = "contradicted"
        r = self.lib().ask("How do I kill Giardia in water?")
        self.assertEqual(r["mode"], "extractive")
        self.assertTrue(any("not entailed" in n for n in r["notes"]), r["notes"])
        self.assertEqual(len(FakeOllama.verifies), 1)
        self.assertIs(FakeOllama.verifies[0]["think"], False)

    def test_think_flag_retry(self):
        FakeOllama.reject_think = True
        with mock.patch.dict(os.environ, {"BLACKBOX_OLLAMA_THINK": "false"}):
            r = self.lib().ask("How do I kill Giardia in water?")
        self.assertEqual(r["mode"], "model")
        self.assertIs(FakeOllama.chats[-2]["think"], False)
        self.assertNotIn("think", FakeOllama.chats[-1])

    def test_model_settings_from_environment(self):
        env = {"BLACKBOX_OLLAMA_THINK": "false", "BLACKBOX_OLLAMA_NUM_PREDICT": "777", "BLACKBOX_OLLAMA_NUM_CTX": "4096"}
        with mock.patch.dict(os.environ, env):
            self.lib().ask("How do I kill Giardia in water?")
        chat = FakeOllama.chats[-1]
        self.assertIs(chat["think"], False)
        self.assertEqual((chat["options"]["num_predict"], chat["options"]["num_ctx"]), (777, 4096))
        for bad in ({"BLACKBOX_OLLAMA_NUM_PREDICT": "lots"}, {"BLACKBOX_OLLAMA_THINK": "maybe"},
                    {"BLACKBOX_OLLAMA_TIMEOUT": "0"}):
            with self.subTest(env=bad), mock.patch.dict(os.environ, bad), self.assertRaises(ValueError):
                self.lib().ask("How do I kill Giardia in water?")

    def test_budget_spent_reasoning_is_explained_and_passages_quoted(self):
        FakeOllama.reply, FakeOllama.thinking, FakeOllama.done_reason = "", "Hmm. " * 300, "length"
        r = self.lib().ask("How do I kill Giardia in water?")
        self.assertEqual(r["mode"], "extractive")
        self.assertTrue(any("BLACKBOX_OLLAMA_NUM_PREDICT" in n and "reasoning" in n for n in r["notes"]), r["notes"])
        self.assertEqual(r["generation"]["done_reason"], "length")
        self.assertTrue(r["generation"]["thinking_chars"] > 0)

    def test_think_blocks_removed_closed_or_cut_off(self):
        FakeOllama.reply = "<think>The user wants Giardia advice.</think>Boil water for 1 minute [1]."
        r = self.lib().ask("How do I kill Giardia in water?")
        self.assertEqual(r["mode"], "model")
        self.assertNotIn("think", r["answer"].lower())
        FakeOllama.reply, FakeOllama.done_reason = "<think>Never closed because the budget ran out", "length"
        r = self.lib().ask("How do I kill Giardia in water?")
        self.assertEqual(r["mode"], "extractive")
        self.assertTrue(any("reasoning" in n for n in r["notes"]), r["notes"])

    def test_cut_off_answer_is_noted(self):
        FakeOllama.reply, FakeOllama.done_reason = "Boil water for 1 minute [1].", "length"
        r = self.lib().ask("How do I kill Giardia in water?")
        self.assertEqual(r["mode"], "model")
        self.assertTrue(any("cut off" in n for n in r["notes"]), r["notes"])

    def test_ollama_down(self):
        r = self.lib(ollama_url=dead_url()).ask("How do I kill Giardia in water?")
        self.assertEqual(r["mode"], "extractive")
        self.assertTrue(any("unavailable" in n for n in r["notes"]))

    def test_no_chat_model_installed(self):
        with mock.patch.object(FakeOllama, "models", [{"name": "all-minilm:22m", "size": 1, "details": {"family": "bert"}}]):
            r = self.lib().ask("How do I kill Giardia in water?")
        self.assertEqual(r["mode"], "extractive")
        self.assertTrue(any("No local chat model" in n for n in r["notes"]))

    def test_kiwix_down_documents_still_answer(self):
        r = self.lib(kiwix_url=dead_url()).ask("How do I kill Giardia in water?", use_model=False)
        self.assertEqual(r["mode"], "extractive")
        self.assertEqual(r["sources"][0]["kind"], "document")
        self.assertTrue(r["retrieval"]["errors"])

    def test_no_vault_local_only(self):
        lib = library.Library(vault="", kiwix_url=dead_url(), ollama_url=dead_url(),
                              local_search=lambda w, n: [{"slug": "fire", "title": "Fire notes",
                                                          "body": "Keep a ferro rod and cotton wool in the kit for fire."}])
        r = lib.ask("How do I start a fire?", use_model=False)
        self.assertEqual([s["kind"] for s in r["sources"]], ["local"])

    def test_nothing_matches(self):
        r = self.lib(kiwix_url=dead_url()).ask("xylophone quaternion")
        self.assertEqual(r["mode"], "none")
        self.assertEqual(r["answer"], library.NOT_COVERED)

    def test_busy(self):
        lib = self.lib()
        lib.slots.acquire()
        lib.slots.acquire()
        with mock.patch.object(lib.slots, "acquire", return_value=False):
            with self.assertRaises(library.Busy):
                lib.ask("water")


class AppLibraryTests(FakeServiceCase):
    TOKEN = "library-test-token-0123456789-abcdef"

    def setUp(self):
        super().setUp()
        self.host = app.Blackbox(str(self.tmp / "app.sqlite3"), token=self.TOKEN, vault=str(self.vault),
                                 kiwix_url=self.kiwix_url, ollama_url=self.ollama_url)
        self.srv = app.Server(("127.0.0.1", 0), self.host)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        super().tearDown()

    def call(self, path, payload=None, token=True, headers=None, opener=OPENER):
        hdr = dict(headers or {})
        if token:
            hdr["Authorization"] = "Bearer " + self.TOKEN
        data = json.dumps(payload).encode() if payload is not None else None
        if data:
            hdr["Content-Type"] = "application/json"
        try:
            with opener.open(urllib.request.Request(self.base + path, data=data, headers=hdr), timeout=20) as r:
                return r.status, r.headers, r.read()
        except urllib.error.HTTPError as err:
            return err.code, err.headers, err.read()

    def ask(self, q, use_model=True):
        code, _, body = self.call("/api/ask", {"question": q, "use_model": use_model})
        return code, json.loads(body)

    def test_ask_requires_token_and_valid_input(self):
        self.assertEqual(self.call("/api/ask", {"question": "water"}, token=False)[0], 401)
        self.assertEqual(self.call("/api/ask", {"question": ""})[0], 400)
        self.assertEqual(self.call("/api/ask", {"question": "x" * 501})[0], 400)
        self.assertEqual(self.call("/api/ask", {"question": "water", "use_model": "yes"})[0], 400)

    def test_ask_returns_signed_links_that_open(self):
        code, r = self.ask("How do I kill Giardia in water?")
        self.assertEqual(code, 200)
        self.assertEqual(r["mode"], "model")
        urls = {s["kind"]: s["url"] for s in r["sources"]}
        self.assertIn("#page=2", urls["document"])
        code, headers, body = self.call(urls["document"].split("#")[0], token=False, headers={"Range": "bytes=0-9"})
        self.assertEqual((code, headers["Content-Range"], len(body)), (206, "bytes 0-9/2053", 10))
        self.assertEqual(headers["Content-Type"], "application/pdf")
        self.assertIn("inline", headers["Content-Disposition"])
        code, headers, body = self.call(urls["article"], token=False)
        self.assertEqual(code, 200)
        csp = headers["Content-Security-Policy"]
        self.assertTrue(csp.startswith("sandbox"))
        self.assertNotIn("allow-same-origin", csp)
        self.assertNotIn("allow-scripts", csp)
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")

    def test_vault_file_links(self):
        url = self.host.links.file_url("docs/generator.pdf", 2).split("#")[0]
        code, headers, body = self.call(url, token=False)
        self.assertEqual((code, body[:5]), (200, b"%PDF-"))
        code, headers, body = self.call(url, token=False, headers={"Range": "bytes=-5"})
        self.assertEqual((code, body), (206, (self.vault / "docs" / "generator.pdf").read_bytes()[-5:]))
        self.assertEqual(self.call(url, token=False, headers={"Range": "bytes=999999-"})[0], 416)
        for rel in ("docs/untracked.pdf", "vault.json", "knowledge/index/documents.sqlite3"):
            self.assertEqual(self.call(self.host.links.file_url(rel), token=False)[0], 404, rel)

    def test_forged_expired_and_traversal_links(self):
        good = self.host.links.book_url("survival_en_2026-01", "Water_purification")
        exp, mac = re.match(r"/library/c/(\d+)/([^/]+)/", good).groups()
        self.assertEqual(self.call(f"/library/c/{exp}/{'A' * 22}/survival_en_2026-01/Water_purification", token=False)[0], 403)
        self.assertEqual(self.call(f"/library/c/{exp}/{mac}/other_book/Water_purification", token=False)[0], 403)
        old = library.LinkSigner(self.host.links.key)
        with mock.patch("library.time.time", return_value=time.time() - 2 * library.LINK_TTL):
            stale = old.book_url("survival_en_2026-01", "Water_purification")
        self.assertEqual(self.call(stale, token=False)[0], 403)
        for bad in ("../../catalog/v2/entries", "%2e%2e/%2e%2e/search", "a/../../x"):
            self.assertEqual(self.call(f"/library/c/{exp}/{mac}/survival_en_2026-01/{bad}", token=False)[0], 404, bad)
        self.assertEqual(self.call("/library/x/1/2/3", token=False)[0], 404)
        other = app.Blackbox(str(self.tmp / "b.sqlite3"), token="another-token-that-is-long-enough-123")
        self.assertEqual(self.call(other.links.book_url("survival_en_2026-01", "Water_purification"), token=False)[0], 403)

    def test_redirects_stay_inside_the_signed_book(self):
        root = self.host.links.book_url("survival_en_2026-01", "")
        code, headers, _ = self.call(root, token=False, opener=NOREDIRECT)
        self.assertEqual(code, 302)
        self.assertRegex(headers["Location"], r"^/library/c/\d+/[^/]+/survival_en_2026-01/Water_purification$")
        code, _, _ = self.call(self.host.links.book_url("survival_en_2026-01", "outside"), token=False, opener=NOREDIRECT)
        self.assertEqual(code, 404)

    def test_unknown_types_download_instead_of_render(self):
        code, headers, _ = self.call(self.host.links.book_url("survival_en_2026-01", "weird.bin"), token=False)
        self.assertEqual((code, headers["Content-Type"]), (200, "application/octet-stream"))
        self.assertTrue(headers["Content-Disposition"].startswith("attachment"))

    def test_library_status_and_search_endpoints(self):
        code, _, body = self.call("/api/library/status")
        status = json.loads(body)
        self.assertEqual(code, 200)
        self.assertTrue(status["kiwix"]["books"][0]["url"].startswith("/library/c/"))
        self.assertEqual(self.call("/api/library/status", token=False)[0], 401)
        code, _, body = self.call("/api/library/search?q=" + urllib.parse.quote("boil water giardia"))
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(body)["results"])
        code, _, body = self.call("/api/status")
        self.assertEqual(json.loads(body)["library"]["chat_model"], "qwen3:4b")

    def test_degraded_app_never_500(self):
        host = app.Blackbox(str(self.tmp / "c.sqlite3"), vault=str(self.tmp / "none"), kiwix_url=dead_url(),
                            ollama_url=dead_url())
        srv = app.Server(("127.0.0.1", 0), host)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            base = f"http://127.0.0.1:{srv.server_address[1]}"
            for path, payload in (("/api/library/status", None), ("/api/ask", {"question": "water safety"}),
                                  ("/api/library/search?q=water", None), ("/api/status", None)):
                data = json.dumps(payload).encode() if payload else None
                req = urllib.request.Request(base + path, data=data, headers={"Content-Type": "application/json"})
                with OPENER.open(req, timeout=20) as r:
                    self.assertEqual(r.status, 200, path)
            code = None
            try:
                OPENER.open(base + host.links.book_url("survival_en_2026-01", "Water_purification"), timeout=5)
            except urllib.error.HTTPError as err:
                code = err.code
            self.assertEqual(code, 502)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_app_shell_csp_unchanged(self):
        code, headers, _ = self.call("/", token=False)
        self.assertEqual(headers["Content-Security-Policy"],
                         "default-src 'self'; img-src 'self' data: blob:; style-src 'self'; script-src 'self'; "
                         "base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


class ReviewFixTests(FakeServiceCase):
    """Regression tests for the independent S2 review (campaign/LOG.md 2026-11-25)."""

    def ask(self, reply, q="How do I kill Giardia in water?"):
        FakeOllama.reply = reply
        return self.lib().ask(q)

    def test_refusal_line_with_a_citation_is_never_evidence(self):
        r = self.ask("Boil water at a rolling boil for 1 minute to kill Giardia [1]. The library does not cover this. [2]")
        self.assertEqual(r["mode"], "model")
        self.assertTrue(r["fully_cited"])
        self.assertNotIn("does not cover", r["answer"])
        r = self.ask("The library does not cover this. [1]")
        self.assertEqual(r["mode"], "extractive")
        self.assertTrue(any("do not answer" in n for n in r["notes"]))

    def test_numbers_not_in_the_sources_are_never_shown(self):
        for reply in ("Add 20 drops of bleach per litre [2].",                              # cited, wrong number
                      "Boil water for 1 minute [1]. Then wait 45 minutes before drinking."):   # uncited number
            r = self.ask(reply)
            self.assertEqual(r["mode"], "extractive", reply)
            self.assertTrue(any("numbers that are not in its sources" in n for n in r["notes"]), r["notes"])

    def test_partly_cited_answers_are_withheld(self):
        # Every sentence must carry a citation the verifier accepts; otherwise the sources are quoted instead.
        r = self.ask("Boil water at a rolling boil for 1 minute to kill Giardia [1]. Keep the pot covered while it cools.")
        self.assertEqual(r["mode"], "extractive")
        self.assertIn("safety_warning", r)

    def test_mostly_uncited_and_empty_answers_fall_back_with_a_reason(self):
        r = self.ask("Boil the water [1]. Use a clean pot for this. Cover it while cooling. Store it in a cool place.")
        self.assertEqual(r["mode"], "extractive")
        self.assertTrue(any("most of its sentences" in n for n in r["notes"]), r["notes"])
        for reply in ("", "<think>hmm</think>"):
            r = self.ask(reply)
            self.assertEqual(r["mode"], "extractive")
            self.assertTrue(any("empty answer" in n for n in r["notes"]), r["notes"])

    def test_ambiguous_number_words_and_abbreviations(self):
        self.assertEqual(library.numbers("Once the water boils, one of the pots", source=False), set())
        self.assertEqual(library.numbers("Once the water boils", source=True), {"1"})
        self.assertEqual(len(library.split_sentences("Use a filter, e.g. A ceramic one works [1].")), 1)
        sentences, checks = library.check_answer("Once it boils, keep it boiling [1].", [library.Passage(
            "document", "Water", "M", "Bring water to a rolling boil and keep it boiling.", {"kind": "x"})])
        self.assertEqual(checks["unsupported_numbers"], 0)

    def test_rare_words_beyond_the_sixth_still_reach_kiwix(self):
        hits = self.lib().kiwix.search(library.content_words(
            "My 5 year old son has a high fever and a rash, could it be giardia from the creek?"), 10)
        self.assertEqual([h["path"] for h in hits], ["Water_purification"])

    def test_models_respect_the_memory_budget(self):
        lib = self.lib()
        models = [{"name": "qwen3:8b", "size": 5_200_000_000, "capabilities": ["completion"]},
                  {"name": "qwen3:1.7b", "size": 1_360_000_000, "capabilities": ["completion"]},
                  {"name": "llama3.1:70b", "size": 40_000_000_000, "capabilities": ["completion"]}]
        lib.model_budget = int(3.6e9)
        self.assertEqual(lib.pick_models(models)[0], "qwen3:1.7b")
        lib.model_budget = int(9e9)
        self.assertEqual(lib.pick_models(models)[0], "qwen3:8b")
        lib.model_budget = int(1e9)
        self.assertIsNone(lib.pick_models(models)[0])
        lib.preferred_model = "llama3.1:70b"
        self.assertEqual(lib.pick_models(models)[0], "llama3.1:70b")     # explicit choice is honoured

    def test_hostile_vault_json_and_index(self):
        (self.vault / "vault.json").write_text(json.dumps({"kind": "blackbox-vault", "items": {"x": ["junk"]}}))
        lib = self.lib()
        self.assertEqual(lib.files.load()[1], {})
        self.assertIsNone(lib.files.resolve("docs/generator.pdf", ("docs/",)))
        self.assertTrue(lib.status()["vault"]["present"])
        (self.vault / "vault.json").write_text(json.dumps({"kind": "blackbox-vault", "items": [1, 2]}))
        self.assertEqual(library.VaultFiles(self.vault).load()[1], {})
        db = sqlite3.connect(str(self.vault / library.DOC_INDEX_REL))
        db.execute("DROP TABLE docs")
        db.execute("CREATE VIEW docs AS WITH RECURSIVE r(id) AS (SELECT 1 UNION ALL SELECT id+1 FROM r) "
                   "SELECT id, '' AS source, '' AS path, '' AS title, '' AS author, 0 AS pages, 'ok' AS status FROM r")
        db.commit()
        db.close()
        started = time.monotonic()
        with self.assertRaises(library.ServiceError):
            library.DocIndex(self.vault / library.DOC_INDEX_REL).stats()
        self.assertLess(time.monotonic() - started, 5)
        self.assertFalse(lib.status(max_age=0)["documents"]["present"])

    def test_slow_index_queries_are_cut_off(self):
        db = sqlite3.connect(str(self.vault / library.DOC_INDEX_REL))
        db.executemany("INSERT INTO passages(text,title,doc_id,page) VALUES(?,?,1,1)",
                       [(f"giardia boiling water note {i} " * 5, "t") for i in range(3000)])
        db.commit()
        db.close()
        idx = library.DocIndex(self.vault / library.DOC_INDEX_REL)
        self.assertTrue(idx.search(["giardia"]))
        with mock.patch.object(library.DocIndex, "query_seconds", -1.0):
            with self.assertRaises(library.ServiceError):
                idx.search(["giardia"])


class ReviewProxyTests(AppLibraryTests):
    def test_unicode_file_names_and_range_errors(self):
        url = self.host.links.book_url("survival_en_2026-01", library.quote_entry("files/Инструкция по воде.pdf"))
        code, headers, body = self.call(url, token=False)
        self.assertEqual(code, 200)
        self.assertIn("filename*=UTF-8''%D0%98", headers["Content-Disposition"])
        code, headers, _ = self.call(self.host.links.book_url("survival_en_2026-01", "files/Manual%20(1).pdf"),
                                     token=False, headers={"Range": "bytes=999999-"})
        self.assertEqual((code, headers["Content-Range"]), (416, "bytes */2053"))

    def test_zim_scripts_are_served_as_text(self):
        code, headers, body = self.call(self.host.links.book_url("survival_en_2026-01", "app.js"), token=False)
        self.assertEqual((code, headers["Content-Type"]), (200, "text/plain; charset=utf-8"))
        self.assertIn("sandbox", headers["Content-Security-Policy"])

    def test_hostile_vault_never_drops_the_connection(self):
        (self.vault / "vault.json").write_text(json.dumps({"kind": "blackbox-vault", "items": {"x": "junk"}}))
        for path in ("/api/status", "/api/library/status"):
            code, _, body = self.call(path)
            self.assertEqual(code, 200, (path, body[:200]))


# --------------------------------------------------------------------------- real services (opt-in)

@unittest.skipUnless(os.environ.get("BLACKBOX_LIVE_VAULT"), "set BLACKBOX_LIVE_VAULT (+ kiwix-serve/Ollama running)")
class LiveLibraryTests(unittest.TestCase):
    """K1-K4 against a real Vault, a real kiwix-serve (BLACKBOX_KIWIX_URL) and a real Ollama (BLACKBOX_OLLAMA_URL)."""

    def lib(self):
        return library.Library(vault=os.environ["BLACKBOX_LIVE_VAULT"],
                               kiwix_url=os.environ.get("BLACKBOX_KIWIX_URL") or library.DEFAULT_KIWIX_URL,
                               ollama_url=os.environ.get("BLACKBOX_OLLAMA_URL") or library.DEFAULT_OLLAMA_URL,
                               model=os.environ.get("BLACKBOX_OLLAMA_MODEL", ""))

    def test_k1_status(self):
        s = self.lib().status()
        self.assertTrue(s["vault"]["present"] and s["kiwix"]["reachable"] and s["documents"]["present"])
        self.assertTrue(all(b["articles"] > 0 for b in s["kiwix"]["books"]))
        self.assertTrue(s["ollama"]["chat_model"])

    def test_k2_pdf_inside_zim(self):
        passages, _ = self.lib().retrieve("How do I kill Giardia in drinking water?")
        hit = next(p for p in passages if p.kind == "document" and "Giardia" in p.title)
        self.assertTrue(hit.page and hit.ref["path"].endswith(".pdf"))

    def test_k3_article(self):
        passages, _ = self.lib().retrieve("What are proteins made of?")
        self.assertTrue(any(p.kind == "article" and p.title == "Protein" for p in passages))

    def test_k4_model_answer_is_cited(self):
        r = self.lib().ask("How long should I boil water to make it safe?")
        refs = [x for s in r["sentences"] for x in s["refs"]]
        self.assertTrue(refs and all(1 <= x <= len(r["sources"]) for x in refs))
        if r["mode"] == "model":       # accepted: no wrong numbers, no refusal text, uncited lines marked
            self.assertEqual(r["checks"]["unsupported_numbers"], 0)
            self.assertNotIn(library.NOT_COVERED, r["answer"])
            self.assertTrue(all(s["refs"] or "uncited" in s["flags"] for s in r["sentences"]))
        else:                          # rejected answers must say why
            self.assertEqual(r["mode"], "extractive")
            self.assertTrue(r["notes"], r)


if __name__ == "__main__":
    unittest.main()
