#!/usr/bin/env python3
"""BLACKBOX/GHOSTLINK: offline-first operations gateway (Python standard library)."""
from __future__ import annotations

import hashlib
import hmac
import html
import http.client
import ipaddress
import json
import math
import os
import queue
import re
import shutil
import socket
import ssl
import node_identity
import sqlite3
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
import library  # noqa: E402  (FIELD-KNOWLEDGE: Vault retrieval, cited answers, signed source links)
import guides  # noqa: E402  (GUIDES: the library by topic, every document A to Z)
import places  # noqa: E402  (MAP: offline place search built from the Vault's own maps)
import sdr  # noqa: E402  (RECEIVER: a USB RTL-SDR dongle, receive only)
from armory import build as armory  # noqa: E402  (ARMORY: parametric survival prints)

VERSION = "0.5.2"
VENDOR = ROOT / "vendor"
VENDOR_TYPES = {".mjs": "application/javascript", ".js": "application/javascript", ".css": "text/css",
                ".pbf": "application/x-protobuf", ".png": "image/png", ".json": "application/json",
                ".woff2": "font/woff2", ".txt": "text/plain"}
GLYPH_RANGE = re.compile(r"/vendor/fonts/[A-Za-z0-9 ]{1,60}/\d{1,5}-\d{1,5}\.pbf")
LIBRARY_LINK = re.compile(r"/library/(c|d)/(\d{1,12})/([A-Za-z0-9_-]{22})/(.*)")
RANGE = re.compile(r"bytes=(\d*)-(\d*)")
SAFE_CTYPE = re.compile(r"[A-Za-z0-9.+-]+/[A-Za-z0-9.+-]+(?:\s*;\s*[A-Za-z0-9_-]+=[A-Za-z0-9_.+\-\"]+)*")
MAX_BODY = 65536
MAX_DRAIN = 16 * MAX_BODY        # an oversized body up to this size is read and discarded so the client gets the 400
THINK_BLOCK = re.compile(r"<think>.*?(?:</think>|\Z)", re.S)
# Words that carry no search meaning in a question ("How do I make water safe to drink?" -> make water safe drink).
STOPWORDS = frozenset("""a about after again all am an and any are as at be because been before being between both but by
can could did do does doing down during each few for from further had has have having he her here hers him his how i if
in into is it its itself just me more most my myself no nor not now of off on once only or other our ours out over own
same she should so some such than that the their them then there these they this those through to too under until up
very was we were what when where which while who whom why will with would you your yours""".split())
SAFE_RECIPIENT = re.compile(r"^(broadcast|![0-9a-fA-F]{8})$")
UTC = lambda: datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def disposition(kind, name):
    """Content-Disposition that never breaks on non-ASCII names (RFC 6266 filename* plus an ASCII fallback)."""
    name = re.sub(r"[\x00-\x1f\x7f\"\\/]", "_", name)[:120] or "file"
    ascii_name = name.encode("ascii", "replace").decode("ascii").replace("?", "_")
    return f'{kind}; filename="{ascii_name}"; filename*=UTF-8\'\'{urllib.parse.quote(name, safe="")}'


def bad_text(value, label, maxlen, *, allow_empty=False):
    if not isinstance(value, str):
        raise ValueError(f"{label} must be text")
    value = value.strip()
    if (not value and not allow_empty) or len(value) > maxlen or "\x00" in value:
        raise ValueError(f"{label} is empty or too long (max {maxlen})")
    return value


def safe_number(value, label, lo=-float("inf"), hi=float("inf")):
    if isinstance(value, bool):
        raise ValueError(f"{label} must be numeric, not boolean")
    try:
        number = float(value)
    except (ValueError, TypeError):
        raise ValueError(f"{label} must be numeric") from None
    if not math.isfinite(number) or not lo <= number <= hi:
        raise ValueError(f"{label} must be between {lo} and {hi}")
    return number


def safe_date(value):
    if value in (None, ""):
        return ""
    value = bad_text(value, "Expiry", 10)
    try:
        return datetime.strptime(value, "%Y-%m-%d").date().isoformat()
    except ValueError:
        raise ValueError("Expiry must be YYYY-MM-DD") from None


def env_bool(name):
    return os.environ.get(name, "").lower() in ("yes", "true", "1", "on")


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.lock = threading.RLock()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # SQLite's default file mode follows the caller's umask (often 0644).
        # Store field notes, waypoints and contact details in a private DB.
        if os.name == "posix":
            try:
                handle = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except FileExistsError:
                if not self.path.is_file():
                    raise ValueError("Database path is not a regular file")
            else:
                os.close(handle)
            os.chmod(self.path,0o600)
        self.init()

    @contextmanager
    def connect(self):
        db = sqlite3.connect(str(self.path), timeout=20)
        try:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA busy_timeout=20000")
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def init(self):
        with self.lock, self.connect() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS supplies(
              id INTEGER PRIMARY KEY, name TEXT NOT NULL, quantity REAL NOT NULL DEFAULT 0,
              unit TEXT NOT NULL DEFAULT 'units', minimum REAL NOT NULL DEFAULT 0,
              expiry TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '');
            CREATE TABLE IF NOT EXISTS notes(
              id INTEGER PRIMARY KEY, title TEXT NOT NULL, body TEXT NOT NULL,
              created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS messages(
              id INTEGER PRIMARY KEY, direction TEXT NOT NULL, sender TEXT NOT NULL,
              recipient TEXT NOT NULL, body TEXT NOT NULL, status TEXT NOT NULL,
              created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS events(
              id INTEGER PRIMARY KEY, source TEXT NOT NULL, detail TEXT NOT NULL,
              created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS waypoints(
              id INTEGER PRIMARY KEY, name TEXT NOT NULL, latitude REAL NOT NULL,
              longitude REAL NOT NULL, category TEXT NOT NULL DEFAULT 'location',
              notes TEXT NOT NULL DEFAULT '', created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS node_sequences(node TEXT PRIMARY KEY, seq INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS telemetry(
              id INTEGER PRIMARY KEY, node_id TEXT NOT NULL, captured TEXT NOT NULL,
              values_json TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS telemetry_idx ON telemetry(node_id, id DESC);
            CREATE TABLE IF NOT EXISTS knowledge(
              slug TEXT PRIMARY KEY, title TEXT NOT NULL, body TEXT NOT NULL, updated TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS checklist(
              id INTEGER PRIMARY KEY, title TEXT NOT NULL, checked INTEGER NOT NULL DEFAULT 0,
              checked_at TEXT NOT NULL DEFAULT '');
            """)
            for identifier, title in enumerate((
                "Confirm people and immediate safety",
                "Check certified alarms and exits",
                "Check water and critical medication",
                "Verify independent power and radio",
                "Update field notes and emergency contacts",
            ), start=1):
                db.execute("INSERT OR IGNORE INTO checklist(id,title) VALUES(?,?)",(identifier,title))
            columns = [r[1] for r in db.execute("PRAGMA table_info(messages)")]
            if "packet_id" not in columns:
                db.execute("ALTER TABLE messages ADD COLUMN packet_id TEXT DEFAULT NULL")
            if "error" not in columns:
                db.execute("ALTER TABLE messages ADD COLUMN error TEXT NOT NULL DEFAULT ''")
            if "released_at" not in columns:
                db.execute("ALTER TABLE messages ADD COLUMN released_at TEXT NOT NULL DEFAULT ''")
            db.execute("UPDATE messages SET status='local-only' WHERE status LIKE 'queued locally%'")
            # Durable inbound de-duplication, including after a process restart.
            db.execute("DELETE FROM messages WHERE direction='incoming' AND packet_id IS NOT NULL "
                       "AND packet_id<>'' AND id NOT IN (SELECT MIN(id) FROM messages "
                       "WHERE direction='incoming' AND packet_id IS NOT NULL AND packet_id<>'' "
                       "GROUP BY sender,packet_id)")
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS incoming_radio_packet_unique "
                       "ON messages(sender,packet_id) "
                       "WHERE direction='incoming' AND packet_id IS NOT NULL AND packet_id<>''")
            try:
                db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_fts USING fts5(slug UNINDEXED, title, body)")
                self.fts = True
            except sqlite3.OperationalError:
                self.fts = False
            db.commit()
        self.index_knowledge()

    def recover_radio_outbox(self):
        """Only the exclusive radio-owning server may call this during startup.

        Maintenance commands (backup, check, reindex) and a second observer
        must not rewrite a live radio worker's queued/in-flight messages.
        """
        self.execute("UPDATE messages SET status='requires-manual-review' "
                     "WHERE direction='outgoing' "
                     "AND status IN ('submitting-uncertain','queued-for-radio')")

    def query(self, sql, args=()):
        with self.lock, self.connect() as db:
            return [dict(r) for r in db.execute(sql, args).fetchall()]

    def one(self, sql, args=()):
        data = self.query(sql, args)
        return data[0] if data else None

    def execute(self, sql, args=()):
        with self.lock, self.connect() as db:
            cur = db.execute(sql, args)
            db.commit()
            return cur.lastrowid, cur.rowcount

    def event(self, source, detail):
        self.execute("INSERT INTO events(source,detail) VALUES(?,?)", (source[:50], detail[:500]))

    def index_knowledge(self):
        root = ROOT / "knowledge"
        if not root.exists():
            return
        documents = []
        for path in sorted(root.glob("*.md")):
            content = path.read_text(encoding="utf-8")[:100000]
            title = content.splitlines()[0].lstrip("# ").strip() if content else path.stem
            documents.append((path.stem, title, content, UTC()))
        with self.lock, self.connect() as db:
            for item in documents:
                db.execute("INSERT INTO knowledge(slug,title,body,updated) VALUES(?,?,?,?) "
                           "ON CONFLICT(slug) DO UPDATE SET title=excluded.title,body=excluded.body,updated=excluded.updated "
                           "WHERE knowledge.title<>excluded.title OR knowledge.body<>excluded.body", item)
            # Deleted or renamed local reference files must disappear from results.
            if documents:
                placeholders=",".join("?" for _ in documents)
                db.execute(f"DELETE FROM knowledge WHERE slug NOT IN ({placeholders})",
                           tuple(item[0] for item in documents))
            else:
                db.execute("DELETE FROM knowledge")
            if self.fts:
                db.execute("DELETE FROM knowledge_fts")
                db.execute("INSERT INTO knowledge_fts(slug,title,body) SELECT slug,title,body FROM knowledge")
            db.commit()

    def search_knowledge(self, term, limit=12):
        """Ranked search that accepts plain questions.

        Stop words are dropped and the remaining terms are OR-ed, so a document needs only some of them;
        bm25 ranks documents matching more (and rarer) terms first. Terms of 3+ characters also match as
        prefixes ("drink" finds "drinking").
        """
        term = bad_text(term, "Search", 500)
        tokens = [t.lower() for t in re.findall(r"[\w-]+", term, flags=re.UNICODE)]
        keys = list(dict.fromkeys(t for t in tokens if t not in STOPWORDS)) or list(dict.fromkeys(tokens))
        keys = keys[:10]
        if not keys:
            return []
        if self.fts:
            expression = " OR ".join('"' + t.replace('"', '') + '"' + ("*" if len(t) >= 3 else "") for t in keys)
            try:
                return self.query("SELECT slug,title,substr(body,1,2400) AS body "
                                  "FROM knowledge_fts WHERE knowledge_fts MATCH ? "
                                  "ORDER BY bm25(knowledge_fts) LIMIT ?", (expression, limit))
            except sqlite3.OperationalError:
                pass
        scored = []
        for row in self.query("SELECT slug,title,body FROM knowledge"):
            text = (row["title"] + "\n" + row["body"]).lower()
            hits = sum(1 for k in keys if k in text)
            if hits:
                scored.append((-hits, row["title"].lower(), {"slug": row["slug"], "title": row["title"],
                                                              "body": row["body"][:2400]}))
        scored.sort(key=lambda item: item[:2])
        return [item[2] for item in scored[:limit]]

    def search_knowledge_any(self, words, limit=8):
        """Notes matching ANY of the words (the library re-ranks them); search_knowledge keeps AND semantics."""
        tokens = [w for w in words if isinstance(w, str) and re.fullmatch(r"[\w-]{1,60}", w, flags=re.UNICODE)][:16]
        if not tokens:
            return []
        if self.fts:
            expression = " OR ".join('"' + t + '"' for t in tokens)
            try:
                return self.query("SELECT slug,title,body FROM knowledge_fts WHERE knowledge_fts MATCH ? "
                                  "ORDER BY bm25(knowledge_fts) LIMIT ?", (expression, limit))
            except sqlite3.OperationalError:
                pass
        clauses = " OR ".join("title LIKE ? OR body LIKE ?" for _ in tokens)
        args = tuple(x for t in tokens for x in ("%" + t + "%", "%" + t + "%"))
        return self.query(f"SELECT slug,title,body FROM knowledge WHERE {clauses} ORDER BY title LIMIT ?", args + (limit,))

    def backup(self, destination):
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        if os.name == "posix":
            try:
                handle=os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except FileExistsError:
                if not destination.is_file():
                    raise ValueError("Backup destination is not a regular file")
            else:
                os.close(handle)
            os.chmod(destination,0o600)
        with self.lock, self.connect() as src:
            dst = sqlite3.connect(str(destination))
            try:
                src.backup(dst)
                dst.commit()
            finally:
                dst.close()
        return destination

    def claim_radio_message(self):
        """Persist an uncertain handoff *before* calling the radio API.

        After power loss or process crash, this message will not be transmitted
        automatically on restart. The operator must assess duplicate risk.
        """
        with self.lock, self.connect() as db:
            db.execute("UPDATE messages SET status='release-expired' "
                       "WHERE direction='outgoing' AND status='queued-for-radio' "
                       "AND (released_at='' OR (julianday('now') - julianday(released_at)) * 86400 > 120)")
            row = db.execute("SELECT id,recipient,body FROM messages "
                             "WHERE direction='outgoing' AND status='queued-for-radio' "
                             "ORDER BY id LIMIT 1").fetchone()
            if row is None:
                return None
            db.execute("UPDATE messages SET status='submitting-uncertain',error='' "
                       "WHERE id=?", (row['id'],))
            return dict(row)

    def latest_nodes(self):
        return self.query("SELECT t.node_id,t.captured,t.values_json FROM telemetry t "
                          "JOIN (SELECT node_id,MAX(id) AS id FROM telemetry GROUP BY node_id) m "
                          "ON t.id=m.id ORDER BY t.node_id")


def validate_supply(obj, partial=False):
    if not isinstance(obj, dict):
        raise ValueError("Expected object")
    out = {}
    fields = ("name", "quantity", "unit", "minimum", "expiry", "notes")
    if not partial and not all(k in obj for k in ("name", "quantity")):
        raise ValueError("Supply requires name and quantity")
    for k in fields:
        if k not in obj:
            continue
        if k in ("name", "unit", "notes"):
            out[k] = bad_text(obj[k], k.title(), {"name":120,"unit":24,"notes":1000}[k], allow_empty=k=="notes")
        elif k in ("quantity", "minimum"):
            out[k] = safe_number(obj[k], k, 0, 1e12)
        else:
            out[k] = safe_date(obj[k])
    return out


def estimate_power(x):
    capacity=safe_number(x.get("capacity_wh"),"Battery capacity (Wh)",0,10000000)
    efficiency=safe_number(x.get("efficiency_percent",85),"Conversion efficiency (%)",1,100)
    reserve=safe_number(x.get("reserve_percent",20),"Reserved charge (%)",0,99)
    loads=x.get("loads_w")
    if not isinstance(loads,dict) or not loads or len(loads)>12:
        raise ValueError("Provide named device power loads in watts")
    clean={}
    for name,value in loads.items():
        key=bad_text(name,"Device name",50)
        clean[key]=safe_number(value,key,0,1000000)
    total=sum(clean.values())
    usable=capacity*(efficiency/100)*(1-reserve/100)
    return {"capacity_wh":capacity,"usable_wh":round(usable,2),"total_load_w":round(total,2),
            "loads_w":clean,"estimated_hours":round(usable/total,2) if total>0 else None,
            "battery_remaining_assumption":"Assumes full rated battery capacity is available at calculation start",
            "warning":"Estimate only. Hardware, depth-of-discharge limits, inverter idle load, battery health and temperature may reduce runtime."}


@contextmanager
def open_mbtiles(path):
    # as_uri() gives file:///E:/... on Windows and file:///... elsewhere (percent-encoded), read-only.
    con=sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro",uri=True)
    try:yield con
    finally:con.close()


def build_geojson(points):
    return {"type":"FeatureCollection","features":[{"type":"Feature","geometry":{"type":"Point","coordinates":[p["longitude"],p["latitude"]]},"properties":{"name":p["name"],"category":p["category"],"notes":p["notes"]}} for p in points]}


def build_gpx(points):
    tracks = []
    for p in points:
        tracks.append(f'<wpt lat="{p["latitude"]}" lon="{p["longitude"]}"><name>{xml_escape(p["name"])}</name><desc>{xml_escape(p["notes"])}</desc><type>{xml_escape(p["category"])}</type></wpt>')
    return ('<?xml version="1.0" encoding="utf-8"?>\n'
            '<gpx version="1.1" creator="BLACKBOX" xmlns="http://www.topografix.com/GPX/1/1">\n'
            + '\n'.join(tracks) + '\n</gpx>')


def field_report(store, status):
    """Standalone printable report made only from stored operator-entered records."""
    esc = lambda value: html.escape(str(value if value is not None else ""), quote=True)
    def table(headers, rows):
        if not rows:
            return '<p class="empty">No records stored.</p>'
        head = "".join("<th>" + esc(h) + "</th>" for h in headers)
        body = "".join("<tr>" + "".join("<td>" + esc(c) + "</td>" for c in row) + "</tr>" for row in rows)
        return "<table><thead><tr>" + head + "</tr></thead><tbody>" + body + "</tbody></table>"
    checklist = store.query("SELECT title,checked,checked_at FROM checklist ORDER BY id")
    supplies = store.query("SELECT name,quantity,unit,minimum,expiry,notes FROM supplies ORDER BY name COLLATE NOCASE,id")
    waypoints = store.query("SELECT name,latitude,longitude,category,notes FROM waypoints ORDER BY id")
    notes = store.query("SELECT title,body,created FROM notes ORDER BY id DESC LIMIT 200")
    devices = store.latest_nodes()
    checked = sum(bool(c["checked"]) for c in checklist)
    parts = [f"<h1>BLACKBOX / GHOSTLINK — field report</h1>"
             f"<p>Snapshot generated: <strong>{esc(UTC())} (UTC)</strong></p>"
             "<div class='warning'>LOCAL SNAPSHOT, NOT VERIFIED EMERGENCY DATA. "
             "Check timestamps, quantities and locations independently. "
             "A checked task is an operator declaration, not a successful physical test.</div>"
             f"<p><strong>Radio bridge state:</strong> {esc(status['radio']['state'])}; "
             "radio transmissions and delivery are not guaranteed.</p>"
             f"<h2>Readiness checks ({checked}/{len(checklist)} self-reported)</h2>"
             + table(["Task", "Recorded", "Time (UTC)"], [[c['title'], "YES" if c['checked'] else "NO",c['checked_at']] for c in checklist])
             + "<h2>Supplies</h2>" + table(["Item", "Quantity", "Unit", "Minimum", "Expires", "Details"],
               [[x['name'],x['quantity'],x['unit'],x['minimum'],x['expiry'],x['notes']] for x in supplies])
             + "<h2>Saved waypoints</h2>" + table(["Label", "Latitude", "Longitude", "Type", "Details"],
               [[x['name'],x['latitude'],x['longitude'],x['category'],x['notes']] for x in waypoints])
             + "<h2>Latest device reports (uncalibrated unless independently validated)</h2>" +
               table(["Node", "Reported at (UTC)", "Measurements"],
               [[d['node_id'],d['captured'],d['values_json']] for d in devices])
             + "<h2>Recent field notes (newest first, up to 200)</h2>" +
               table(["Title", "Recorded", "Details"], [[x['title'],x['created'],x['body']] for x in notes])
             + "<p class='end'>This document is self-contained and does not require a BLACKBOX server or internet. "
               "Store securely; it may contain private information.</p>"]
    css = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>BLACKBOX field report</title>
<style>*{box-sizing:border-box}body{font:15px/1.5 system-ui,sans-serif;background:#fff;color:#14282a;margin:0 auto;padding:32px;max-width:1080px}
h1{border-bottom:3px solid #156b58;padding-bottom:12px}h2{padding-top:22px;border-bottom:1px solid #c8d3d0}
table{border-collapse:collapse;width:100%;font-size:13px;table-layout:fixed}th,td{border:1px solid #aabbb6;padding:8px;text-align:left;vertical-align:top;overflow-wrap:anywhere;white-space:pre-wrap}
th{background:#dbeae4}.warning{border:2px solid #a86b15;padding:13px;background:#fff3db}.empty{color:#657a76}.end{color:#50645f;font-size:12px}
@media print{body{padding:0;font-size:12px}h2{break-after:avoid}tr{break-inside:avoid}thead{display:table-header-group}}</style></head><body>"""
    return (css + "\n".join(parts) + "</body></html>").encode('utf-8')


class Blackbox:
    def __init__(self, db_path=None, *, token=None, node_registry=None, ha_url=None, ha_token=None, model=None, radio_enabled=False, serial_port=None, mbtiles=None,
                 vault=None, kiwix_url=None, ollama_url=None, embed_model=None):
        self.store = Store(db_path or os.environ.get("BLACKBOX_DB", str(ROOT / "blackbox.sqlite3")))
        self.token = token if token is not None else os.environ.get("BLACKBOX_TOKEN", "")
        self.node_registry = node_registry or os.environ.get("BLACKBOX_NODE_REGISTRY")
        self.ha_url = (ha_url if ha_url is not None else os.environ.get("BLACKBOX_HA_URL", "")).rstrip("/")
        self.ha_token = ha_token if ha_token is not None else os.environ.get("BLACKBOX_HA_TOKEN", "")
        self.model = model if model is not None else os.environ.get("BLACKBOX_OLLAMA_MODEL", "")
        self.radio_enabled = radio_enabled or env_bool("BLACKBOX_MESH_ENABLED")
        self.serial_port = serial_port if serial_port is not None else os.environ.get("BLACKBOX_MESH_PORT", "")
        self.mbtiles = Path(mbtiles) if mbtiles else Path(os.environ["BLACKBOX_MBTILES"]) if os.environ.get("BLACKBOX_MBTILES") else None
        self.radio_state = "disabled" if not self.radio_enabled else "not-connected"
        self.radio_error = ""
        self.worker = None
        self.started = time.monotonic()
        self.library = library.Library(
            vault=vault if vault is not None else os.environ.get("BLACKBOX_VAULT", ""),
            kiwix_url=kiwix_url or os.environ.get("BLACKBOX_KIWIX_URL") or library.DEFAULT_KIWIX_URL,
            ollama_url=ollama_url or os.environ.get("BLACKBOX_OLLAMA_URL") or library.DEFAULT_OLLAMA_URL,
            model=self.model, embed_model=embed_model if embed_model is not None else os.environ.get("BLACKBOX_EMBED_MODEL", ""),
            local_search=self.store.search_knowledge_any)
        # Source links are opened in new tabs, which cannot send the Bearer token: they carry an expiring HMAC.
        key = hashlib.sha256(b"blackbox-library-links-v1\0" + self.token.encode("utf-8")).digest() if self.token else os.urandom(32)
        self.links = library.LinkSigner(key)
        self.armory_slot = threading.BoundedSemaphore(1)
        self.preview_slot = threading.BoundedSemaphore(1)    # live previews never queue behind a long build
        self.answers = library.AskJobs(self.library)
        self.guides = guides.Guides(self.library, self.link_for)
        places_db = os.environ.get("BLACKBOX_PLACES_DB") or str(self.store.path.with_name("places.sqlite3"))
        self.places = places.Places(Path(places_db), self.vault_maps)
        self.receiver = sdr.Receiver(Path(os.environ.get("BLACKBOX_STATE_DIR") or self.store.path.parent))
        self._armory_build = {"state": "idle"}
        self._armory_build_lock = threading.Lock()

    def link_for(self, ref):
        """A signed /library/... URL for a passage reference (None for local notes, which open in the app)."""
        kind = ref.get("kind")
        if kind == "zim":
            book = ref.get("book", "")
            if ref.get("uuid"):
                try:
                    book = next((b["book"] for b in self.library.kiwix.books() if b["id"] == ref["uuid"]), book)
                except library.ServiceError:
                    pass
            return self.links.book_url(book, ref.get("path", ""), ref.get("page"))
        if kind == "file" and self.library.files.resolve(ref.get("path", ""), ("docs/", "armory/")):
            return self.links.file_url(ref["path"], ref.get("page"))
        return None

    def ask(self, question, use_model=True, model=None):
        question = bad_text(question, "Question", 500)
        return self.library.ask(question, use_model=use_model, link=self.link_for, model=model)

    def start_answer(self, question, model=None):
        question = bad_text(question, "Question", 500)
        return self.answers.start(question, model=model, link=self.link_for)

    def library_search(self, question):
        question = bad_text(question, "Search", 500)
        if not self.library.slots.acquire(timeout=2):
            raise library.Busy("BLACKBOX is busy answering; try again shortly")
        try:
            passages, diag = self.library.retrieve(question, k=10)
        finally:
            self.library.slots.release()
        return {"query": question, "retrieval": diag, "results": [
            {"n": i, "kind": p.kind, "title": p.title, "source": p.source, "heading": p.heading, "page": p.page,
             "text": p.text, "ref": p.ref, "url": self.link_for(p.ref), "score": round(p.score, 3)}
            for i, p in enumerate(passages, 1)]}

    def armory_catalog(self):
        """Published parts (from the Vault) with signed download links, plus the operator's own print files."""
        index, records = self.library.files.load()
        manifest, published = {}, False
        if self.library.vault:
            path = self.library.files.resolve(armory.VAULT_BASE + "/manifest.json", ("armory/",))
            if path:
                try:
                    manifest, published = json.loads(path.read_text(encoding="utf-8")), True
                except (OSError, ValueError):
                    manifest = {}
        def link(rel):
            return self.links.file_url(rel) if rel in records else None
        parts = []
        for part in manifest.get("parts", []):
            base = f"{armory.VAULT_BASE}/{part['id']}/"
            outputs = []
            for out in part.get("outputs", []):
                outputs.append({"variant": out.get("variant", ""), "stl": link(base + out["stl"]),
                                "preview": link(base + out["preview"]), "mesh": out.get("mesh", {}),
                                "fits": out.get("fits", {}),
                                "gcode": [dict(g, url=link(base + g["gcode"])) for g in out.get("gcode", [])]})
            parts.append({k: part.get(k) for k in ("id", "title", "category", "description", "licence", "commercial",
                                                   "author", "version", "params", "print", "customisable")}
                         | {"outputs": outputs})
        local = armory.load_parts()
        for pid, spec in local.items():      # parts in this software but not yet published to the Vault
            if not any(p["id"] == pid for p in parts):
                parts.append({k: spec.get(k) for k in ("id", "title", "category", "description", "licence",
                                                       "commercial", "author", "version", "params", "print")}
                             | {"outputs": [], "customisable": True})
        bundled = armory.bundled_previews()
        for part in parts:
            part["variants"] = [v["id"] for v in armory.variants(local[part["id"]])] if part["id"] in local else []
            part["customisable"] = part["id"] in local
            pieces = (bundled.get(part["id"]) or {}).get("pieces") or {}
            part["pictures"] = [{"variant": v, "url": "/armory/previews/" + piece["png"], "bbox_mm": piece.get("bbox_mm"),
                                 "volume_cm3": piece.get("volume_cm3")} for v, piece in sorted(pieces.items())]
        user = [{"path": rel, "name": rel.split("/", 2)[-1], "size": rec.get("size", 0), "url": self.links.file_url(rel)}
                for rel, rec in sorted(records.items()) if rel.startswith("armory/user/")]
        return {"published": published, "built_utc": manifest.get("built_utc", ""),
                "printers": manifest.get("printers") or {k: {"title": v["title"], "bed_mm": v["bed_mm"]}
                                                         for k, v in armory.load_printers().items()},
                "tools": {"openscad": bool(armory.find_openscad()), "orcaslicer": bool(armory.find_orca())},
                "build": self.armory_build_state(), "build_blocker": self.armory_build_blocker(),
                "parts": sorted(parts, key=lambda p: (p["category"], p["title"])), "user_files": user}

    def armory_build_blocker(self):
        """Why the part library cannot be built from the app right now, in plain words (None if it can)."""
        vault = self.library.vault
        if not vault:
            return "No Vault is connected, so there is nowhere to store the built parts."
        if not armory.find_openscad():
            return ("OpenSCAD is not installed on this computer. Install it from openscad.org (or set OPENSCAD "
                    "to its path) and restart BLACKBOX, or build the parts on the Forge PC.")
        meta = vault / ".forge"
        if not os.access(vault, os.W_OK) or (meta.exists() and not os.access(meta, os.W_OK)):
            return ("This Vault is read-only here (the recommended field setup). Build the parts on the Forge "
                    "PC, where the Vault is writable.")
        return None

    def armory_build_state(self):
        with self._armory_build_lock:
            state = dict(self._armory_build)
        state["log"] = list(state.get("log", []))[-8:]
        if state.get("started"):
            state["elapsed_s"] = round((state.get("ended") or time.monotonic()) - state["started"], 1)
        state.pop("started", None)
        state.pop("ended", None)
        return state

    def armory_build_start(self):
        blocker = self.armory_build_blocker()
        if blocker:
            raise armory.ToolMissing(blocker) if "OpenSCAD" in blocker else ValueError(blocker)
        with self._armory_build_lock:
            if self._armory_build.get("state") == "running":
                raise library.Busy("The part library is already being built")
            self._armory_build = {"state": "running", "done": 0, "total": len(armory.load_parts()), "part": "",
                                  "title": "", "slicing": bool(armory.find_orca()), "log": [], "error": None,
                                  "started": time.monotonic(), "ended": None}
        threading.Thread(target=self._armory_build_run, name="blackbox-armory-build", daemon=True).start()
        return self.armory_build_state()

    def _armory_build_run(self):
        state = self._armory_build

        def log(line):
            with self._armory_build_lock:
                state["log"] = (state["log"] + [str(line)[:300]])[-40:]

        def progress(update):
            with self._armory_build_lock:
                state.update({k: update[k] for k in ("done", "total", "part", "title", "slicing") if k in update})

        try:
            armory.publish(self.library.vault, slice_parts=True, log=log, progress=progress)
            outcome = {"state": "done"}
            self.store.event("armory", f"Part library built from the app: {state.get('total')} part(s)")
        except armory.ArmoryError as err:
            outcome = {"state": "error", "error": str(err)[:300]}
        except Exception as err:  # forge.LockedError / ReadOnlyVaultError and anything unexpected
            name = type(err).__name__
            if name == "LockedError":
                message = "Forge is updating this Vault right now. Try again when it has finished."
            elif name == "ReadOnlyVaultError":
                message = "This Vault is read-only here. Build the parts on the Forge PC."
            else:
                message = f"Build failed: {str(err)[:250] or name}"
                print("BLACKBOX armory build error:", repr(err)[:300], file=sys.stderr, flush=True)
            outcome = {"state": "error", "error": message}
        with self._armory_build_lock:
            state.update(outcome, ended=time.monotonic())

    def armory_preview(self, data):
        """PNG of a part at custom parameters, for the Customise panel. Returns (png bytes, mesh report)."""
        parts = armory.load_parts()
        part_id = data.get("part")
        if not isinstance(part_id, str) or part_id not in parts:
            raise ValueError("Unknown part")
        spec = parts[part_id]
        params = {k: float(v["default"]) for k, v in (spec.get("params") or {}).items()}
        params.update(armory.check_params(spec, data.get("params") or {}))
        variant = data.get("variant", "") or ""
        if variant not in [v["id"] for v in armory.variants(spec)]:
            raise ValueError("Unknown variant")
        if not self.preview_slot.acquire(timeout=20):
            raise library.Busy("Another preview is still rendering")
        try:
            return armory.preview_bytes(spec, params, variant, timeout=90)
        finally:
            self.preview_slot.release()

    def armory_render(self, data):
        """Build a customised part on this machine. Returns (bytes, filename, content type)."""
        parts = armory.load_parts()
        part_id = data.get("part")
        if not isinstance(part_id, str) or part_id not in parts:
            raise ValueError("Unknown part")
        spec = parts[part_id]
        params = {k: float(v["default"]) for k, v in (spec.get("params") or {}).items()}
        params.update(armory.check_params(spec, data.get("params") or {}))
        variant = data.get("variant", "") or ""
        if variant not in [v["id"] for v in armory.variants(spec)]:
            raise ValueError("Unknown variant")
        printer = data.get("printer") or ""
        material = (data.get("material") or spec["print"]["material"]).lower()
        if printer and printer not in armory.load_printers():
            raise ValueError("Unknown printer")
        if material not in armory.MATERIALS:
            raise ValueError("Unknown material")
        if not self.armory_slot.acquire(timeout=30):
            raise library.Busy("Another part is being built; try again in a minute")
        try:
            with tempfile.TemporaryDirectory(prefix="armory-") as tmp:
                name = armory.output_name(spec, variant) + "-custom"
                stl = Path(tmp) / (name + ".stl")
                report = armory.render(spec, params, stl, variant=variant, timeout=180)
                if not printer:
                    return stl.read_bytes(), name + ".stl", "model/stl", report
                if not armory.fits(report, armory.load_printers()[printer]):
                    raise ValueError(f"This part ({report['bbox_mm']} mm) does not fit the {printer} build volume")
                gcode = Path(tmp) / f"{name}__{printer}__{material}.gcode"
                info = armory.slice_stl(stl, printer, material, gcode, timeout=600)
                return gcode.read_bytes(), gcode.name, "text/x-gcode", dict(report, slice=info)
        finally:
            self.armory_slot.release()

    def vault_maps(self):
        """Paths of the Vault's vector maps (PMTiles), for the place index."""
        try:
            _, records = self.library.files.load()
        except (library.ServiceError, OSError, ValueError):
            return []
        out = []
        for rel in sorted(records):
            if rel.startswith("maps/") and rel.endswith(".pmtiles"):
                path = self.library.files.resolve(rel, ("maps/",))
                if path:
                    out.append(Path(path))
        return out

    def place_query(self, query):
        """GET /api/places?q=…&lat=…&lon=… (search) or ?near=hospital&lat=…&lon=… (nearest essentials)."""
        qs = urllib.parse.parse_qs(query)
        def number(name, lo, hi):
            raw = (qs.get(name) or [""])[0].strip()
            if not raw:
                return None
            try:
                v = float(raw)
            except ValueError:
                raise ValueError(f"{name} must be a number") from None
            if not (lo <= v <= hi) or not math.isfinite(v):
                raise ValueError(f"{name} out of range")
            return v
        lat, lon = number("lat", -90, 90), number("lon", -180, 180)
        if (lat is None) != (lon is None):
            raise ValueError("lat and lon go together")
        status = self.places.ensure()
        near = (qs.get("near") or [""])[0].strip()
        if near:
            if lat is None:
                raise ValueError("Nearest needs a position (lat and lon)")
            out = self.places.nearest(near, lat, lon, limit=8)
        else:
            out = self.places.search((qs.get("q") or [""])[0], lat, lon, limit=12)
        out["index"] = status
        return out

    def maps_catalog(self):
        """Offline vector maps in the Vault (PMTiles), most detailed first, with long-lived signed links."""
        _, records = self.library.files.load()
        maps = []
        for rel in sorted(records):
            if not (rel.startswith("maps/") and rel.endswith(".pmtiles")):
                continue
            path = self.library.files.resolve(rel, ("maps/",))
            if not path:
                continue
            try:
                info = library.pmtiles_info(path)
            except (library.ServiceError, OSError) as error:
                maps.append({"file": rel, "error": str(error)})
                continue
            if info["tile_type"] != "mvt":
                continue
            w, s, e, n = info["bounds"]
            maps.append(dict(info, file=rel, size=records[rel].get("size", 0),
                             title=rel.rsplit("/", 1)[-1][:-8].replace("-", " ").replace("_", " "),
                             area=max(e - w, 0) * max(n - s, 0),
                             url=self.links.file_url(rel, ttl=library.MAP_LINK_TTL, stable=3600)))
        maps.sort(key=lambda m: (-m.get("maxzoom", 0), m.get("area", 0)))
        return {"maps": maps, "glyphs": "/vendor/fonts/{fontstack}/{range}.pbf", "sprite": "/vendor/sprites/v4/dark",
                "available": [] if any("error" not in m for m in maps) else catalogue_maps()}

    def library_status(self):
        status = self.library.status()
        books = []
        for b in status["kiwix"]["books"]:
            books.append(dict(b, url=self.links.book_url(b["book"], "")))
        return dict(status, kiwix=dict(status["kiwix"], books=books))

    def map_metadata(self):
        if not self.mbtiles or not self.mbtiles.is_file():
            return {"mbtiles_configured":False,"mbtiles_raster_usable":False}
        try:
            with open_mbtiles(self.mbtiles) as con:
                meta=dict(con.execute("SELECT name,value FROM metadata").fetchall())
                form=meta.get("format", "").lower()
                raster=form in ("png","jpg","jpeg","webp")
                bounds=con.execute("SELECT MIN(zoom_level),MAX(zoom_level) FROM tiles").fetchone()
                return {"mbtiles_configured":True,"mbtiles_raster_usable":raster,
                        "format":form,"min_zoom":bounds[0],"max_zoom":bounds[1],
                        "detail":"Raster tile display only; vector MBTiles not supported"}
        except sqlite3.Error:
            return {"mbtiles_configured":True,"mbtiles_raster_usable":False,"detail":"Could not open MBTiles as valid raster tile database"}

    def read_tile(self,z,x,y):
        meta=self.map_metadata()
        if not meta.get("mbtiles_raster_usable"):
            raise ValueError("No usable raster MBTiles file configured")
        if not 0<=z<=22 or not 0<=x<2**z or not 0<=y<2**z:
            raise ValueError("Invalid tile coordinates")
        y_tms=2**z-1-y
        with open_mbtiles(self.mbtiles) as con:
            result=con.execute("SELECT tile_data FROM tiles WHERE zoom_level=? AND tile_column=? AND tile_row=?",(z,x,y_tms)).fetchone()
        if not result:return None
        mime={"png":"image/png","jpg":"image/jpeg","jpeg":"image/jpeg","webp":"image/webp"}[meta["format"]]
        return result[0],mime

    def status(self):
        supplies = self.store.one("SELECT COUNT(*) AS n, SUM(CASE WHEN quantity<minimum THEN 1 ELSE 0 END) AS low FROM supplies")
        pending = self.store.one("SELECT COUNT(*) AS n FROM messages WHERE direction='outgoing' AND status='queued-for-radio'")
        manual_review = self.store.one("SELECT COUNT(*) AS n FROM messages WHERE direction='outgoing' "
                                       "AND status IN ('requires-manual-review','failed-transmission-uncertain','release-expired')")
        return {"name":"BLACKBOX + GHOSTLINK", "version":VERSION,"offline_first":True,
                "database":"online", "uptime_seconds":int(time.monotonic()-self.started),
                "radio":{"enabled":self.radio_enabled,"state":self.radio_state,"error":self.radio_error,
                         "capability":"not verified on physical hardware"},
                "home_assistant":{"configured":bool(self.ha_url and self.ha_token),"mode":"read-only"},
                "assistant":{"local_model_configured":bool(self.model),"search_available":True},
                "library":self.library.summary(),
                "maps":{**self.map_metadata(), "gps_receiver_connected":False},
                "inventory":{"items":supplies["n"],"below_minimum":supplies["low"] or 0},
                "pending_radio_messages":pending["n"],
                "messages_needing_manual_review":manual_review["n"], "timestamp":UTC()}

    def read_homeassistant(self):
        if not self.ha_url or not self.ha_token:
            return {"configured":False,"entities":[],"message":"Set BLACKBOX_HA_URL and BLACKBOX_HA_TOKEN to enable read-only access."}
        parsed = urllib.parse.urlsplit(self.ha_url)
        if (parsed.scheme not in ("http", "https") or not parsed.hostname or
            parsed.username or parsed.password or parsed.path not in ("", "/") or
            parsed.query or parsed.fragment or parsed.port == 0):
            raise ValueError("Invalid Home Assistant endpoint")
        # A host's apparent .local / .lan name can resolve (or rebind) to a public
        # address. Require an explicit private numeric address or 'localhost'.
        if parsed.hostname != "localhost":
            try:
                addr = ipaddress.ip_address(parsed.hostname)
            except ValueError:
                raise ValueError("Use a private IP address or localhost for Home Assistant") from None
            if not (addr.is_private or addr.is_loopback or addr.is_link_local):
                raise ValueError("Home Assistant host must be on a private local network")
        class RejectRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, request, fp, code, msg, headers, newurl):
                return None
        # Do not inherit HTTP_PROXY and never follow a redirect with the HA token.
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), RejectRedirect())
        url = self.ha_url.rstrip("/") + "/api/states"
        req = urllib.request.Request(url,headers={"Authorization":"Bearer " + self.ha_token})
        with opener.open(req,timeout=5) as response:
            raw = response.read(1_000_001)
        if len(raw) > 1_000_000:
            raise ValueError("Home Assistant response exceeds 1 MB limit")
        data = json.loads(raw)
        if not isinstance(data,list):
            raise ValueError("Home Assistant returned unexpected data")
        domains = ("sensor.","binary_sensor.","switch.","light.","climate.","person.","device_tracker.")
        entities=[]
        for x in data:
            if not isinstance(x,dict): continue
            entity_id=x.get("entity_id")
            if not isinstance(entity_id,str) or not entity_id.startswith(domains): continue
            attributes=x.get("attributes")
            if not isinstance(attributes,dict): attributes={}
            entities.append({"entity_id":entity_id,"state":x.get("state"),
                             "name":attributes.get("friendly_name",entity_id)})
            if len(entities)>=250: break
        return {"configured":True,"entities":entities,"read_only":True}

    def assist(self, question, use_model=False):
        question = bad_text(question,"Question",500)
        docs = self.store.search_knowledge(question,6)
        if not use_model:
            return {"mode":"offline-search","sources":[{"slug":x["slug"],"title":x["title"]} for x in docs],"results":docs,
                    "answer":"Search results from locally indexed reference files. No AI inference performed."}
        if not self.model:
            raise ValueError("Local Ollama model not configured; search works without it")
        if library.is_cloud_model({"name": self.model}):
            raise ValueError("BLACKBOX_OLLAMA_MODEL names an Ollama cloud model; only local models are used")
        num_predict = library.env_int("BLACKBOX_OLLAMA_NUM_PREDICT", 2048, 64, 32768)
        num_ctx = library.env_int("BLACKBOX_OLLAMA_NUM_CTX", 8192, 1024, 131072)
        timeout = library.env_int("BLACKBOX_OLLAMA_TIMEOUT", 600, 10, 7200)
        think = library.env_think("BLACKBOX_OLLAMA_THINK")
        context = '\n\n'.join(f'[{d["slug"]}] {d["body"][:1500]}' for d in docs[:4]) or "No matching local references."
        body = {"model":self.model,"stream":False,
                "prompt":"You are an offline reference assistant. Only cite the supplied references. "
                          "State uncertainties; never invent procedures or claim to be emergency services. "
                          "If not supported by references, say so.\n\nReferences:\n"+context+"\n\nQuestion: "+question,
                "options":{"temperature":0.2,"num_predict":num_predict,"num_ctx":num_ctx}}
        if think is not None:
            body["think"] = think    # only when configured: models without thinking reject the field
        payload = json.dumps(body).encode()
        req = urllib.request.Request(self.library.ollama.base+"/api/generate",data=payload,
                                     headers={"Content-Type":"application/json"})
        # A loopback target is not automatically proxy-safe; environment proxy
        # variables can forward the entire private prompt outside the machine.
        # Explicitly disable proxies AND redirects (which could leave loopback).
        class RejectRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, request, fp, code, msg, headers, newurl):
                return None
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}), RejectRedirect())
        with opener.open(req,timeout=timeout) as response:
            result=json.loads(response.read(4_000_000))
        if not isinstance(result,dict):
            raise ValueError("Unexpected reply from the local model")
        # Thinking models: Ollama returns the reasoning in "thinking"; older builds inline it as <think>...</think>.
        answer = THINK_BLOCK.sub("", str(result.get("response") or "")).strip()
        done = str(result.get("done_reason") or "")
        tokens = result.get("eval_count") if isinstance(result.get("eval_count"), int) else 0
        out = {"mode":"local-ollama","answer":answer[:8000],"model":self.model,"done_reason":done,"tokens":tokens,
               "sources":[{"slug":x["slug"],"title":x["title"]} for x in docs],
               "warning":"Model output is not verified emergency or medical guidance."}
        if not answer:
            out["incomplete"] = True
            out["answer"] = (f"No answer: the model used its whole output budget ({tokens} tokens) reasoning before it "
                             f"answered. Raise BLACKBOX_OLLAMA_NUM_PREDICT (now {num_predict}) or use a model without "
                             "a thinking phase." if done == "length" else "No answer: the model returned an empty response.")
        elif done == "length":
            out["incomplete"] = True
            out["answer"] = answer[:8000] + f"\n\n[Cut off at the output limit of {num_predict} tokens.]"
        return out


def handler_factory():
    class Handler(BaseHTTPRequestHandler):
        server_version = "Blackbox/" + VERSION
        def _send(self, code, data, ctype="application/json", filename=None):
            content = json.dumps(data,ensure_ascii=False,allow_nan=False).encode("utf-8") if ctype=="application/json" else data
            if isinstance(content,str): content=content.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type",ctype + ("; charset=utf-8" if ctype.startswith(("text/","application/json","application/javascript")) else ""))
            self.send_header("Content-Length",str(len(content)))
            self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Referrer-Policy","no-referrer")
            self.send_header("X-Frame-Options","DENY")
            self.send_header("X-Permitted-Cross-Domain-Policies","none")
            self.send_header("Content-Security-Policy","default-src 'self'; img-src 'self' data: blob:; style-src 'self'; script-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
            if filename: self.send_header("Content-Disposition",disposition("attachment",filename))
            self.end_headers()
            try:self.wfile.write(content)
            except (BrokenPipeError,ConnectionResetError): pass

        def _stream_headers(self, code, ctype, length=None, extra=None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            if length is not None: self.send_header("Content-Length", str(length))
            self.send_header("Cache-Control", "private, max-age=3600")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header("X-Permitted-Cross-Domain-Policies", "none")
            for key, value in (extra or {}).items(): self.send_header(key, value)
            self.end_headers()

        def _static_vendor(self, raw):
            """Bundled offline map libraries, fonts and sprites (same origin, so the CSP stays 'self')."""
            rel = urllib.parse.unquote(raw)
            if "\x00" in rel or "\\" in rel or any(part in ("..", ".") for part in rel.split("/")):
                return self._send(404, {"error": "Not found"})
            target = (ROOT / "map.js") if rel == "/map.js" else VENDOR.joinpath(*rel.split("/")[2:])
            ctype = VENDOR_TYPES.get(target.suffix.lower())
            try:
                inside = target.resolve().is_relative_to(VENDOR.resolve()) or target == ROOT / "map.js"
            except (OSError, ValueError):
                inside = False
            if not ctype or not inside:
                return self._send(404, {"error": "Not found"})
            if not target.is_file():
                # Glyph ranges that are not bundled (scripts other than Latin): an empty, valid glyph set,
                # so labels in those scripts are simply not drawn instead of failing the map.
                if GLYPH_RANGE.fullmatch(rel):
                    data = b""
                else:
                    return self._send(404, {"error": "Not found"})
            else:
                data = target.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype.startswith(("text/", "application/javascript", "application/json")) else ""))
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "public, max-age=86400")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.end_headers()
            try: self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError): pass

        def _library_content(self, raw_path):
            """Serve a cited source: a ZIM entry via the local kiwix-serve, or a tracked Vault file."""
            app = self.server.app
            m = LIBRARY_LINK.fullmatch(raw_path)
            if not m: return self._send(404, {"error": "Not found"})
            kind, exp, mac, rest = m.group(1), int(m.group(2)), m.group(3), m.group(4)
            rng = self.headers.get("Range", "")
            rng = rng if RANGE.fullmatch(rng.strip()) else None
            if kind == "c":
                book_raw, _, entry = rest.partition("/")
                book = urllib.parse.unquote(book_raw)
                if not re.fullmatch(r"[\w.()-]{1,200}", book) or not app.links.check("c:" + book, exp, mac):
                    return self._send(403, {"error": "Link expired or invalid; open the source again from BLACKBOX"})
                entry = library.clean_content_path(entry)
                if entry is None: return self._send(404, {"error": "Not found"})
                try: resp = app.library.kiwix.open(book, entry, rng)
                except library.ServiceError: return self._send(502, {"error": "Offline library (kiwix-serve) is not running"})
                with resp:
                    status = getattr(resp, "status", None) or resp.code
                    headers = resp.headers
                    if status in (301, 302, 303, 307, 308):
                        target = headers.get("Location", "")
                        prefix = "/content/" + urllib.parse.quote(book, safe="") + "/"
                        if target.startswith(prefix):
                            target = target[len(prefix):]
                        elif target.startswith(("/", "http:", "https:", "//")):
                            return self._send(404, {"error": "Not found"})
                        clean = library.clean_content_path(target.split("#")[0].split("?")[0])
                        if clean is None: return self._send(404, {"error": "Not found"})
                        self.send_response(302)
                        self.send_header("Location", app.links.book_url(book, clean))
                        self.send_header("Content-Length", "0")
                        self.send_header("Referrer-Policy", "no-referrer")
                        self.end_headers()
                        return
                    if status == 416:
                        self.send_response(416)
                        self.send_header("Content-Range", headers.get("Content-Range", "bytes */*").replace("\r", "").replace("\n", ""))
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                    if status not in (200, 206):
                        return self._send(404 if status in (400, 404) else 502, {"error": f"Source unavailable (HTTP {status})"})
                    ctype = headers.get("Content-Type", "application/octet-stream").strip()
                    if not SAFE_CTYPE.fullmatch(ctype): ctype = "application/octet-stream"
                    mode, extra = library.content_policy(ctype)
                    if mode == "attachment": ctype = "application/octet-stream"
                    if mode == "text": ctype = "text/plain; charset=utf-8"
                    extra = dict(extra)
                    for name in ("Content-Range", "Accept-Ranges", "ETag", "Last-Modified"):
                        if headers.get(name): extra[name] = headers[name].replace("\r", "").replace("\n", "")
                    if mode in ("attachment", "inline") and ctype.startswith(("application/pdf", "application/octet-stream")):
                        extra["Content-Disposition"] = disposition("inline" if mode == "inline" else "attachment",
                                                                   urllib.parse.unquote(entry.rsplit("/", 1)[-1]) or "source")
                    length = headers.get("Content-Length")
                    self._stream_headers(status, ctype, int(length) if length and length.isdigit() else None, extra)
                    try:
                        while True:
                            block = resp.read(65536)
                            if not block: break
                            self.wfile.write(block)
                    except (OSError, http.client.HTTPException): pass   # client gone or upstream cut short
                return
            rel = urllib.parse.unquote(rest)
            if not app.links.check("d:" + rel, exp, mac):
                return self._send(403, {"error": "Link expired or invalid; open the source again from BLACKBOX"})
            path = app.library.files.resolve(rel, ("docs/", "armory/", "maps/"))
            if not path: return self._send(404, {"error": "Not found"})
            size = path.stat().st_size
            ctype = library.FILE_TYPES.get(path.suffix.lower(), "application/octet-stream")
            mode, extra = library.content_policy(ctype)
            extra = dict(extra, **{"Accept-Ranges": "bytes"})
            if mode == "attachment": ctype = "application/octet-stream"
            if mode == "text": ctype = "text/plain"
            extra["Content-Disposition"] = disposition("attachment" if mode == "attachment" else "inline", path.name)
            start, end, code = 0, size - 1, 200
            if rng:
                a, b = RANGE.fullmatch(rng.strip()).groups()
                if a == "" and b == "": rng = None
                elif a == "": start, end = max(0, size - int(b)), size - 1
                else: start, end = int(a), min(int(b) if b else size - 1, size - 1)
                if rng and (start > end or start >= size):
                    self.send_response(416); self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0"); self.end_headers(); return
                if rng:
                    code = 206; extra["Content-Range"] = f"bytes {start}-{end}/{size}"
            self._stream_headers(code, ctype + ("; charset=utf-8" if ctype.startswith("text/") else ""), end - start + 1 if size else 0, extra)
            try:
                with open(path, "rb") as handle:
                    handle.seek(start)
                    remaining = end - start + 1 if size else 0
                    while remaining > 0:
                        block = handle.read(min(65536, remaining))
                        if not block: break
                        self.wfile.write(block); remaining -= len(block)
            except (BrokenPipeError, ConnectionResetError, OSError): pass

        def _json(self):
            try: n=int(self.headers.get("Content-Length", "0"))
            except ValueError: raise ValueError("Invalid content length") from None
            if not 0<n<=MAX_BODY:
                if MAX_BODY<n<=MAX_DRAIN:
                    # Read and discard the oversized body: closing with unread data makes Windows reset the
                    # connection, and the client would see a network error instead of this 400.
                    remaining=n
                    while remaining>0:
                        chunk=self.rfile.read(min(65536,remaining))
                        if not chunk:break
                        remaining-=len(chunk)
                else:
                    self.close_connection=True
                raise ValueError("JSON body required (maximum 64 KiB)")
            if self.headers.get("Content-Type", "").split(";")[0].strip().lower() != "application/json":
                raise ValueError("Content-Type must be application/json")
            self.raw_body=self.rfile.read(n)
            self.ingress_timer.cancel()
            try: data=json.loads(self.raw_body)
            except (UnicodeDecodeError,ValueError): raise ValueError("Invalid JSON") from None
            if not isinstance(data,dict): raise ValueError("JSON object required")
            return data

        def handle(self):
            def expire():
                try:
                    self.connection.shutdown(socket.SHUT_RDWR)
                except OSError:
                    return
            self.ingress_timer = threading.Timer(self.server.ingress_seconds, expire)
            self.ingress_timer.daemon = True
            self.ingress_timer.start()
            try:
                super().handle()
            finally:
                self.ingress_timer.cancel()

        def parse_request(self):
            if not super().parse_request():
                return False
            if self.server.tls and (self.command != "POST" or self.path != "/api/telemetry"):
                self._send(404, {"error":"Telemetry listener"})
                return False
            if self.command not in ("PATCH", "POST"):
                self.ingress_timer.cancel()
            return True

        def _require(self):
            expected = self.server.app.token
            value = self.headers.get("Authorization", "").removeprefix("Bearer ")
            if not expected or hmac.compare_digest(value.encode(),expected.encode()):
                return True
            self._send(401,{"error":"Access token required"})
            return False

        # ---- RECEIVER (RTL-SDR)
        def _sdr_get(self, path):
            rx=self.server.app.receiver
            if path=="/api/sdr/status":return self._send(200,rx.status())
            if path=="/api/sdr/presets":return self._send(200,sdr.presets())
            if path=="/api/sdr/scan":return self._send(200,rx.scan_view())
            if path=="/api/sdr/aircraft":return self._send(200,rx.aircraft_view())
            if path=="/api/sdr/sensors":return self._send(200,rx.sensors_view())
            if path=="/api/sdr/recordings":return self._send(200,{"recordings":rx.recordings()})
            if path=="/api/sdr/audio":return self._sdr_audio(rx)
            rec=re.fullmatch(r"/api/sdr/recordings/([^/]{1,120})",path)
            if rec:
                try:
                    target=rx.recording_path(urllib.parse.unquote(rec.group(1)))
                except sdr.SdrError as error:
                    return self._send(404,{"error":str(error)})
                size=target.stat().st_size
                self._stream_headers(200,"audio/wav",size,{"Content-Disposition":disposition("attachment",target.name)})
                try:
                    with open(target,"rb") as f:
                        shutil.copyfileobj(f,self.wfile,1<<16)
                except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError,socket.timeout):
                    pass
                return None
            return self._send(404,{"error":"Not found"})

        def _sdr_audio(self, rx):
            """Live 16-bit mono PCM (little-endian) while the receiver listens; ends when it stops or retunes."""
            try:
                q,rate=rx.subscribe()
            except sdr.SdrError as error:
                return self._send(409,{"error":str(error)})
            try:
                self.send_response(200)
                self.send_header("Content-Type","application/octet-stream")
                self.send_header("X-Sample-Rate",str(rate))
                self.send_header("Cache-Control","no-store")
                self.send_header("X-Content-Type-Options","nosniff")
                self.end_headers()
                self.close_connection=True
                while True:
                    try:
                        chunk=q.get(timeout=5)
                    except queue.Empty:
                        continue
                    if chunk is None:
                        break
                    self.wfile.write(chunk)
            except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError,socket.timeout,OSError):
                pass
            finally:
                rx.unsubscribe(q)
            return None

        def _sdr_post(self, path, x):
            rx=self.server.app.receiver
            def number(name, lo, hi, *, required=True, cast=float):
                v=x.get(name)
                if v is None or v=="":
                    if required:raise ValueError(f"{name} is required")
                    return None
                if isinstance(v,bool) or not isinstance(v,(int,float,str)):raise ValueError(f"{name} must be a number")
                try:v=cast(float(v))
                except (TypeError,ValueError):raise ValueError(f"{name} must be a number") from None
                if not (lo<=v<=hi) or (isinstance(v,float) and not math.isfinite(v)):raise ValueError(f"{name} is out of range")
                return v
            if path=="/api/sdr/check":return self._send(200,rx.status(check=True))
            if path=="/api/sdr/stop":
                rx.stop();return self._send(200,rx.status())
            if path=="/api/sdr/listen":
                gain=x.get("gain")
                if gain not in (None,"auto"):gain=number("gain",0,60)
                detail=rx.listen(int(round(number("mhz",0.1,1766)*1e6)),str(x.get("mode") or "nfm"),
                                 squelch=number("squelch",0,1000,required=False,cast=int),gain=gain,
                                 ppm=number("ppm",-200,200,required=False,cast=int))
                return self._send(200,detail)
            if path=="/api/sdr/record":
                on=x.get("on")
                if type(on) is not bool:raise ValueError("on must be true or false")
                return self._send(200,{"recording":rx.record(on)})
            if path=="/api/sdr/scan":
                band=str(x.get("band") or "")
                if band:return self._send(202,rx.scan(band))
                start=number("start_mhz",0.1,1766);stop=number("stop_mhz",0.1,1766)
                step=number("step_khz",1,1000,required=False)
                return self._send(202,rx.scan("",int(start*1e6),int(stop*1e6),int(step*1e3) if step else None))
            if path=="/api/sdr/aircraft":
                lat=number("lat",-90,90,required=False);lon=number("lon",-180,180,required=False)
                return self._send(202,rx.track_aircraft((lat,lon) if lat is not None and lon is not None else None))
            if path=="/api/sdr/sensors":return self._send(202,rx.listen_sensors())
            if path=="/api/sdr/favourites":
                return self._send(201,{"favourites":rx.add_favourite(x.get("name"),int(round(number("mhz",0.1,1766)*1e6)),str(x.get("mode") or ""))})
            return self._send(404,{"error":"Not found"})

        def do_GET(self):
            p=urllib.parse.urlsplit(self.path)
            path=p.path
            if path in ("/","/index.html","/app.js","/style.css","/manifest.webmanifest","/icon.svg"):
                name="index.html" if path=="/" else path[1:]
                target=ROOT/name
                if not target.is_file():return self._send(404,{"error":"Not found"})
                typ={".html":"text/html",".js":"application/javascript",".css":"text/css",".webmanifest":"application/manifest+json",".svg":"image/svg+xml"}.get(target.suffix,"application/octet-stream")
                return self._send(200,target.read_bytes(),typ)
            if path=="/api/health":return self._send(200,{"ok":True,"version":VERSION})
            if path.startswith("/vendor/") or path=="/map.js": return self._static_vendor(path)
            if path.startswith("/armory/previews/"):
                name=path.rsplit("/",1)[-1]
                target=armory.PREVIEWS/name
                if not armory.PREVIEW_NAME.match(name) or not target.is_file():return self._send(404,{"error":"Not found"})
                data=target.read_bytes()
                self._stream_headers(200,"image/png",len(data))
                try:self.wfile.write(data)
                except (BrokenPipeError,ConnectionResetError):pass
                return None
            if path.startswith("/library/"): return self._library_content(p.path)
            if not path.startswith("/api/"): return self._send(404,{"error":"Not found"})
            if not self._require(): return
            app=self.server.app
            db=app.store
            try:
                if path=="/api/status":return self._send(200,app.status())
                tile_match=re.fullmatch(r"/api/tiles/(\d+)/(\d+)/(\d+)\.(?:png|jpg|webp)",path)
                if tile_match:
                    tile=app.read_tile(*(int(t) for t in tile_match.groups()))
                    return self._send(200,tile[0],tile[1]) if tile else self._send(404,{"error":"Tile not in offline map"})
                if path=="/api/checklist":return self._send(200,db.query("SELECT id,title,checked,checked_at FROM checklist ORDER BY id"))
                if path=="/api/supplies":return self._send(200,db.query("SELECT * FROM supplies ORDER BY name COLLATE NOCASE,id"))
                if path=="/api/notes":return self._send(200,db.query("SELECT * FROM notes ORDER BY id DESC LIMIT 500"))
                if path=="/api/messages":return self._send(200,db.query("SELECT * FROM messages ORDER BY id DESC LIMIT 500"))
                if path=="/api/knowledge":return self._send(200,db.query("SELECT slug,title,substr(body,1,300) AS summary FROM knowledge ORDER BY title"))
                if path=="/api/knowledge/search":
                    q=urllib.parse.parse_qs(p.query).get("q",[""])[0]
                    return self._send(200,db.search_knowledge(q) if q.strip() else [])
                if path.startswith("/api/knowledge/"):
                    slug=path.split("/")[-1]
                    doc=db.one("SELECT slug,title,body FROM knowledge WHERE slug=?",(slug,))
                    return self._send(200,doc) if doc else self._send(404,{"error":"Not found"})
                if path=="/api/waypoints":return self._send(200,db.query("SELECT * FROM waypoints ORDER BY id DESC"))
                if path=="/api/waypoints.geojson":return self._send(200,build_geojson(db.query("SELECT * FROM waypoints ORDER BY id")))
                if path=="/api/waypoints.gpx":return self._send(200,build_gpx(db.query("SELECT * FROM waypoints ORDER BY id")),"application/gpx+xml","blackbox-waypoints.gpx")
                if path=="/api/telemetry":
                    result=db.latest_nodes()
                    return self._send(200,[{"node_id":x["node_id"],"captured":x["captured"],"values":json.loads(x["values_json"])} for x in result])
                if path=="/api/events":return self._send(200,db.query("SELECT * FROM events ORDER BY id DESC LIMIT 200"))
                if path=="/api/homeassistant":return self._send(200,app.read_homeassistant())
                if path=="/api/library/status":return self._send(200,app.library_status())
                if path=="/api/armory":return self._send(200,app.armory_catalog())
                if path=="/api/armory/build":return self._send(200,app.armory_build_state())
                if path=="/api/guides":return self._send(200,app.guides.topics())
                topic=re.fullmatch(r"/api/guides/([a-z-]{2,30})",path)
                if topic:
                    try:
                        return self._send(200,app.guides.topic(topic.group(1)))
                    except KeyError:
                        return self._send(404,{"error":"No such topic"})
                if path=="/api/documents":
                    qs=urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
                    def one(name,default=""):
                        return (qs.get(name) or [default])[0][:200]
                    try:
                        offset=int(one("offset","0") or 0)
                    except ValueError:
                        raise ValueError("offset must be a number")
                    return self._send(200,app.guides.documents(one("q"),one("source"),offset,50))
                job=re.fullmatch(r"/api/ask/jobs/([A-Za-z0-9_-]{8,24})",path)
                if job:
                    view=app.answers.get(job.group(1))
                    return self._send(200,view) if view else self._send(404,{"error":"Answer not found (it may have expired)"})
                if path.startswith("/api/sdr/"):return self._sdr_get(path)
                if path=="/api/maps":return self._send(200,app.maps_catalog())
                if path=="/api/places":return self._send(200,app.place_query(p.query))
                if path=="/api/places/status":return self._send(200,dict(app.places.ensure(),essentials=places.ESSENTIAL_LABELS))
                if path=="/api/library/search":
                    q=urllib.parse.parse_qs(p.query).get("q",[""])[0]
                    return self._send(200,app.library_search(q))
                if path=="/api/field-report":
                    return self._send(200,field_report(db,app.status()),"text/html","blackbox-field-report.html")
                if path=="/api/backup":
                    with tempfile.TemporaryDirectory() as tmp:
                        bak=db.backup(Path(tmp)/"blackbox.sqlite3")
                        return self._send(200,bak.read_bytes(),"application/octet-stream","blackbox-backup.sqlite3")
                return self._send(404,{"error":"Not found"})
            except ValueError as error:
                return self._send(400,{"error":str(error)[:250]})
            except (urllib.error.URLError,TimeoutError,library.ServiceError) as error:
                return self._send(502,{"error":str(error)[:250]})
            except PermissionError:
                return self._send(401,{"error":"Telemetry authentication failed"})
            except library.Busy as error:
                return self._send(503,{"error":str(error)})
            except sqlite3.DatabaseError:
                return self._send(500,{"error":"Database error"})
            except Exception as error:  # never drop the connection without an answer
                print("BLACKBOX internal error:", repr(error)[:300], file=sys.stderr, flush=True)
                return self._send(500,{"error":"Internal error"})

        def do_POST(self):
            path=urllib.parse.urlsplit(self.path).path
            is_node=path=="/api/telemetry"
            if is_node:
                if not isinstance(self.connection, ssl.SSLSocket) or not self.server.app.node_registry:
                    return self._send(401,{"error":"Signed telemetry requires the TLS node listener"})
            elif not self._require():
                return
            app=self.server.app
            db=app.store
            try:
                x=self._json()
                if path=="/api/power/estimate":return self._send(200,estimate_power(x))
                if path=="/api/supplies":
                    s=validate_supply(x)
                    _,_=db.execute("INSERT INTO supplies(name,quantity,unit,minimum,expiry,notes) VALUES(?,?,?,?,?,?)",
                        (s["name"],s["quantity"],s.get("unit","units"),s.get("minimum",0),s.get("expiry",""),s.get("notes","")))
                    db.event("inventory","Supply added: "+s["name"])
                    return self._send(201,{"ok":True})
                if path=="/api/notes":
                    title=bad_text(x.get("title"),"Title",120)
                    body=bad_text(x.get("body"),"Body",12000)
                    db.execute("INSERT INTO notes(title,body) VALUES(?,?)",(title,body))
                    return self._send(201,{"ok":True})
                if path=="/api/messages":
                    dest=bad_text(x.get("recipient"),"Recipient",15)
                    if not SAFE_RECIPIENT.fullmatch(dest):raise ValueError("Recipient must be broadcast or ! followed by eight hex digits")
                    body=bad_text(x.get("body"),"Message",200)
                    if len(body.encode("utf-8"))>180:raise ValueError("Message exceeds conservative 180-byte LoRa limit")
                    i,_=db.execute("INSERT INTO messages(direction,sender,recipient,body,status) VALUES(?,?,?,?,?)",
                                   ("outgoing","BLACKBOX",dest,body,"local-only"))
                    return self._send(201,{"id":i,"status":"local-only","transmitted":False})
                if path.startswith("/api/messages/") and path.endswith("/release"):
                    item_id=int(path.split("/")[3])
                    if not app.radio_enabled:raise ValueError("Enable radio bridge before releasing messages")
                    if app.radio_state!="serial-connected-not-range-tested":
                        raise ValueError("Radio serial link must be connected before release")
                    _,updated=db.execute("UPDATE messages SET status='queued-for-radio',error='',released_at=? WHERE id=? AND direction='outgoing' AND status IN ('local-only','failed','failed-transmission-uncertain','requires-manual-review','release-expired')",(UTC(),item_id))
                    return self._send(200,{"queued_for_radio":bool(updated)})
                if path=="/api/waypoints":
                    name=bad_text(x.get("name"),"Name",120)
                    lat=safe_number(x.get("latitude"),"Latitude",-90,90)
                    lon=safe_number(x.get("longitude"),"Longitude",-180,180)
                    cat=bad_text(x.get("category","location"),"Category",40)
                    notes=bad_text(x.get("notes", ""),"Notes",1000,allow_empty=True)
                    db.execute("INSERT INTO waypoints(name,latitude,longitude,category,notes) VALUES(?,?,?,?,?)",(name,lat,lon,cat,notes))
                    return self._send(201,{"ok":True})
                if path=="/api/telemetry":
                    node=x.get("node_id")
                    node_identity.verify(app.node_registry,node,self.headers.get("X-Node-Signature",""),self.raw_body)
                    if not re.fullmatch(r"[A-Za-z0-9_-]+",node):raise ValueError("Node ID contains invalid characters")
                    values=x.get("values")
                    if not isinstance(values,dict) or not values or len(values)>24:raise ValueError("values must be a small object")
                    checked={}
                    for key,val in values.items():
                        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,39}",key):raise ValueError("Invalid metric name")
                        checked[key]=safe_number(val,key,-1e12,1e12)
                    node_identity.record(db,node,x.get("seq"),UTC(),json.dumps(checked))
                    return self._send(201,{"ok":True,"node_id":node})
                if path=="/api/assistant":
                    use_model=x.get("use_model",False)
                    if type(use_model) is not bool:raise ValueError("use_model must be boolean")
                    return self._send(200,app.assist(x.get("question"),use_model))
                if path=="/api/armory/preview":
                    try:
                        png,report=app.armory_preview(x)
                    except armory.ToolMissing as error:
                        return self._send(503,{"error":str(error)})
                    except armory.ArmoryError as error:
                        return self._send(400,{"error":str(error)[:300]})
                    self.send_response(200)
                    self.send_header("Content-Type","image/png")
                    self.send_header("Content-Length",str(len(png)))
                    self.send_header("Cache-Control","no-store")
                    self.send_header("X-Content-Type-Options","nosniff")
                    self.send_header("X-Part-Size",json.dumps({"bbox_mm":report["bbox_mm"],"volume_cm3":round(report["volume_mm3"]/1000,1),
                                                              "fits":{k:armory.fits(report,v) for k,v in armory.load_printers().items()}}))
                    self.end_headers()
                    try:self.wfile.write(png)
                    except (BrokenPipeError,ConnectionResetError):pass
                    return None
                if path=="/api/armory/render":
                    try:
                        body,filename,ctype,report=app.armory_render(x)
                    except armory.ToolMissing as error:
                        return self._send(503,{"error":str(error)})
                    except armory.ArmoryError as error:
                        return self._send(400,{"error":str(error)[:300]})
                    db.event("armory","Custom part built: "+filename)
                    return self._send(200,body,ctype,filename)
                if path.startswith("/api/sdr/"):return self._sdr_post(path,x)
                if path=="/api/ask/jobs":
                    model=x.get("model")
                    if model is not None and type(model) is not str:raise ValueError("model must be a model name")
                    return self._send(202,app.start_answer(x.get("question"),model or None))
                if path=="/api/armory/build":
                    try:
                        return self._send(202,app.armory_build_start())
                    except armory.ToolMissing as error:
                        return self._send(503,{"error":str(error)})
                    except library.Busy as error:
                        return self._send(409,{"error":str(error)})
                    except ValueError as error:
                        return self._send(409,{"error":str(error)})
                if path=="/api/ask":
                    use_model=x.get("use_model",True)
                    if type(use_model) is not bool:raise ValueError("use_model must be boolean")
                    model=x.get("model")
                    if model is not None and type(model) is not str:raise ValueError("model must be a model name")
                    return self._send(200,app.ask(x.get("question"),use_model,model or None))
                return self._send(404,{"error":"Not found"})
            except PermissionError:
                return self._send(401,{"error":"Telemetry authentication failed"})
            except library.Busy as error:
                return self._send(503,{"error":str(error)})
            except library.ServiceError as error:
                return self._send(502,{"error":str(error)[:250]})
            except (TypeError,ValueError) as error:
                return self._send(400,{"error":str(error)[:250]})
            except (urllib.error.URLError,TimeoutError,socket.timeout) as error:
                return self._send(502,{"error":"Local model unreachable or too slow: "+str(error)[:150]})
            except sqlite3.DatabaseError:
                return self._send(500,{"error":"Database error"})
            except Exception as error:  # never drop the connection without an answer
                print("BLACKBOX internal error:", repr(error)[:300], file=sys.stderr, flush=True)
                return self._send(500,{"error":"Internal error"})

        def do_PATCH(self):
            path=urllib.parse.urlsplit(self.path).path
            if not self._require():return
            if path=="/api/sdr/settings":
                try:return self._send(200,self.server.app.receiver.update_settings(self._json()))
                except (ValueError,TypeError) as error:return self._send(400,{"error":str(error)[:250]})
            check=re.fullmatch(r"/api/checklist/(\d+)",path)
            if check:
                try:
                    obj=self._json()
                    if type(obj.get("checked")) is not bool:raise ValueError("checked must be boolean")
                    value=int(obj["checked"])
                    _,count=self.server.app.store.execute(
                        "UPDATE checklist SET checked=?,checked_at=? WHERE id=?",
                        (value,UTC() if value else "",int(check.group(1))))
                    if not count:return self._send(404,{"error":"Not found"})
                    return self._send(200,{"updated":True})
                except (ValueError,TypeError) as error:return self._send(400,{"error":str(error)})
            m=re.fullmatch(r"/api/supplies/(\d+)",path)
            if not m:return self._send(404,{"error":"Not found"})
            try:
                obj=validate_supply(self._json(),True)
                if not obj:raise ValueError("No fields to update")
                sql="UPDATE supplies SET "+", ".join(k+"=?" for k in obj)+" WHERE id=?"
                _,count=self.server.app.store.execute(sql,tuple(obj.values())+(int(m.group(1)),))
                if not count:return self._send(404,{"error":"Not found"})
                return self._send(200,{"updated":True})
            except (ValueError,TypeError) as error:return self._send(400,{"error":str(error)})

        def do_DELETE(self):
            if not self._require():return
            job=re.fullmatch(r"/api/ask/jobs/([A-Za-z0-9_-]{8,24})",urllib.parse.urlsplit(self.path).path)
            if job:
                view=self.server.app.answers.cancel(job.group(1))
                return self._send(200,view) if view else self._send(404,{"error":"Answer not found (it may have expired)"})
            path=urllib.parse.urlsplit(self.path).path
            rec=re.fullmatch(r"/api/sdr/recordings/([^/]{1,120})",path)
            fav=re.fullmatch(r"/api/sdr/favourites/(\d{1,3})",path)
            try:
                if rec:
                    self.server.app.receiver.delete_recording(urllib.parse.unquote(rec.group(1)))
                    return self._send(200,{"deleted":True})
                if fav:
                    return self._send(200,{"favourites":self.server.app.receiver.remove_favourite(int(fav.group(1)))})
            except sdr.SdrError as error:
                return self._send(404 if "No such" in str(error) else 409,{"error":str(error)})
            m=re.fullmatch(r"/api/(supplies|notes|messages|waypoints)/(\d+)",path)
            if not m:return self._send(404,{"error":"Not found"})
            table, ident=m.groups()
            _,count=self.server.app.store.execute("DELETE FROM "+table+" WHERE id=?",(int(ident),))
            return self._send(200,{"deleted":bool(count)})

        def log_message(self, fmt, *args):
            # Omit raw URLs and bearer token to reduce sensitive log leakage.
            if os.environ.get("BLACKBOX_DEBUG")=="1": super().log_message(fmt,*args)
    return Handler


def catalogue_maps():
    """Offline maps the Forge catalogue can put in a Vault (for the empty map page), smallest first."""
    try:
        catalog = json.loads((ROOT / "forge" / "catalog.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    items, profiles = catalog.get("items") or {}, catalog.get("profiles") or {}
    out = []
    for item_id, item in items.items():
        if not isinstance(item, dict) or item.get("kind") != "pmtiles":
            continue
        profile = next((name for name, prof in profiles.items() if item_id in (prof.get("items") or [])), "")
        if profile:
            out.append({"id": item_id, "title": str(item.get("title", item_id)), "approx_gb": item.get("approx_gb"),
                        "profile": profile})
    return sorted(out, key=lambda m: float(m.get("approx_gb") or 0))


def server_tls(cert, key):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(cert, key)
    return context


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    ingress_seconds = 15

    def __init__(self,addr,app,*,tls=None):
        self.app = app
        self.tls = tls
        self.capacity = threading.BoundedSemaphore(24)
        super().__init__(addr,handler_factory())

    def get_request(self):
        sock, address = super().get_request()
        sock.settimeout(self.ingress_seconds)
        if self.tls:
            sock = self.tls.wrap_socket(sock,server_side=True,do_handshake_on_connect=False)
        return sock, address

    def process_request(self,request,address):
        if not self.capacity.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request,address)
        except BaseException:
            self.capacity.release()
            raise

    def process_request_thread(self,request,address):
        try:
            super().process_request_thread(request,address)
        finally:
            self.capacity.release()


@contextmanager
def radio_ownership(path):
    """Hold an advisory cross-process lock for the entire radio-server life.

    Jetson/Linux uses flock; Windows uses an msvcrt byte-range lock. A radio-enabled server refuses
    startup if another process already holds this lock. Other commands never take it.
    """
    lock_path=Path(str(path)+".radio.lock")
    if os.name == "posix":
        import fcntl
        fd=os.open(lock_path,os.O_CREAT|os.O_RDWR,0o600)
        try:
            os.fchmod(fd,0o600)
            try:
                fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:
                raise OSError("Radio bridge already owned by another server") from None
            try:
                yield
            finally:
                fcntl.flock(fd,fcntl.LOCK_UN)
        finally:
            os.close(fd)
    elif os.name == "nt":
        import msvcrt
        fd=os.open(lock_path,os.O_CREAT|os.O_RDWR)
        try:
            try:
                msvcrt.locking(fd,msvcrt.LK_NBLCK,1)
            except OSError:
                raise OSError("Radio bridge already owned by another server") from None
            try:
                yield
            finally:
                os.lseek(fd,0,os.SEEK_SET)
                try:
                    msvcrt.locking(fd,msvcrt.LK_UNLCK,1)
                except OSError:
                    pass
        finally:
            os.close(fd)
    else:
        raise OSError("Radio bridge ownership lock needs flock (Linux) or msvcrt (Windows)")


def serve(app,host="127.0.0.1",port=8765):
    if host not in ("127.0.0.1","::1","localhost") and (not app.token or len(app.token)<24):
        raise ValueError("LAN mode requires BLACKBOX_TOKEN of at least 24 characters")
    # No recovery work happens when utility commands construct Blackbox.
    # Acquiring an exclusive radio lock before recovering queued sends avoids
    # multiple concurrent servers fighting over the same serial/outbox state.
    from contextlib import nullcontext
    guard=radio_ownership(app.store.path) if app.radio_enabled else nullcontext()
    with guard:
        server=Server((host,port),app)
        node_listener = None
        try:
            if app.node_registry:
                from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
                if not Path(app.node_registry).is_file():
                    raise ValueError("Node registry is missing")
                cert = os.environ.get("BLACKBOX_NODE_TLS_CERT")
                key = os.environ.get("BLACKBOX_NODE_TLS_KEY")
                if not cert or not key:
                    raise ValueError("Node telemetry requires a TLS certificate and key")
                address = (os.environ.get("BLACKBOX_NODE_HOST","127.0.0.1"),int(os.environ.get("BLACKBOX_NODE_PORT","8766")))
                node_listener = Server(address,app,tls=server_tls(cert,key))
                threading.Thread(target=node_listener.serve_forever,daemon=True).start()
            if app.radio_enabled:
                app.store.recover_radio_outbox()
                from radio_bridge import RadioWorker
                app.worker=RadioWorker(app)
                app.worker.start()
            app.places.ensure()      # builds the offline place index in the background when the maps changed
            print(f"BLACKBOX {VERSION} listening at http://{host}:{server.server_address[1]}",flush=True)
            server.serve_forever()
        finally:
            if node_listener:
                node_listener.shutdown()
                node_listener.server_close()
            server.server_close()
            app.places.close()
            app.receiver.close()
            if app.worker:
                app.worker.stop()
                app.worker.join()


def main(argv=None):
    argv=list(sys.argv[1:] if argv is None else argv)
    app=Blackbox()
    if argv and argv[0]=="reindex":
        app.store.index_knowledge();print("Offline knowledge indexed");return 0
    if argv and argv[0]=="backup":
        if len(argv)!=2:print("Usage: python3 app.py backup /safe/path/backup.sqlite3",file=sys.stderr);return 2
        print(app.store.backup(argv[1]));return 0
    if argv and argv[0]=="check":
        print(json.dumps(app.status(),indent=2));return 0
    if argv:
        print("Usage: python3 app.py [check|reindex|backup FILE]",file=sys.stderr);return 2
    try:serve(app,os.environ.get("BLACKBOX_HOST","127.0.0.1"),int(os.environ.get("BLACKBOX_PORT","8765")))
    except (ValueError,OSError) as error:
        print("Startup blocked:",error,file=sys.stderr);return 1
    return 0

if __name__=="__main__":sys.exit(main())
