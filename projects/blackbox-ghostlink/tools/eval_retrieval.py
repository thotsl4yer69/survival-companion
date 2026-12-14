"""Retrieval check against a real Vault and its running services.

Runs a fixed set of field questions through the same retrieval the Ask panel uses and prints, per question,
the passages that would be shown (score, kind, title, source, opening words), the sentences the quoted
answer would use, and where the time went (document index, kiwix search, article fetch, embeddings).

Read-only: it searches; it never writes to the Vault or to Ollama.

  python tools/eval_retrieval.py --vault E:\\Claude\\Blackbox\\VAULT                    # services on default ports
  python tools/eval_retrieval.py --vault VAULT --kiwix http://127.0.0.1:8790 --ollama http://127.0.0.1:11434
  python tools/eval_retrieval.py --vault VAULT --json out.json --question "How do I splint a broken arm?"
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if "--app" in sys.argv:                       # run a copy kept outside the checkout against that checkout
    ROOT = Path(sys.argv[sys.argv.index("--app") + 1]).resolve()
sys.path.insert(0, str(ROOT))
if "--override" in sys.argv:                  # try changed modules (e.g. library.py) without touching the checkout
    sys.path.insert(0, str(Path(sys.argv[sys.argv.index("--override") + 1]).resolve()))

import app  # noqa: E402
import library  # noqa: E402

QUESTIONS = [
    "How do I treat a deep cut that won't stop bleeding?",
    "How long should I boil water to make it safe to drink?",
    "How do I purify creek water without boiling it?",
    "What are the signs of hypothermia and how do I treat it?",
    "How do I treat a snake bite?",
    "How do I do CPR on an adult?",
    "How do I treat a burn?",
    "How do I start a fire with wet wood?",
    "Can I run a generator in the garage?",
    "What size battery do I need to run a fridge overnight?",
    "How do I tie a bowline knot?",
    "How do I store rice long term?",
    "How do I build an emergency toilet?",
    "How do I jump start a car?",
    "What are the signs of heat stroke?",
    "How do I find north without a compass?",
]


class Timer:
    def __init__(self):
        self.ms = {}

    def wrap(self, name, fn):
        def inner(*a, **kw):
            t = time.monotonic()
            try:
                return fn(*a, **kw)
            finally:
                self.ms[name] = self.ms.get(name, 0) + int((time.monotonic() - t) * 1000)
        return inner


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--vault", required=True)
    ap.add_argument("--kiwix", default="http://127.0.0.1:8790")
    ap.add_argument("--ollama", default="http://127.0.0.1:11434")
    ap.add_argument("--question", action="append", help="ask this instead of the built-in set (repeatable)")
    ap.add_argument("--json", help="also write the results here")
    ap.add_argument("-k", type=int, default=6)
    ap.add_argument("--app", help="BLACKBOX checkout to test (default: the one this file is in)")
    ap.add_argument("--override", help="folder whose modules shadow the checkout's (e.g. a changed library.py)")
    args = ap.parse_args()
    tmp = Path(tempfile.mkdtemp(prefix="bb-eval-"))
    host = app.Blackbox(str(tmp / "eval.sqlite3"), vault=args.vault, kiwix_url=args.kiwix, ollama_url=args.ollama)
    lib = host.library
    timer = Timer()
    lib.docs.search = timer.wrap("documents", lib.docs.search)
    lib.kiwix.search = timer.wrap("kiwix_search", lib.kiwix.search)
    lib._article_passages = timer.wrap("articles", lib._article_passages)
    lib.ollama.embed = timer.wrap("embed", lib.ollama.embed)
    report = []
    for q in args.question or QUESTIONS:
        timer.ms = {}
        started = time.monotonic()
        passages, diag = lib.retrieve(q, args.k)
        total = int((time.monotonic() - started) * 1000)
        quoted = library.extractive_answer(q, passages)
        print(f"\n=== {q}")
        print(f"    {total} ms  " + "  ".join(f"{k}={v}" for k, v in timer.ms.items()) +
              f"  | docs={diag['documents']} articles={diag['articles']} below_floor={diag.get('below_floor')}"
              f" embed={diag['embedding']} errors={diag['errors']}")
        for i, p in enumerate(passages, 1):
            print(f"  [{i}] {p.score:.3f} {p.kind:8} {p.title[:48]:48} | {p.source[:34]:34} | "
                  f"{' '.join(p.text.split())[:110]}")
        for s in quoted:
            print(f"   quote [{s['refs'][0]}] {s['text'][:160]}")
        report.append({"question": q, "ms": total, "timing": dict(timer.ms), "diag": diag,
                       "passages": [{"score": round(p.score, 4), "kind": p.kind, "title": p.title,
                                     "source": p.source, "text": p.text[:400]} for p in passages],
                       "quoted": [s["text"] for s in quoted]})
    if args.json:
        Path(args.json).write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
