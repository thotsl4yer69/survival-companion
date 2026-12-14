"""Ed25519 field-node enrollment and authenticated telemetry storage."""
import re
import sqlite3
from contextlib import closing
from pathlib import Path

DOMAIN = b"BLACKBOX/telemetry/v1\x00"
NODE = re.compile(r"[A-Za-z0-9_-]{1,64}",re.ASCII)


def enroll(registry, node, public_key):
    if not NODE.fullmatch(node) or len(public_key) != 32:
        raise ValueError("Invalid node identity")
    with closing(sqlite3.connect(registry)) as db, db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS nodes(node TEXT PRIMARY KEY, pub BLOB UNIQUE NOT NULL);
            CREATE TRIGGER IF NOT EXISTS no_replace BEFORE UPDATE ON nodes
              BEGIN SELECT RAISE(ABORT,'registry is append-only'); END;
            CREATE TRIGGER IF NOT EXISTS no_delete BEFORE DELETE ON nodes
              BEGIN SELECT RAISE(ABORT,'registry is append-only'); END;
        """)
        try:
            db.execute("INSERT INTO nodes VALUES(?,?)",(node,public_key))
        except sqlite3.IntegrityError as exc:
            raise ValueError("Node ID or key already enrolled") from exc


def verify(registry, node, signature, body):
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    if not isinstance(node,str) or not NODE.fullmatch(node) or not re.fullmatch(r"[0-9a-fA-F]{128}",signature):
        raise PermissionError("Invalid signed telemetry")
    with closing(sqlite3.connect(Path(registry).resolve().as_uri()+"?mode=ro",uri=True)) as db:
        record = db.execute("SELECT pub FROM nodes WHERE node=?",(node,)).fetchone()
    if not record:
        raise PermissionError("Unknown node")
    try:
        Ed25519PublicKey.from_public_bytes(record[0]).verify(bytes.fromhex(signature),DOMAIN+body)
    except InvalidSignature:
        raise PermissionError("Invalid node signature") from None


def record(store, node, sequence, captured, values_json):
    if type(sequence) is not int or not 0 < sequence < 2**63:
        raise ValueError("Invalid telemetry sequence")
    with store.lock, store.connect() as db:
        update = db.execute("""INSERT INTO node_sequences(node,seq) VALUES(?,?)
            ON CONFLICT(node) DO UPDATE SET seq=excluded.seq WHERE seq < excluded.seq""",(node,sequence))
        if not update.rowcount:
            raise PermissionError("Telemetry sequence was already processed")
        db.execute("INSERT INTO telemetry(node_id,captured,values_json) VALUES(?,?,?)",(node,captured,values_json))
        db.execute("DELETE FROM telemetry WHERE id NOT IN (SELECT id FROM telemetry ORDER BY id DESC LIMIT 10000)")

