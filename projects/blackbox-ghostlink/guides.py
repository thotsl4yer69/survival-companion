"""Guides: the offline library by topic, and a list of every document in it.

Search answers a question; Guides is for looking around. Each topic lists the reference articles named for it
(found by exact title in the Vault's encyclopedias and agency guides, so only what the Vault really has) and
the documents (PDF manuals and books inside the ZIMs, or Vault files) that deal with it most, from the
document index `forge index` builds. Nothing here is written by BLACKBOX: every entry opens the source itself.

Results are computed on first use and kept until the document index or the kiwix library changes.
"""
from __future__ import annotations

import math
import re
import sqlite3
import threading
import time
import urllib.parse
from typing import Callable, Dict, List, Optional

import library

# Each topic: what it covers, an FTS5 query over the document index, the article titles to look for (only
# those the Vault has are shown), and questions to start from. Queries use the index's porter stemmer.
TOPICS: List[dict] = [
    {"id": "water", "title": "Water", "blurb": "Finding, treating and storing drinking water.",
     "query": '(water AND (purify OR purification OR potable OR disinfect OR disinfection OR chlorine OR '
              'contaminated OR filter OR rainwater)) OR "drinking water" OR "boiling water" OR "water treatment"',
     "collections": ["zimgit-water", "outdoors.stackexchange"],
     "articles": ["Water purification", "Portable water purification", "Boiling", "Water chlorination",
                  "Solar water disinfection", "Rainwater harvesting", "Water", "Water storage"],
     "questions": ["How long should I boil water to make it safe?", "How do I purify water with bleach?",
                   "How much water should I store per person?"]},
    {"id": "first-aid", "title": "First aid", "blurb": "Bleeding, burns, breaks, CPR, shock and bites.",
     "query": 'bleeding OR wound OR fracture OR burn OR cpr OR "first aid" OR splint OR bandage OR shock OR '
              'snakebite OR choking',
     "collections": ["wikipedia_en_medicine", "mdwiki", "zimgit-medicine"],
     "exclude": r"financial|EFFAK",
     "articles": ["First aid", "Bleeding", "Cardiopulmonary resuscitation", "Burn", "Bone fracture",
                  "Shock (circulatory)", "Snakebite", "Choking", "Splint", "Tourniquet"],
     "questions": ["How do I stop heavy bleeding?", "How do I do CPR on an adult?", "How do I treat a burn?"]},
    {"id": "health", "title": "Health and medicine", "blurb": "Illness, infection, medicines and caring for "
                                                             "someone without a doctor.",
     "query": 'medicine OR fever OR infection OR antibiotic OR diarrhoea OR diarrhea OR dehydration OR '
              'pregnancy OR childbirth OR dose OR medication',
     "collections": ["wikipedia_en_medicine", "mdwiki", "zimgit-medicine"],
     "articles": ["Oral rehydration therapy", "Dehydration", "Diarrhea", "Fever", "Infection", "Hypothermia",
                  "Heat stroke", "Childbirth"],
     "questions": ["How do I make oral rehydration solution?", "What are the signs of dehydration?",
                   "How do I treat a fever without a doctor?"]},
    {"id": "fire", "title": "Fire and warmth", "blurb": "Lighting and keeping a fire, staying warm.",
     "query": 'fire AND (tinder OR kindling OR firewood OR lighting OR ignite OR matches OR ferro OR spark OR '
              'campfire)',
     "collections": ["outdoors.stackexchange"],
     "articles": ["Fire making", "Campfire", "Tinder", "Firewood", "Ferrocerium", "Fire drill (tool)",
                  "Hypothermia"],
     "questions": ["How do I start a fire with wet wood?", "What makes good tinder?",
                   "How do I keep warm overnight without a fire?"]},
    {"id": "shelter", "title": "Shelter", "blurb": "Emergency shelter, insulation and sleeping warm.",
     "query": 'shelter OR tent OR tarp OR insulation OR "sleeping bag" OR "lean-to" OR bivouac',
     "collections": ["outdoors.stackexchange"],
     "articles": ["Emergency shelter", "Survival shelter", "Tarp tent", "Lean-to", "Bivouac shelter",
                  "Sleeping bag", "Space blanket"],
     "questions": ["How do I build a shelter from a tarp?", "How do I insulate a shelter from the ground?"]},
    {"id": "food", "title": "Food", "blurb": "Storing, preserving and cooking food without power.",
     "query": 'food AND (storage OR store OR preserve OR preservation OR canning OR drying OR smoking OR '
              'salting OR grain OR ration)',
     "collections": ["zimgit-food-preparation", "cd3wd"],
     "articles": ["Food preservation", "Food storage", "Canning", "Food drying", "Smoking (cooking)",
                  "Pickling", "Root cellar"],
     "questions": ["How do I store rice long term?", "How do I dry meat safely?",
                   "How long does canned food last?"]},
    {"id": "power", "title": "Power", "blurb": "Generators, batteries, solar and power outages.",
     "query": 'generator OR "solar panel" OR "solar power" OR battery OR batteries OR inverter OR "power outage" '
              'OR electricity',
     "collections": ["appropedia", "ifixit"],
     "articles": ["Power outage", "Power Outages", "Electric generator", "Engine-generator", "Solar panel",
                  "Deep-cycle battery", "Power inverter", "Carbon monoxide poisoning"],
     "questions": ["Can I run a generator in the garage?", "What size battery do I need to run a fridge?",
                   "How do I size a solar panel to charge a battery?"]},
    {"id": "radio", "title": "Radio and comms", "blurb": "Two-way radio, antennas and staying in touch.",
     "query": 'radio OR antenna OR transceiver OR repeater OR morse OR "amateur radio" OR "two-way"',
     "collections": ["ham.stackexchange"],
     "articles": ["Amateur radio", "Amateur radio emergency communications", "Citizens band radio",
                  "UHF CB", "Antenna (radio)", "Morse code", "Repeater", "Meshtastic"],
     "questions": ["What is a good emergency radio frequency plan?", "How do I make a simple dipole antenna?"]},
    {"id": "navigation", "title": "Navigation", "blurb": "Maps, compass and finding your way without a phone.",
     "query": 'compass OR navigation OR orienteering OR azimuth OR "map reading" OR "true north"',
     "collections": ["outdoors.stackexchange"],
     "articles": ["Navigation", "Orienteering", "Compass", "Map", "Topographic map", "Celestial navigation",
                  "Dead reckoning"],
     "questions": ["How do I find north without a compass?", "How do I take a bearing with a compass?"]},
    {"id": "vehicles", "title": "Vehicles and repair", "blurb": "Keeping a car, engine or small machine running.",
     "query": 'engine OR vehicle OR tyre OR tire OR brake OR alternator OR carburettor OR carburetor OR '
              '"spark plug"',
     "collections": ["mechanics.stackexchange", "ifixit"],
     "articles": ["Jump start (vehicle)", "Automotive battery", "Flat tire", "Small engine", "Spark plug",
                  "Alternator (automotive)"],
     "questions": ["How do I jump start a car?", "How do I change a tyre?", "Why won't a small engine start?"]},
    {"id": "sanitation", "title": "Sanitation and hygiene", "blurb": "Toilets, waste and keeping clean when the "
                                                                    "water or sewer is out.",
     "query": 'latrine OR toilet OR sanitation OR hygiene OR handwashing OR sewage OR excreta OR "waste disposal"',
     "collections": ["wikipedia_en_medicine", "appropedia"],
     "articles": ["Emergency sanitation", "Pit latrine", "Hand washing", "Composting toilet", "Bucket toilet",
                  "Waste management"],
     "questions": ["How do I build an emergency toilet?", "How do I keep clean without running water?"]},
    {"id": "knots", "title": "Knots and rope", "blurb": "The knots worth knowing and what each is for.",
     "query": 'knot OR knots OR hitch OR bowline OR lashing OR splice OR rope',
     "collections": ["zimgit-knots"],
     "articles": ["Bowline", "Clove hitch", "Reef knot", "Taut-line hitch", "Sheet bend", "Trucker's hitch",
                  "Figure-eight loop", "Prusik"],
     "questions": ["How do I tie a bowline knot?", "Which knot holds a tarp line tight?"]},
    {"id": "disasters", "title": "Disasters and plans", "blurb": "Bushfire, flood, storm and heat: prepare, "
                                                                "act, recover.",
     "query": 'evacuation OR flood OR bushfire OR wildfire OR earthquake OR storm OR cyclone OR "emergency plan" '
              'OR "emergency kit" OR heatwave',
     "collections": ["ready.gov", "zimgit-post-disaster"],
     "articles": ["Wildfires", "Floods", "Extreme Heat", "Severe Weather", "Build a Kit", "Make a Plan",
                  "Evacuation", "Emergency management"],
     "questions": ["What should be in an emergency kit?", "How do I prepare a house for bushfire?",
                   "What do I do in a flood?"]},
]
TOPIC_IDS = {t["id"] for t in TOPICS}


JUNK_TITLE = re.compile(r"^(acrobat distiller|microsoft word|untitled|document\d*|x\d{3,5}e|hp index|general aspects|"
                        r"contents|index|title|\d+)\b", re.I)


def nice_title(title: str, path: str = "") -> str:
    """'ENEWER US ARMY FM-21-76-Survival-2002' -> 'ENEWER US ARMY FM 21 76 Survival 2002'; 'the-ten-bushcraft-
    books' -> 'The ten bushcraft books'. Titles that already read as titles are left alone."""
    t = (title or "").strip()
    if (not t or JUNK_TITLE.match(t)) and path:          # metadata says nothing: the file name usually does
        t = urllib.parse.unquote(path.rsplit("/", 1)[-1])
    t = re.sub(r"\.(pdf|epub|txt|html?)$", "", t, flags=re.I)
    if " " not in t and re.search(r"[-_]", t):
        t = re.sub(r"[-_]+", " ", t).strip()
        if t.islower():
            t = t[:1].upper() + t[1:]
    return library.squash(t) or "Untitled"


class Guides:
    def __init__(self, lib: library.Library, link: Callable[[dict], Optional[str]]):
        self.lib = lib
        self.link = link
        self._lock = threading.Lock()
        self._key = None
        self._counts: Optional[Dict[str, int]] = None
        self._topics: Dict[str, dict] = {}
        self._doc_sizes: Optional[Dict[int, int]] = None

    # ---- cache invalidation: the document index file and the kiwix book list
    def _state_key(self):
        path = self.lib.docs.path
        try:
            mtime = path.stat().st_mtime_ns if path and path.is_file() else 0
        except OSError:
            mtime = 0
        try:
            books = tuple(sorted(b["id"] for b in self.lib.kiwix.books()))
        except library.ServiceError:
            books = ()
        return (str(path), mtime, books)

    def _fresh(self) -> None:
        key = self._state_key()
        with self._lock:
            if key != self._key:
                self._key, self._counts, self._topics, self._doc_sizes = key, None, {}, None

    # ---- document index helpers
    def _doc_rows(self, con: sqlite3.Connection, ids: List[int]) -> Dict[int, dict]:
        if not ids:
            return {}
        marks = ",".join("?" * len(ids))
        rows = con.execute(
            f"SELECT docs.id, docs.path, docs.title, docs.author, docs.pages, docs.status, sources.kind, "
            f"sources.source, sources.book, sources.book_uuid, sources.book_title FROM docs JOIN sources "
            f"ON sources.source = docs.source WHERE docs.id IN ({marks})", ids).fetchall()
        out = {}
        for did, path, title, author, pages, status, kind, source, book, uuid, book_title in rows:
            if kind == "zim":
                ref = {"kind": "zim", "book": book, "uuid": uuid, "path": library.quote_entry(path)}
            else:
                ref = {"kind": "file", "path": source}
            out[did] = {"id": did, "title": nice_title(title, path), "author": author or "", "pages": int(pages or 0),
                        "source": book_title or ("Vault files" if kind == "file" else book),
                        "readable": status in ("ok", "plain"), "url": self.link(ref)}
        return out

    def _sizes(self, con: sqlite3.Connection) -> Dict[int, int]:
        if self._doc_sizes is None:
            self._doc_sizes = {int(d): int(n) for d, n in
                               con.execute("SELECT doc_id, COUNT(*) FROM passages GROUP BY doc_id").fetchall()}
        return self._doc_sizes

    def _topic_docs(self, con: sqlite3.Connection, topic: dict, limit: int) -> List[dict]:
        """Documents that deal with the topic most: many matching passages, in proportion to their length,
        with a bonus when the title itself names the topic."""
        hits = {int(d): int(n) for d, n in con.execute(
            "SELECT doc_id, COUNT(*) FROM passages WHERE passages MATCH ? GROUP BY doc_id", (topic["query"],))}
        titled = {int(d) for (d,) in con.execute(
            "SELECT DISTINCT doc_id FROM passages WHERE passages MATCH ?", ("title : (" + topic["query"] + ")",))}
        sizes = self._sizes(con)
        scored = sorted(hits, key=lambda d: -(hits[d] * (hits[d] / max(1, sizes.get(d, 1))) *
                                             (4.0 if d in titled else 1.0)))
        rows = self._doc_rows(con, scored[:limit * 4])
        exclude = re.compile(topic["exclude"], re.I) if topic.get("exclude") else None
        return dedupe([rows[d] for d in scored[:limit * 4]
                       if d in rows and rows[d]["readable"] and listable(rows[d])
                       and not (exclude and exclude.search(rows[d]["title"]))])[:limit]

    # ---- API
    def topics(self) -> dict:
        """Every topic with how many documents in the Vault deal with it."""
        self._fresh()
        with self._lock:
            counts = self._counts
        if counts is None:
            counts = {}
            if self.lib.docs.present():
                con = self.lib.docs.connect()
                try:
                    for t in TOPICS:
                        counts[t["id"]] = con.execute(
                            "SELECT COUNT(DISTINCT doc_id) FROM passages WHERE passages MATCH ?",
                            (t["query"],)).fetchone()[0]
                except sqlite3.Error as err:
                    raise library.ServiceError(f"document index unreadable: {err}") from None
                finally:
                    con.close()
            with self._lock:
                self._counts = counts
        return {"topics": [{"id": t["id"], "title": t["title"], "blurb": t["blurb"],
                            "documents": counts.get(t["id"], 0)} for t in TOPICS],
                "index": self.lib.docs.present()}

    def topic(self, topic_id: str) -> dict:
        if topic_id not in TOPIC_IDS:
            raise KeyError(topic_id)
        self._fresh()
        with self._lock:
            cached = self._topics.get(topic_id)
        if cached:
            return cached
        topic = next(t for t in TOPICS if t["id"] == topic_id)
        started = time.monotonic()
        documents: List[dict] = []
        notes: List[str] = []
        if self.lib.docs.present():
            con = self.lib.docs.connect()
            try:
                documents = self._topic_docs(con, topic, 16)
            except sqlite3.Error as err:
                notes.append(f"Document index unreadable: {err}")
            finally:
                con.close()
        else:
            notes.append("The document index is not built, so PDF manuals are not listed (run: forge index).")
        articles: List[dict] = []
        try:
            for hit in self.lib.kiwix.resolve_titles(topic["articles"]):
                articles.append({"title": re_title(hit["title"]), "source": hit["book_title"],
                                 "url": self.link({"kind": "zim", "book": hit["book"], "path": hit["path"]})})
        except library.ServiceError as err:
            notes.append(f"The offline library (kiwix-serve) is not answering: {err}")
        collections: List[dict] = []
        try:
            for prefix in topic.get("collections", []):
                for b in self.lib.kiwix.books():
                    if b["book"].startswith(prefix) and not any(c["book"] == b["book"] for c in collections):
                        collections.append({"book": b["book"], "title": b["title"], "articles": b.get("articles", 0),
                                            "url": self.link({"kind": "zim", "book": b["book"], "path": ""})})
        except library.ServiceError:
            pass
        result = {"id": topic["id"], "title": topic["title"], "blurb": topic["blurb"],
                  "questions": topic["questions"], "articles": articles, "documents": documents,
                  "collections": collections, "notes": notes, "ms": int((time.monotonic() - started) * 1000)}
        if not notes:
            with self._lock:
                self._topics[topic_id] = result
        return result

    def documents(self, query: str = "", source: str = "", offset: int = 0, limit: int = 50) -> dict:
        """Every indexed document, A to Z, optionally filtered by title words and by collection."""
        if not self.lib.docs.present():
            return {"total": 0, "items": [], "sources": [], "index": False}
        offset, limit = max(0, int(offset)), max(1, min(200, int(limit)))
        words = [w for w in re.findall(r"[^\W_]+", (query or "").lower()) if len(w) > 1][:8]
        where, args = ["docs.status IN ('ok','plain')"], []
        for w in words:
            where.append("(LOWER(docs.title) LIKE ? ESCAPE '\\' OR LOWER(docs.author) LIKE ? ESCAPE '\\')")
            pattern = "%" + w.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            args += [pattern, pattern]
        if source:
            where.append("docs.source = ?")
            args.append(source)
        clause = " AND ".join(where)
        con = self.lib.docs.connect()
        try:
            total = con.execute(f"SELECT COUNT(*) FROM docs WHERE {clause}", args).fetchone()[0]
            ids = [int(r[0]) for r in con.execute(
                f"SELECT docs.id FROM docs WHERE {clause} ORDER BY LOWER(docs.title) LIMIT ? OFFSET ?",
                args + [limit, offset])]
            rows = self._doc_rows(con, ids)
            sources = [{"source": s, "title": t or b or s, "documents": n} for s, t, b, n in con.execute(
                "SELECT sources.source, sources.book_title, sources.book, COUNT(docs.id) FROM sources JOIN docs "
                "ON docs.source = sources.source WHERE docs.status IN ('ok','plain') GROUP BY sources.source "
                "ORDER BY sources.book_title")]
        except sqlite3.Error as err:
            raise library.ServiceError(f"document index unreadable: {err}") from None
        finally:
            con.close()
        return {"total": total, "offset": offset, "items": dedupe([rows[i] for i in ids if i in rows]),
                "sources": sources, "index": True}


def _title_words(title: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]+", title.lower()) if w not in library.STOPWORDS}


def dedupe(docs: List[dict]) -> List[dict]:
    """The same PDF often sits in two collections (a library and its sub-collection), sometimes under a
    slightly different title ("Handbook of Knots and Splices" / "Handbook of Knots Splices"): list it once,
    noting where else it is. Same page count and mostly the same title words means the same document."""
    out: List[dict] = []
    for d in docs:
        words = _title_words(d["title"])
        twin = next((o for o in out if o["pages"] == d["pages"] and words and _title_words(o["title"]) and
                     len(words & _title_words(o["title"])) / len(words | _title_words(o["title"])) >= 0.5), None)
        if twin:
            if d["source"] != twin["source"] and d["source"] not in twin["also_in"]:
                twin["also_in"].append(d["source"])
            continue
        out.append(dict(d, also_in=[]))
    return out


def listable(doc: dict) -> bool:
    """Good enough to recommend in a topic: an English title that says what it is (not "G39FAE" or a
    translated leaflet; both stay in the A to Z list)."""
    t = doc["title"]
    if re.search(r"[À-ÿĀ-ỹ]", t):
        return False
    return not re.fullmatch(r"[A-Z0-9 ._-]{2,12}", t)


def re_title(title: str) -> str:
    """'Power Outages | Ready.gov' -> 'Power Outages'; 'BURN' (a redirect's spelling) -> 'Burn'."""
    t = re.sub(r"\s*\|\s*Ready\.gov\s*$", "", title or "").strip() or title
    if t.isupper() and len(t) >= 4:
        t = t[:1] + t[1:].lower()
    return t
