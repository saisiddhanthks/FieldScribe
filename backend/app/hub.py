"""
Where ambulance records go when there is signal: the hospital hub.

Three kinds of hub, same behaviour:
  http        a FieldScribe hospital hub (hub_server.py) on another computer, e.g. the ED desk.
              FIELDSCRIBE_HUB_URL=http://192.168.1.20:8100  and the same FIELDSCRIBE_HUB_TOKEN on both sides.
  postgresql  a PostgreSQL server.  FIELDSCRIBE_HUB_URL=postgresql://user:pass@host:5432/fieldscribe_hub
  local       nothing configured: a separate hub file on this laptop (demo). The app says so plainly.

What travels: every signed event once (keyed by a unique id, so a dropped connection never duplicates anything), plus
the newest full copy of each patient's record. The hub answers with the SHA-256 of what it stored; an item is only marked
synced when that receipt matches. Hospital edits (a new destination) come back the same way.
HTTP bodies are sealed with AES-256-GCM using a key derived from the shared token, so they are unreadable on the Wi-Fi.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

from . import db

try:
    import psycopg
    from psycopg.types.json import Jsonb
except Exception:  # pragma: no cover
    psycopg = None

LOCAL_NAME = "hospital_hub.db"


class HubError(Exception):
    pass


def url() -> str | None:
    return (os.environ.get("FIELDSCRIBE_HUB_URL") or "").strip() or None


def masked(u: str | None) -> str | None:
    return re.sub(r"//([^:@/]+):[^@]*@", r"//\1:***@", u) if u else None


def engine() -> str:
    u = url() or ""
    if u.startswith(("http://", "https://")):
        return "http"
    if u.startswith("postgres"):
        return "postgresql"
    return "local"


def canon(payload) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def receipt(payload) -> str:
    return hashlib.sha256(canon(payload).encode()).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# --------------------------------------------------------------------------- sealed HTTP bodies

def _key(token: str) -> bytes:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=b"fieldscribe-hub-v1", info=b"body").derive(token.encode())


def seal(obj, token: str) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    n = secrets.token_bytes(12)
    return base64.b64encode(n + AESGCM(_key(token)).encrypt(n, json.dumps(obj, default=str).encode(), b"fs"))


def unseal(raw: bytes, token: str):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    try:
        b = base64.b64decode(raw)
        return json.loads(AESGCM(_key(token)).decrypt(b[:12], b[12:], b"fs"))
    except Exception:
        raise HubError("the hub token does not match")


# --------------------------------------------------------------------------- stores

class FileHub:
    """SQLite store (encrypted like the device database when SQLCipher is installed). Used by the local demo hub and by
    hub_server.py on the hospital's computer."""
    SCHEMA = """
    CREATE TABLE IF NOT EXISTS hub_events (uid TEXT PRIMARY KEY, device TEXT, kind TEXT, incident_id TEXT, payload TEXT, created_at TEXT, received_at TEXT);
    CREATE TABLE IF NOT EXISTS hub_patients (incident_id TEXT PRIMARY KEY, version INTEGER, snapshot TEXT, device TEXT, received_at TEXT);
    CREATE TABLE IF NOT EXISTS hub_edits (id INTEGER PRIMARY KEY AUTOINCREMENT, incident_id TEXT, field TEXT, value TEXT, by_name TEXT, at TEXT);
    CREATE INDEX IF NOT EXISTS ix_hub_ev_inc ON hub_events(incident_id);
    """

    def __init__(self, path: Path):
        try:
            cipher = db._sqlcipher if db.encryption_wanted() else None
            self.c = (cipher or sqlite3).connect(str(path), check_same_thread=False, isolation_level=None, timeout=10)
            if cipher:
                self.c.execute(f"PRAGMA key = \"x'{db._db_key()}'\"")
            self.c.row_factory = (cipher or sqlite3).Row
            self.c.execute("PRAGMA journal_mode=WAL")
            self.c.executescript(self.SCHEMA)
        except Exception as e:
            raise HubError(f"hub file cannot be opened: {e}")
        self.lock = threading.RLock()

    def push(self, device: str, events: list[dict], patients: list[dict]) -> dict:
        t, out = _now(), {}
        with self.lock:
            self.c.execute("BEGIN IMMEDIATE")
            try:
                for e in events:
                    self.c.execute("INSERT OR IGNORE INTO hub_events VALUES(?,?,?,?,?,?,?)",
                                   (e["uid"], device, e["kind"], e["incident_id"], canon(e["payload"]), e.get("created_at"), t))
                    row = self.c.execute("SELECT payload FROM hub_events WHERE uid=?", (e["uid"],)).fetchone()
                    out[e["uid"]] = hashlib.sha256(row["payload"].encode()).hexdigest()
                for p in patients:
                    self.c.execute("INSERT INTO hub_patients VALUES(?,?,?,?,?) ON CONFLICT(incident_id) DO UPDATE SET version=excluded.version, "
                                   "snapshot=excluded.snapshot, device=excluded.device, received_at=excluded.received_at "
                                   "WHERE excluded.version >= hub_patients.version", (p["incident_id"], p["version"], canon(p["snapshot"]), device, t))
                self.c.execute("COMMIT")
            except Exception:
                self.c.execute("ROLLBACK")
                raise
        return out

    def edits(self, since: int) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.c.execute("SELECT * FROM hub_edits WHERE id>? ORDER BY id LIMIT 500", (since,)).fetchall()]

    def add_edit(self, iid: str, field: str, value: str, by: str) -> int:
        with self.lock:
            return self.c.execute("INSERT INTO hub_edits(incident_id,field,value,by_name,at) VALUES(?,?,?,?,?)", (iid, field, value, by, _now())).lastrowid

    def patients(self) -> list[dict]:
        with self.lock:
            rows = self.c.execute("SELECT * FROM hub_patients ORDER BY received_at DESC LIMIT 500").fetchall()
        return [{**dict(r), "snapshot": json.loads(r["snapshot"])} for r in rows]

    def last_edit_id(self) -> int:
        with self.lock:
            return self.c.execute("SELECT COALESCE(MAX(id),0) FROM hub_edits").fetchone()[0]

    def counts(self) -> dict:
        with self.lock:
            return {"incidents": self.c.execute("SELECT COUNT(*) FROM hub_patients").fetchone()[0],
                    "items": self.c.execute("SELECT COUNT(*) FROM hub_events").fetchone()[0]}

    def close(self):
        self.c.close()


PG_SCHEMA = """
CREATE TABLE IF NOT EXISTS hub_events (uid TEXT PRIMARY KEY, device TEXT, kind TEXT, incident_id TEXT, payload JSONB, sha256 TEXT, created_at TEXT, received_at TIMESTAMPTZ DEFAULT now());
CREATE TABLE IF NOT EXISTS hub_patients (incident_id TEXT PRIMARY KEY, version INTEGER, snapshot JSONB, device TEXT, received_at TIMESTAMPTZ DEFAULT now());
CREATE TABLE IF NOT EXISTS hub_edits (id BIGSERIAL PRIMARY KEY, incident_id TEXT, field TEXT, value TEXT, by_name TEXT, at TEXT);
CREATE INDEX IF NOT EXISTS ix_hub_ev_inc ON hub_events(incident_id);
"""


class PgHub:
    def __init__(self):
        if psycopg is None:
            raise HubError("PostgreSQL driver missing: pip install -r backend/requirements-hub.txt")
        try:
            self.c = psycopg.connect(url(), connect_timeout=4, autocommit=True)
            self.c.execute(PG_SCHEMA)
        except Exception as e:
            raise HubError(str(e).splitlines()[0][:200])

    def push(self, device, events, patients):
        out = {}
        with self.c.transaction():
            for e in events:
                self.c.execute("INSERT INTO hub_events(uid,device,kind,incident_id,payload,sha256,created_at) VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                               (e["uid"], device, e["kind"], e["incident_id"], Jsonb(e["payload"]), receipt(e["payload"]), e.get("created_at")))
                out[e["uid"]] = self.c.execute("SELECT sha256 FROM hub_events WHERE uid=%s", (e["uid"],)).fetchone()[0]
            for p in patients:
                self.c.execute("INSERT INTO hub_patients(incident_id,version,snapshot,device) VALUES(%s,%s,%s,%s) ON CONFLICT (incident_id) DO UPDATE SET "
                               "version=EXCLUDED.version, snapshot=EXCLUDED.snapshot, device=EXCLUDED.device, received_at=now() "
                               "WHERE EXCLUDED.version >= hub_patients.version", (p["incident_id"], p["version"], Jsonb(p["snapshot"]), device))
        return out

    def edits(self, since):
        cur = self.c.execute("SELECT id,incident_id,field,value,by_name,at FROM hub_edits WHERE id>%s ORDER BY id LIMIT 500", (since,))
        return [dict(zip(("id", "incident_id", "field", "value", "by_name", "at"), r)) for r in cur.fetchall()]

    def add_edit(self, iid, field, value, by):
        return self.c.execute("INSERT INTO hub_edits(incident_id,field,value,by_name,at) VALUES(%s,%s,%s,%s,%s) RETURNING id", (iid, field, value, by, _now())).fetchone()[0]

    def last_edit_id(self):
        return self.c.execute("SELECT COALESCE(MAX(id),0) FROM hub_edits").fetchone()[0]

    def counts(self):
        a, b = self.c.execute("SELECT (SELECT count(*) FROM hub_patients), (SELECT count(*) FROM hub_events)").fetchone()
        return {"incidents": a, "items": b}

    def close(self):
        self.c.close()


class HttpHub:
    """Client for hub_server.py on the hospital's computer."""

    def __init__(self):
        self.base = url().rstrip("/")
        self.token = os.environ.get("FIELDSCRIBE_HUB_TOKEN") or ""
        if len(self.token) < 16:
            raise HubError("FIELDSCRIBE_HUB_TOKEN is missing: copy it from the hospital hub's window")

    def _call(self, op: str, **args):
        import httpx
        try:
            r = httpx.post(f"{self.base}/hub/{op}", content=seal(args, self.token), timeout=8, trust_env=False)
        except httpx.HTTPError as e:
            raise HubError(f"cannot reach {self.base} ({type(e).__name__})")
        if r.status_code == 401:
            raise HubError("the hospital hub refused the token")
        if r.status_code != 200:
            raise HubError(f"hospital hub answered {r.status_code}")
        return unseal(r.content, self.token)

    def push(self, device, events, patients):
        return self._call("push", device=device, events=events, patients=patients)["receipts"]

    def edits(self, since):
        return self._call("edits", since=since)["edits"]

    def add_edit(self, iid, field, value, by):
        return self._call("add_edit", incident_id=iid, field=field, value=value, by=by)["id"]

    def last_edit_id(self):
        return self._call("counts")["last_edit_id"]

    def counts(self):
        r = self._call("counts")
        return {"incidents": r["incidents"], "items": r["items"]}

    def close(self):
        pass


def open_hub():
    return {"http": HttpHub, "postgresql": PgHub}[engine()]() if engine() != "local" else FileHub(db.DATA_DIR / LOCAL_NAME)


def reset_local() -> None:
    """Demo reset: the local demo hub starts empty again. A real hub is never touched."""
    for s in ("", "-wal", "-shm"):
        p = db.DATA_DIR / (LOCAL_NAME + s)
        if p.exists():
            p.unlink()


def where() -> dict:
    """Plain answer to "where does it sync?"."""
    e = engine()
    if e == "http":
        return {"engine": e, "name": "Hospital hub", "address": url(), "real": True,
                "text": f"Records go to the hospital hub at {url()}, encrypted on the way."}
    if e == "postgresql":
        return {"engine": e, "name": "Hospital database", "address": masked(url()), "real": True,
                "text": "Records go to the hospital's PostgreSQL database."}
    if os.environ.get("FIELDSCRIBE_PHONE"):
        return {"engine": e, "name": "Demo hub on this phone", "address": LOCAL_NAME, "real": False,
                "text": "The phone app does not send records to a hospital computer yet. They stay on this phone: hand over with the PDF or QR code."}
    return {"engine": e, "name": "Demo hub on this laptop", "address": LOCAL_NAME, "real": False,
            "text": "No hospital computer is connected, so records go to a separate demo hub file on this same laptop. "
                    "They have not left this device."}


def status() -> dict:
    out = {**where(), "url": masked(url()), "psycopg_installed": psycopg is not None}
    try:
        h = open_hub()
        out.update(h.counts())
        h.close()
        out["ok"] = True
    except Exception as e:
        out.update({"ok": False, "error": str(e)[:200]})
    return out
