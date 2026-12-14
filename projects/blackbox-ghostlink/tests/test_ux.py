"""v0.5.1 UX fixes: relevance floor, shared retrieval, model choice, streamed/cancellable answers, background
answer jobs, and building the ARMORY part library from the app.

Runs against the fake kiwix-serve and Ollama in test_library (no network, no GPU, no OpenSCAD needed).
"""
from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import app  # noqa: E402
import library  # noqa: E402
import test_library  # noqa: E402
from test_library import OPENER, FakeKiwix, FakeOllama, FakeServiceCase, dead_url, serve  # noqa: E402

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


SE_PAGE = """<html><head><title>How to stop bleeding? - Outdoors Stack Exchange</title></head><body>
<ol class="s-navigation"><li><a class="s-navigation--item">Questions</a></li></ol>
<header class="site-header"><a>The Great Outdoors</a></header>
<div id="question-header"><h1>How to stop bleeding?</h1></div>
<div class="grid"><span class="fc-light">Asked</span><time class="fromnow">Jan 24 '12 at 20:09</time></div>
<div class="votecell"><div class="js-voting-container"><div class="js-vote-count">52</div></div></div>
<div class="postcell"><div class="s-prose"><p>What should I do when a cut keeps bleeding on a hike?</p></div>
<div class="post-taglist"><a class="post-tag">first-aid</a></div>
<div class="post-signature"><div class="s-user-card"><a>Some User</a><li class="s-user-card--rep">1,639</li></div></div>
<div class="comments"><ul><li class="comment"><div class="comment-text"><span class="comment-copy">Duplicate of another question</span>
<a class="comment-user">Pat</a> <span class="comment-date">May 05 '24 at 06:19</span>
<div class="unclosed">and this div is never closed</li></ul></div></div>
<div class="answer"><div class="postcell"><div class="s-prose"><p>Apply firm direct pressure on the wound with a clean cloth.
Keep pressing for ten minutes without lifting to check.</p></div></div></div>
</body></html>"""

USWDS_PAGE = """<html><body><a class="usa-skipnav visually-hidden">Skip to main content</a>
<section class="usa-banner"><p>An official website of the United States government</p></section>
<div class="usa-language-container"><a class="language-link">Español</a></div>
<header class="usa-header"><nav class="usa-nav"><ul><li><a>Avalanche</a></li><li><a>Drought</a></li></ul></nav></header>
<main><h1>Preventing and Treating Burns</h1><p>Cool the burn with cool running water for twenty minutes.</p></main>
<footer class="usa-footer"><p>Ready.gov footer links</p></footer></body></html>"""


class TextQualityTests(unittest.TestCase):
    def test_forum_page_keeps_posts_and_drops_chrome_votes_users_comments(self):
        title, blocks = library.html_blocks(SE_PAGE.encode())
        text = " ".join(t for _, t in blocks)
        self.assertIn("Apply firm direct pressure", text, "an unclosed div in the comments must not hide the answer")
        self.assertIn("What should I do when a cut keeps bleeding", text)
        for junk in ("Questions", "The Great Outdoors", "52", "Some User", "1,639", "Duplicate of", "Pat", "first-aid"):
            self.assertNotIn(junk, text.replace("Outdoors Stack Exchange", ""), junk)

    def test_agency_page_drops_banner_language_menu_and_footer(self):
        _, blocks = library.html_blocks(USWDS_PAGE.encode())
        self.assertEqual(blocks, [("Preventing and Treating Burns",
                                   "Cool the burn with cool running water for twenty minutes.")])

    def test_hits_that_are_not_content_are_skipped(self):
        keep = ["www.ready.gov/burns", "questions/9/how-can-you-navigate", "A/Water", "Guide/Replace_Battery",
                "en/node/2", "Bleeding"]
        drop = ["www.ready.gov/ar/node/11910", "www.ready.gov/zh-hans/node/1", "www.ready.gov/ht/burns",
                "questions/tagged/navigation", "questions/tagged/first-aid_page%3D2"]
        for path in keep:
            self.assertTrue(library.useful_hit({"path": path, "title": "x"}), path)
        for path in drop:
            self.assertFalse(library.useful_hit({"path": path, "title": "x"}), path)
        self.assertFalse(library.useful_hit({"path": "q", "title": "Highest Voted 'knots' Questions"}))

    def test_topic_phrases(self):
        cases = {"What are the signs of heat stroke?": (["heat stroke"], ["stroke", "heat"]),
                 "How do I do CPR on an adult?": ([], ["cpr"]),
                 "How do I jump start a car?": (["jump start"], ["jump"]),
                 "How do I treat a deep cut that won't stop bleeding?": (["deep cut", "stop bleeding"],
                                                                         ["bleeding", "cut"])}
        for question, expected in cases.items():
            self.assertEqual(library.topic_phrases(question), expected, question)

    def test_sentences_are_not_split_at_page_references(self):
        self.assertEqual(library.split_sentences("Sew deep cuts (see Where There Is No Doctor, p. 86). Then rest."),
                         ["Sew deep cuts (see Where There Is No Doctor, p. 86).", "Then rest."])

    def test_quotes_skip_questions_chatter_and_repeats_and_prefer_instructions(self):
        def P(text, n):
            return library.Passage("article", f"T{n}", "Book", text, {"kind": "zim", "book": "b", "path": str(n)})
        passages = [
            P("How long should I boil creek water before drinking it on a long hike? Boil water at a rolling boil "
              "for one minute before drinking it. Most of the bacteria in creek water die well before boiling.", 1),
            P("Boil water at a rolling boil for one minute before drinking it. asked Jan 24 '12 at 20:09 by "
              "someone who boils creek water all the time on the trail.", 2),
            P("38 I'm from British Columbia where we always drink creek water after we boil it for a while. "
              "Filtered creek water should still be boiled before drinking when you can.", 3)]
        quotes = [q["text"] for q in library.extractive_answer("How long should I boil creek water?", passages)]
        self.assertEqual(quotes[0], "Boil water at a rolling boil for one minute before drinking it.")
        self.assertEqual(len(quotes), len(set(quotes)), "the same sentence quoted twice")
        for q in quotes:
            self.assertFalse(q.endswith("?"), q)
            self.assertNotIn("'12 at", q)
            self.assertFalse(q.startswith("38 "), q)

    def test_source_prior_prefers_instructions_over_stories_and_forum_threads(self):
        def P(text, book="manual", source="Manual"):
            return library.Passage("document", "t", source, text, {"kind": "zim", "book": book, "path": "p"})
        steps = P("Apply firm pressure to the wound. Raise the injured limb. Keep the person warm and lying down.")
        story = P('"My mother told him to go cut wood," she said. "He cut his heel string and we thought he would '
                  'bleed to death, but she could stop blood."')
        forum = P("Apply firm pressure to the wound. Raise the injured limb. Keep the person warm and lying down.",
                  "outdoors.stackexchange.com_en_all_2026-10", "The Great Outdoors Q&A")
        self.assertGreater(library.source_prior(steps), 1.1)
        self.assertLess(library.source_prior(story), 0.85)
        self.assertLess(library.source_prior(forum), library.source_prior(steps))

    def test_focus_keeps_the_answering_part_of_a_long_passage(self):
        filler = "This sentence is about something else entirely and goes on for a while. "
        text = filler * 12 + "Apply firm pressure to the wound to stop the bleeding. " + filler * 12
        out = library.focus(text, set(library.terms("stop bleeding wound")), 300)
        self.assertIn("Apply firm pressure to the wound", out)
        self.assertLessEqual(len(out), 310)
        self.assertTrue(out.startswith("… ") and out.endswith(" …"))
        self.assertEqual(library.focus("Short text.", set(), 300), "Short text.")


TITLE_ARTICLES = {
    "Hypothermia": "<html><head><title>Hypothermia</title></head><body><h1>Hypothermia</h1><p>Hypothermia is a body "
                   "temperature below 35 degrees. Signs include shivering and confusion. Treat by warming the person "
                   "gradually with dry clothing and blankets.</p></body></html>",
    "Deep_Cuts_(A_Perfect_Circle)": "<html><body><p>Deep Cuts is a compilation album.</p></body></html>",
}


class TitleKiwix(FakeKiwix):
    """A reference book big enough for title lookups, with a redirect entry like real ZIMs have."""

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        q = urllib.parse.parse_qs(url.query)
        if url.path == "/catalog/v2/entries":
            entry = ('<entry><id>urn:uuid:99999999-2222-3333-4444-555555555555</id><title>WikiMed</title>'
                     '<name>wikimed</name><language>eng</language><tags>_ftindex:yes</tags>'
                     '<articleCount>5000</articleCount><link type="text/html" href="/content/wikimed_2026" /></entry>')
            return self._send(200, '<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">' + entry + "</feed>",
                              "application/atom+xml")
        if url.path == "/suggest":
            term = q.get("term", [""])[0].lower()
            rows = []
            if term.startswith("hypo"):
                rows = [{"value": "Hypothermia", "label": "Hypothermia", "kind": "path", "path": "Hypo_redirect"},
                        {"value": "Hypothermia therapy", "kind": "path", "path": "Hypothermia_therapy"}]
            elif term.startswith("deep"):
                rows = [{"value": "Deep Cuts (A Perfect Circle)", "kind": "path", "path": "Deep_Cuts_(A_Perfect_Circle)"}]
            rows.append({"value": term, "label": f"containing '{term}'", "kind": "pattern"})
            return self._send(200, json.dumps(rows), "application/json")
        if url.path == "/search":
            return self._send(200, '<?xml version="1.0"?><rss version="2.0" xmlns:opensearch="http://a9.com/-/spec/'
                                   'opensearch/1.1/"><channel><opensearch:totalResults>0</opensearch:totalResults>'
                                   '</channel></rss>', "application/rss+xml")
        m = re.fullmatch(r"/content/wikimed_2026/(.*)", url.path)
        if m:
            entry = urllib.parse.unquote(m.group(1))
            if entry == "Hypo_redirect":
                return self._send(302, b"", headers={"Location": "Hypothermia"})
            if entry in TITLE_ARTICLES:
                return self._send(200, TITLE_ARTICLES[entry], "text/html")
        return self._send(404, "not found", "text/plain")


class TitleLookupTests(FakeServiceCase):
    def setUp(self):
        super().setUp()
        self.titles = serve(TitleKiwix)
        self.addCleanup(self.titles.shutdown)
        self.kiwix = library.KiwixClient(f"http://127.0.0.1:{self.titles.server_address[1]}")

    def test_exact_title_wins_and_redirects_are_followed(self):
        hits = self.kiwix.titles(library.topic_phrases("What are the signs of hypothermia and how do I treat it?"))
        self.assertEqual([h["title"] for h in hits], ["Hypothermia"])
        title, blocks = self.kiwix.article(hits[0]["book"], hits[0]["path"])
        self.assertEqual(title, "Hypothermia")
        self.assertIn("warming the person gradually", " ".join(t for _, t in blocks))

    def test_works_named_in_brackets_are_not_subjects(self):
        self.assertEqual(self.kiwix.titles((["deep cut"], [])), [])

    def test_title_article_is_retrieved_and_ranked(self):
        lib = self.lib(kiwix_url=self.kiwix.base)
        passages, diag = lib.retrieve("What are the signs of hypothermia and how do I treat it?")
        self.assertEqual(diag["title_hits"], ["Hypothermia"])
        self.assertEqual(passages[0].title, "Hypothermia")


class RetrievalDedupeTests(FakeServiceCase):
    def test_the_same_text_from_two_collections_is_shown_once(self):
        body = "Boil water at a rolling boil for one minute to kill Giardia before drinking it from a creek."
        lib = self.lib(local_search=lambda words, n: [{"slug": "a", "title": "Copy A", "body": body},
                                                      {"slug": "b", "title": "Copy B", "body": " " + body.upper()}])
        passages, diag = lib.retrieve("How long do I boil creek water to kill Giardia?")
        local = [p for p in passages if p.kind == "local"]
        self.assertEqual(len(local), 1)
        self.assertGreaterEqual(diag["duplicates"], 1)

    def test_model_reads_focused_passages(self):
        long_note = ("Unrelated preamble about storage sheds and paint. " * 40 +
                     "Boil water at a rolling boil for one minute to kill Giardia. " +
                     "Unrelated closing words about garden tools and fences. " * 40)
        lib = self.lib(local_search=lambda words, n: [{"slug": "n", "title": "Long note", "body": long_note}])
        lib.ask("How long do I boil water to kill Giardia?")
        prompt = FakeOllama.chats[-1]["messages"][-1]["content"]
        self.assertIn("rolling boil for one minute", prompt)
        self.assertLess(prompt.count("Unrelated preamble"), 12)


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
        self.assertEqual(order, ["searching", "loading", "thinking", "writing", "verifying"])
        self.assertGreater([u for u in phases if u["phase"] == "writing"][-1]["tokens"], 3)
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


class GuidesTests(AppCase):
    def test_topics_count_documents_from_the_index(self):
        code, r = self.call("/api/guides")
        self.assertEqual(code, 200)
        self.assertTrue(r["index"])
        topics = {t["id"]: t for t in r["topics"]}
        self.assertGreaterEqual(len(topics), 12)
        self.assertEqual(topics["water"]["documents"], 1)        # the Giardia manual mentions boiling water
        self.assertEqual(topics["power"]["documents"], 1)        # the generator manual
        self.assertEqual(topics["knots"]["documents"], 0)

    def test_topic_lists_documents_with_working_links_and_starter_questions(self):
        code, g = self.call("/api/guides/water")
        self.assertEqual(code, 200, g)
        self.assertEqual([d["title"] for d in g["documents"]], ["Giardia field manual"])
        self.assertTrue(g["documents"][0]["url"].startswith("/library/"))
        self.assertGreaterEqual(len(g["questions"]), 2)
        self.assertEqual(g["notes"], [])
        import urllib.request
        with OPENER.open(urllib.request.Request(self.base + g["documents"][0]["url"]), timeout=10) as resp:
            self.assertEqual(resp.status, 200)                    # the signed link opens the PDF in the ZIM
        self.assertEqual(self.call("/api/guides/nope")[0], 404)
        self.assertEqual(self.call("/api/guides/water", token=False)[0], 401)

    def test_every_document_a_to_z_with_filters(self):
        code, r = self.call("/api/documents")
        self.assertEqual((code, r["total"]), (200, 2))
        self.assertEqual([d["title"] for d in r["items"]], ["Generator manual", "Giardia field manual"])
        self.assertEqual({s["title"] for s in r["sources"]}, {"Survival Wiki", "Vault documents"})
        self.assertEqual(self.call("/api/documents?q=giardia")[1]["total"], 1)
        self.assertEqual(self.call("/api/documents?q=EPA")[1]["total"], 1)          # author matches too
        self.assertEqual(self.call("/api/documents?q=100%25_x")[1]["total"], 0)      # LIKE wildcards are literal
        self.assertEqual(self.call("/api/documents?source=docs/generator.pdf")[1]["total"], 1)
        self.assertEqual(self.call("/api/documents?offset=1")[1]["items"][0]["title"], "Giardia field manual")
        self.assertEqual(self.call("/api/documents?offset=x")[0], 400)

    def test_without_a_vault(self):
        self.host.library.vault = None
        self.host.library.docs = library.DocIndex(None)
        self.assertFalse(self.call("/api/guides")[1]["index"])
        self.assertEqual(self.call("/api/documents")[1], {"total": 0, "items": [], "sources": [], "index": False})
        g = self.call("/api/guides/first-aid")[1]
        self.assertEqual(g["documents"], [])
        self.assertTrue(any("not built" in n for n in g["notes"]))


class GuideHelpersTests(unittest.TestCase):
    def test_titles_read_as_titles(self):
        import guides
        self.assertEqual(guides.nice_title("the-ten-bushcraft-books"), "The ten bushcraft books")
        self.assertEqual(guides.nice_title("Acrobat Distiller, Job 24", "cd3wd/solar/PV_battery_charging.pdf"),
                         "PV battery charging")
        self.assertEqual(guides.nice_title("Where there is no Doctor", "x.pdf"), "Where there is no Doctor")
        self.assertEqual(guides.nice_title("", ""), "Untitled")

    def test_same_document_in_two_collections_is_listed_once(self):
        import guides
        docs = [{"title": "Handbook of Knots and Splices", "pages": 152, "source": "A Library of Knots"},
                {"title": "Handbook of Knots Splices", "pages": 152, "source": "Post Disaster Resource Library"},
                {"title": "Handbook of Knots and Splices", "pages": 80, "source": "Other"}]
        out = guides.dedupe(docs)
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0]["also_in"], ["Post Disaster Resource Library"])

    def test_listable(self):
        import guides
        self.assertTrue(guides.listable({"title": "Survival Water Purification"}))
        self.assertFalse(guides.listable({"title": "G39FAE"}))
        self.assertFalse(guides.listable({"title": "PREPÁRESE PARA UN TORNADO"}))

    def test_topic_queries_are_valid_fts5(self):
        import guides
        import sqlite3
        con = sqlite3.connect(":memory:")
        con.execute("CREATE VIRTUAL TABLE passages USING fts5(text, title, doc_id UNINDEXED, page UNINDEXED, "
                    "tokenize='porter unicode61 remove_diacritics 2')")
        for t in guides.TOPICS:
            for q in (t["query"], "title : (" + t["query"] + ")"):
                con.execute("SELECT COUNT(*) FROM passages WHERE passages MATCH ?", (q,)).fetchone()
        con.close()
