"""v0.5.1 UX fixes: relevance floor, shared retrieval, model choice, streamed/cancellable answers, background
answer jobs, and building the ARMORY part library from the app.

Runs against the fake kiwix-serve and Ollama in test_library (no network, no GPU, no OpenSCAD needed).
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import app  # noqa: E402
import library  # noqa: E402
from test_library import OPENER, FakeOllama, FakeServiceCase, dead_url  # noqa: E402

GIARDIA = "How do I kill Giardia in water?"


def wait_for(check, timeout=10.0, step=0.05):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        value = check()
        if value:
            return value
        time.sleep(step)
    return check()


class RetrievalTests(FakeServiceCase):
    def test_relevance_floor_drops_the_long_tail(self):
        notes = lambda words, n: [{"slug": "water", "title": "Water notes",
                                   "body": "My own note: boil water from the creek for one minute before drinking."}]
        lib = self.lib(local_search=notes)
        kept, diag = lib.retrieve("How long do I boil water to kill Giardia?")
        top = kept[0].score
        self.assertTrue(all(p.score >= top * library.RELEVANCE_FLOOR for p in kept))
        self.assertGreaterEqual(diag["below_floor"], 1)
        with mock.patch.object(library, "RELEVANCE_FLOOR", 0.0):
            everything, _ = lib.retrieve("How long do I boil water to kill Giardia?")
        self.assertLess(len(kept), len(everything))
        self.assertIn("local", {p.kind for p in kept}, "the operator's own relevant note must survive the floor")

    def test_keyword_only_floor_applies_without_an_embedding_model(self):
        lib = self.lib()
        with mock.patch.object(library.Library, "pick_models", lambda self, models: ("qwen3:4b", None)):
            kept, diag = lib.retrieve(GIARDIA)
        self.assertIsNone(diag["embedding"])
        self.assertTrue(kept)
        self.assertTrue(all(p.score >= kept[0].score * library.RELEVANCE_FLOOR_KEYWORDS for p in kept))

    def test_retrieval_is_shared_between_the_quoted_and_the_model_answer(self):
        lib = self.lib()
        quick = lib.ask(GIARDIA, use_model=False)
        self.assertFalse(quick["retrieval"].get("cached"))
        full = lib.ask("  how do I kill giardia   in WATER? ", use_model=True)
        self.assertTrue(full["retrieval"].get("cached"))
        self.assertEqual([(s["n"], s["title"], s["text"]) for s in quick["sources"]],
                         [(s["n"], s["title"], s["text"]) for s in full["sources"]])

    def test_failed_retrieval_is_not_remembered(self):
        lib = self.lib(kiwix_url=dead_url())
        _, first = lib.retrieve_cached(GIARDIA)
        self.assertTrue(first["errors"])
        _, second = lib.retrieve_cached(GIARDIA)
        self.assertFalse(second.get("cached"))

    def test_cache_expires_and_is_bounded(self):
        lib = self.lib()
        with mock.patch.object(library, "RETRIEVAL_CACHE_SIZE", 2):
            for q in ("water", "boil water", "giardia water"):
                lib.retrieve_cached(q)
            self.assertEqual(len(lib._retrievals), 2)
        lib.retrieve_cached("bleach")
        with mock.patch.object(library, "RETRIEVAL_TTL", 0.0):
            _, diag = lib.retrieve_cached("bleach")
        self.assertFalse(diag.get("cached"))


class ModelChoiceTests(FakeServiceCase):
    def setUp(self):
        super().setUp()
        self.saved = list(FakeOllama.models)
        FakeOllama.models = self.saved + [{"name": "gemma3:1b", "size": 800000000, "details": {"family": "gemma3"}}]

    def tearDown(self):
        FakeOllama.models = self.saved
        super().tearDown()

    def test_chosen_model_answers(self):
        r = self.lib().ask(GIARDIA, model="gemma3:1b")
        self.assertEqual((r["mode"], r["model"]), ("model", "gemma3:1b"))
        self.assertEqual(FakeOllama.chats[-1]["model"], "gemma3:1b")

    def test_default_model_when_none_chosen(self):
        self.assertEqual(self.lib().ask(GIARDIA)["model"], "qwen3:4b")

    def test_rejects_models_that_are_not_installed_answer_models(self):
        lib = self.lib()
        for bad in ("llama9:70b", "all-minilm:22m"):
            with self.assertRaises(ValueError, msg=bad):
                lib.ask(GIARDIA, model=bad)
        with self.assertRaises(ValueError):
            lib.ask(GIARDIA, model="x" * 121)

    def test_cloud_models_are_never_offered(self):
        FakeOllama.models = FakeOllama.models + [
            {"name": "kimi-k2.5:cloud", "size": 340, "remote_host": "https://ollama.com:443",
             "remote_model": "kimi-k2.5", "details": {"family": "kimi"}},
            {"name": "gpt-oss:120b-cloud", "size": 384, "details": {"family": "gptoss"}},
            {"name": "deepseek-v3.1:671b-cloud", "size": 9e11, "details": {"family": "deepseek2"}}]
        lib = self.lib()
        names = [m["name"] for m in lib.ollama.models()]
        self.assertEqual(sorted(names), ["all-minilm:22m", "gemma3:1b", "qwen3:4b"])
        self.assertNotIn("cloud", json.dumps(lib.status()["ollama"]))
        with self.assertRaises(ValueError):
            lib.ask(GIARDIA, model="kimi-k2.5:cloud")
        with mock.patch.object(library, "CHAT_PREFERENCE", ("deepseek-v3.1:671b-cloud",)):
            self.assertEqual(self.lib(model="kimi-k2.5:cloud").pick_models(lib.ollama.models())[0], "qwen3:4b")

    def test_chat_models_lists_answer_models_largest_first(self):
        lib = self.lib()
        self.assertEqual(lib.chat_models(lib.ollama.models()), ["qwen3:4b", "gemma3:1b"])


class StreamingTests(FakeServiceCase):
    def test_progress_phases_and_same_answer_as_unstreamed(self):
        FakeOllama.thinking = "The sources say boil one minute."
        phases = []
        streamed = self.lib().ask(GIARDIA, progress=lambda u: phases.append(dict(u)))
        self.assertTrue(FakeOllama.chats[-1]["stream"])
        plain = self.lib().ask(GIARDIA)
        self.assertFalse(FakeOllama.chats[-1]["stream"])
        self.assertEqual(streamed["answer"], plain["answer"])
        self.assertEqual(streamed["mode"], "model")
        order = []
        for u in phases:
            if not order or order[-1] != u["phase"]:
                order.append(u["phase"])
        self.assertEqual(order, ["searching", "loading", "thinking", "writing"])
        self.assertGreater(phases[-1]["tokens"], 3)
        self.assertGreater(streamed["generation"]["thinking_chars"], 10)

    def test_chunked_stream_like_the_real_ollama(self):
        FakeOllama.chunked = True
        FakeOllama.thinking = "Boil it."
        phases = []
        r = self.lib().ask(GIARDIA, progress=lambda u: phases.append(u["phase"]))
        self.assertEqual(r["mode"], "model")
        self.assertEqual(r["answer"], self.lib().ask(GIARDIA)["answer"])
        self.assertIn("thinking", phases)
        self.assertIn("writing", phases)

    def test_streamed_request_retries_without_think_when_refused(self):
        FakeOllama.reject_think = True
        with mock.patch.dict(os.environ, {"BLACKBOX_OLLAMA_THINK": "true"}):
            r = self.lib().ask(GIARDIA, progress=lambda u: None)
        self.assertEqual(r["mode"], "model")
        self.assertNotIn("think", FakeOllama.chats[-1])
        self.assertTrue(FakeOllama.chats[-1]["stream"])

    def test_cancel_while_the_model_loads_stops_at_once_and_hangs_up_on_ollama(self):
        FakeOllama.load_delay = 1.5
        token = library.CancelToken()
        outcome = {}

        def run():
            try:
                outcome["result"] = self.lib().ask(GIARDIA, cancel=token)
            except library.Cancelled:
                outcome["cancelled"] = time.monotonic()

        worker = threading.Thread(target=run)
        worker.start()
        wait_for(lambda: FakeOllama.chats, 5)
        time.sleep(0.2)
        asked = time.monotonic()
        token.cancel()
        worker.join(5)
        self.assertIn("cancelled", outcome)
        self.assertLess(outcome["cancelled"] - asked, 0.5, "cancel must not wait for the model")
        self.assertTrue(wait_for(lambda: FakeOllama.aborted, 6), "the model connection was not closed")

    def test_cancel_before_start(self):
        token = library.CancelToken()
        token.cancel()
        with self.assertRaises(library.Cancelled):
            self.lib().ask(GIARDIA, cancel=token)
        self.assertEqual(FakeOllama.chats, [])

    def test_streamed_answer_honours_the_timeout(self):
        FakeOllama.load_delay = 3.0
        lib = self.lib()
        lib.answer_timeout = 1
        started = time.monotonic()
        r = lib.ask(GIARDIA, progress=lambda u: None)
        self.assertLess(time.monotonic() - started, 2.5)
        self.assertEqual(r["mode"], "extractive")
        self.assertTrue(any("longer than 1 s" in n for n in r["notes"]), r["notes"])

    def test_cancel_token_hooks(self):
        token, calls = library.CancelToken(), []
        remove = token.hook(lambda: calls.append("a"))
        token.hook(lambda: calls.append("b"))
        remove()
        token.cancel()
        token.hook(lambda: calls.append("late"))     # already cancelled: runs at once
        self.assertEqual(calls, ["b", "late"])
        self.assertTrue(token.cancelled)


class AppCase(FakeServiceCase):
    TOKEN = "ux-test-token-0123456789-abcdefghij"

    def setUp(self):
        super().setUp()
        self.host = app.Blackbox(str(self.tmp / "app.sqlite3"), token=self.TOKEN, vault=str(self.vault),
                                 kiwix_url=self.kiwix_url, ollama_url=self.ollama_url)
        self.srv = app.Server(("127.0.0.1", 0), self.host)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def tearDown(self):
        for job in list(self.host.answers._jobs):
            self.host.answers.cancel(job)
        self.srv.shutdown()
        self.srv.server_close()
        super().tearDown()

    def call(self, path, payload=None, method=None, token=True):
        import urllib.error
        import urllib.request
        hdr = {"Authorization": "Bearer " + self.TOKEN} if token else {}
        data = json.dumps(payload).encode() if payload is not None else None
        if data is not None:
            hdr["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base + path, data=data, headers=hdr, method=method)
        try:
            with OPENER.open(req, timeout=20) as r:
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read() or b"{}")

    def poll(self, path, until, timeout=10):
        return wait_for(lambda: (lambda r: r if until(r) else None)(self.call(path)[1]), timeout)


class AnswerJobApiTests(AppCase):
    def test_quoted_answer_then_model_answer_with_the_same_sources(self):
        code, quick = self.call("/api/ask", {"question": GIARDIA, "use_model": False})
        self.assertEqual((code, quick["mode"]), (200, "extractive"))
        code, job = self.call("/api/ask/jobs", {"question": GIARDIA, "model": "qwen3:4b"})
        self.assertEqual(code, 202)
        self.assertIn(job["state"], ("queued", "running", "done"))
        done = self.poll(f"/api/ask/jobs/{job['id']}", lambda r: r["state"] not in ("queued", "running"))
        self.assertEqual(done["state"], "done", done)
        self.assertEqual(done["result"]["mode"], "model")
        self.assertEqual(done["model"], "qwen3:4b")
        self.assertGreater(done["tokens"], 0)
        self.assertEqual([s["text"] for s in quick["sources"]], [s["text"] for s in done["result"]["sources"]])
        self.assertTrue(done["result"]["retrieval"].get("cached"))

    def test_progress_is_visible_while_writing_and_cancel_stops_it(self):
        FakeOllama.stream_delay = 0.4
        _, job = self.call("/api/ask/jobs", {"question": GIARDIA})
        writing = self.poll(f"/api/ask/jobs/{job['id']}", lambda r: r["phase"] == "writing", 10)
        self.assertTrue(writing and writing["tokens"] >= 1 and writing["elapsed_s"] > 0, writing)
        code, view = self.call(f"/api/ask/jobs/{job['id']}", method="DELETE")
        self.assertEqual((code, view["state"]), (200, "cancelled"))
        self.assertIsNone(view["result"])
        self.assertEqual(self.call(f"/api/ask/jobs/{job['id']}")[1]["state"], "cancelled")
        self.assertTrue(wait_for(lambda: FakeOllama.aborted, 5))

    def test_two_answers_at_most(self):
        FakeOllama.load_delay = 5.0
        ids = [self.call("/api/ask/jobs", {"question": GIARDIA})[1]["id"] for _ in range(2)]
        code, err = self.call("/api/ask/jobs", {"question": GIARDIA})
        self.assertEqual(code, 503)
        self.assertIn("two answers", err["error"])
        for i in ids:
            self.assertEqual(self.call(f"/api/ask/jobs/{i}", method="DELETE")[0], 200)
        self.assertEqual(self.call("/api/ask/jobs", {"question": GIARDIA})[0], 202)

    def test_validation_and_auth(self):
        self.assertEqual(self.call("/api/ask/jobs", {"question": GIARDIA}, token=False)[0], 401)
        self.assertEqual(self.call("/api/ask/jobs", {"question": ""})[0], 400)
        self.assertEqual(self.call("/api/ask/jobs", {"question": GIARDIA, "model": 5})[0], 400)
        self.assertEqual(self.call("/api/ask/jobs/AAAAAAAAAAAA")[0], 404)
        self.assertEqual(self.call("/api/ask/jobs/AAAAAAAAAAAA", method="DELETE")[0], 404)
        self.assertEqual(self.call("/api/ask/jobs/AAAAAAAAAAAA", token=False)[0], 401)
        self.assertEqual(self.call("/api/ask", {"question": GIARDIA, "model": "nope:1b"})[0], 400)
        _, job = self.call("/api/ask/jobs", {"question": GIARDIA, "model": "nope:1b"})
        failed = self.poll(f"/api/ask/jobs/{job['id']}", lambda r: r["state"] != "running" and r["state"] != "queued")
        self.assertEqual(failed["state"], "error")
        self.assertIn("not an installed answer model", failed["error"])

    def test_legacy_assistant_refuses_a_cloud_model(self):
        self.host.model = "kimi-k2.5:cloud"
        code, err = self.call("/api/assistant", {"question": "water", "use_model": True})
        self.assertEqual(code, 400)
        self.assertIn("cloud", err["error"])

    def test_sync_ask_accepts_a_model(self):
        code, r = self.call("/api/ask", {"question": GIARDIA, "model": "qwen3:4b"})
        self.assertEqual((code, r["model"]), (200, "qwen3:4b"))


class ArmoryBuildApiTests(AppCase):
    def test_reports_why_it_cannot_build(self):
        with mock.patch.object(app.armory, "find_openscad", return_value=None):
            _, cat = self.call("/api/armory")
            self.assertIn("OpenSCAD is not installed", cat["build_blocker"])
            code, err = self.call("/api/armory/build", {})
            self.assertEqual(code, 503)
            self.assertIn("OpenSCAD", err["error"])
        with mock.patch.object(app.armory, "find_openscad", return_value="/usr/bin/openscad"), \
                mock.patch.object(app.os, "access", return_value=False):
            _, cat = self.call("/api/armory")
            self.assertIn("read-only", cat["build_blocker"])
            self.assertEqual(self.call("/api/armory/build", {})[0], 409)
        self.host.library.vault = None
        with mock.patch.object(app.armory, "find_openscad", return_value="/usr/bin/openscad"):
            self.assertIn("No Vault", self.call("/api/armory")[1]["build_blocker"])

    def test_builds_in_the_background_with_progress(self):
        release = threading.Event()

        def fake_publish(vault, *, slice_parts, log, progress):
            self.assertEqual(Path(vault), self.host.library.vault)
            total = len(app.armory.load_parts())
            progress({"done": 0, "total": total, "part": "first", "title": "First part", "slicing": False})
            log("  first: 100 triangles")
            release.wait(5)
            progress({"done": total, "total": total, "part": "", "title": "", "slicing": False})
            return 0

        with mock.patch.object(app.armory, "find_openscad", return_value="/usr/bin/openscad"), \
                mock.patch.object(app.armory, "publish", side_effect=fake_publish):
            self.assertIsNone(self.call("/api/armory")[1]["build_blocker"])
            code, state = self.call("/api/armory/build", {})
            self.assertEqual((code, state["state"]), (202, "running"))
            running = self.poll("/api/armory/build", lambda r: r.get("title") == "First part")
            self.assertEqual(running["log"], ["  first: 100 triangles"])
            self.assertEqual(self.call("/api/armory/build", {})[0], 409)       # one build at a time
            release.set()
            done = self.poll("/api/armory/build", lambda r: r["state"] != "running")
        self.assertEqual(done["state"], "done", done)
        self.assertEqual(done["done"], done["total"])
        self.assertGreater(done["total"], 0)
        self.assertGreaterEqual(done["elapsed_s"], 0)

    def test_forge_busy_and_failures_are_explained(self):
        class LockedError(Exception):
            pass

        for exc, words in ((LockedError("locked"), "Forge is updating"),
                           (app.armory.ArmoryError("openscad crashed on part x"), "openscad crashed"),
                           (RuntimeError("disk full"), "Build failed: disk full")):
            with mock.patch.object(app.armory, "find_openscad", return_value="/usr/bin/openscad"), \
                    mock.patch.object(app.armory, "publish", side_effect=exc):
                self.assertEqual(self.call("/api/armory/build", {})[0], 202)
                done = self.poll("/api/armory/build", lambda r: r["state"] != "running")
            self.assertEqual(done["state"], "error")
            self.assertIn(words, done["error"])


if __name__ == "__main__":
    unittest.main()
