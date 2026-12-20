"""SQLite persistence: cases, documents, pages, reviewer decisions, versions and the hash-chained audit log.

Source data (documents, pages, extracted candidates) is never modified by reviewers: corrections and
conflict resolutions are stored as separate decision records and applied as an overlay on regeneration.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import json_default, load_config

SCHEMA = """
CREATE TABLE IF NOT EXISTS cases (
  case_id TEXT PRIMARY KEY, name TEXT, issue_type TEXT, created_at TEXT, created_by TEXT, config_json TEXT
);
CREATE TABLE IF NOT EXISTS documents (
  doc_id TEXT PRIMARY KEY, case_id TEXT, file_name TEXT, doc_type TEXT, version_date TEXT, source_owner TEXT,
  confidentiality TEXT, sha256 TEXT, ingested_at TEXT, ingested_by TEXT, retrieved_at TEXT, source_url TEXT,
  page_count INTEGER, ocr_pages_json TEXT, path TEXT, meta_json TEXT
);
CREATE TABLE IF NOT EXISTS pages (
  doc_id TEXT, page_no INTEGER, text TEXT, section TEXT, needs_ocr INTEGER, text_source TEXT,
  PRIMARY KEY (doc_id, page_no)
);
CREATE TABLE IF NOT EXISTS decisions (
  decision_id INTEGER PRIMARY KEY AUTOINCREMENT, case_id TEXT, kind TEXT, target TEXT, payload_json TEXT,
  rationale TEXT, user TEXT, ts TEXT, active INTEGER DEFAULT 1
);
CREATE TABLE IF NOT EXISTS comments (
  comment_id INTEGER PRIMARY KEY AUTOINCREMENT, case_id TEXT, version INTEGER, target TEXT, text TEXT, user TEXT, ts TEXT
);
CREATE TABLE IF NOT EXISTS versions (
  case_id TEXT, version INTEGER, created_at TEXT, created_by TEXT, trigger TEXT, status TEXT, parent INTEGER,
  policy_version TEXT, result_path TEXT, approval_json TEXT, PRIMARY KEY (case_id, version)
);
CREATE TABLE IF NOT EXISTS approvals (
  kind TEXT, key TEXT, status TEXT, user TEXT, ts TEXT, note TEXT, PRIMARY KEY (kind, key)
);
CREATE TABLE IF NOT EXISTS audit (
  seq INTEGER PRIMARY KEY AUTOINCREMENT, case_id TEXT, ts TEXT, user TEXT, action TEXT, target TEXT,
  source_file TEXT, page TEXT, before_json TEXT, after_json TEXT, reason TEXT, version INTEGER,
  prev_hash TEXT, hash TEXT
);
"""

GENESIS = "0" * 64


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _dumps(o: Any) -> str:
    return json.dumps(o, default=json_default, sort_keys=True, ensure_ascii=False)


class Store:
    def __init__(self, path: Path | None = None):
        cfg = load_config()
        self.path = Path(path) if path else cfg.data_dir / "pramaan.db"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(SCHEMA)
        self._conn.commit()

    # ---------- generic ----------
    def q(self, sql: str, args: tuple = ()) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, args).fetchall()]

    def x(self, sql: str, args: tuple = ()) -> int:
        with self._lock:
            cur = self._conn.execute(sql, args)
            self._conn.commit()
            return cur.lastrowid

    # ---------- cases ----------
    def create_case(self, case_id: str, name: str, issue_type: str, user: str, config: dict) -> None:
        self.x("INSERT INTO cases VALUES (?,?,?,?,?,?)", (case_id, name, issue_type, now_iso(), user, _dumps(config)))
        self.audit(case_id, user, "CASE_CREATED", case_id, after={"name": name, "issue_type": issue_type, **config})

    def get_case(self, case_id: str) -> dict | None:
        rows = self.q("SELECT * FROM cases WHERE case_id=?", (case_id,))
        if not rows:
            return None
        c = rows[0]
        c["config"] = json.loads(c.pop("config_json") or "{}")
        return c

    def list_cases(self) -> list[dict]:
        return [self.get_case(r["case_id"]) for r in self.q("SELECT case_id FROM cases ORDER BY created_at")]

    def update_case_config(self, case_id: str, config: dict) -> None:
        self.x("UPDATE cases SET config_json=? WHERE case_id=?", (_dumps(config), case_id))

    # ---------- documents ----------
    def add_document(self, rec: dict) -> None:
        cols = ["doc_id", "case_id", "file_name", "doc_type", "version_date", "source_owner", "confidentiality",
                "sha256", "ingested_at", "ingested_by", "retrieved_at", "source_url", "page_count",
                "ocr_pages_json", "path", "meta_json"]
        self.x(f"INSERT INTO documents ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
               tuple(rec.get(c) for c in cols))

    def documents(self, case_id: str) -> list[dict]:
        out = []
        for d in self.q("SELECT * FROM documents WHERE case_id=? ORDER BY doc_id", (case_id,)):
            d["ocr_pages"] = json.loads(d.pop("ocr_pages_json") or "[]")
            d["meta"] = json.loads(d.pop("meta_json") or "{}")
            out.append(d)
        return out

    def document(self, doc_id: str) -> dict | None:
        rows = self.q("SELECT * FROM documents WHERE doc_id=?", (doc_id,))
        if not rows:
            return None
        d = rows[0]
        d["ocr_pages"] = json.loads(d.pop("ocr_pages_json") or "[]")
        d["meta"] = json.loads(d.pop("meta_json") or "{}")
        return d

    def next_doc_id(self, case_id: str) -> str:
        n = self.q("SELECT COUNT(*) AS n FROM documents WHERE case_id=?", (case_id,))[0]["n"]
        return f"{case_id}-D{n + 1:03d}"

    def save_pages(self, doc_id: str, pages: list[dict]) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM pages WHERE doc_id=?", (doc_id,))
            self._conn.executemany(
                "INSERT INTO pages VALUES (?,?,?,?,?,?)",
                [(doc_id, p["page_no"], p["text"], p.get("section"), int(p.get("needs_ocr", False)),
                  p.get("text_source", "text_layer")) for p in pages])
            self._conn.commit()

    def pages(self, doc_id: str) -> list[dict]:
        return self.q("SELECT * FROM pages WHERE doc_id=? ORDER BY page_no", (doc_id,))

    def update_page_text(self, doc_id: str, page_no: int, text: str, source: str) -> None:
        self.x("UPDATE pages SET text=?, text_source=?, needs_ocr=0 WHERE doc_id=? AND page_no=?",
               (text, source, doc_id, page_no))

    # ---------- reviewer decisions (overlay; never overwrite source data) ----------
    def add_decision(self, case_id: str, kind: str, target: str, payload: dict, rationale: str, user: str) -> int:
        # a new decision on the same target supersedes the previous one (kept for history)
        self.x("UPDATE decisions SET active=0 WHERE case_id=? AND kind=? AND target=? AND active=1",
               (case_id, kind, target))
        return self.x("INSERT INTO decisions (case_id, kind, target, payload_json, rationale, user, ts) VALUES (?,?,?,?,?,?,?)",
                      (case_id, kind, target, _dumps(payload), rationale, user, now_iso()))

    def decisions(self, case_id: str, active_only: bool = True) -> list[dict]:
        sql = "SELECT * FROM decisions WHERE case_id=?" + (" AND active=1" if active_only else "") + " ORDER BY decision_id"
        out = []
        for d in self.q(sql, (case_id,)):
            d["payload"] = json.loads(d.pop("payload_json") or "{}")
            out.append(d)
        return out

    # ---------- comments ----------
    def add_comment(self, case_id: str, version: int, target: str, text: str, user: str) -> int:
        return self.x("INSERT INTO comments (case_id, version, target, text, user, ts) VALUES (?,?,?,?,?,?)",
                      (case_id, version, target, text, user, now_iso()))

    def comments(self, case_id: str) -> list[dict]:
        return self.q("SELECT * FROM comments WHERE case_id=? ORDER BY comment_id", (case_id,))

    # ---------- versions ----------
    def next_version(self, case_id: str) -> int:
        return (self.q("SELECT MAX(version) AS v FROM versions WHERE case_id=?", (case_id,))[0]["v"] or 0) + 1

    def add_version(self, case_id: str, version: int, user: str, trigger: str, parent: int | None,
                    policy_version: str, result_path: str) -> None:
        self.x("INSERT INTO versions VALUES (?,?,?,?,?,?,?,?,?,?)",
               (case_id, version, now_iso(), user, trigger, "DRAFT", parent, policy_version, result_path,
                _dumps({"history": []})))

    def versions(self, case_id: str) -> list[dict]:
        out = []
        for v in self.q("SELECT * FROM versions WHERE case_id=? ORDER BY version", (case_id,)):
            v["approval"] = json.loads(v.pop("approval_json") or "{}")
            out.append(v)
        return out

    def set_version_status(self, case_id: str, version: int, status: str, user: str, note: str) -> None:
        v = next((x for x in self.versions(case_id) if x["version"] == version), None)
        if not v:
            raise KeyError(f"version {version} not found")
        appr = v["approval"]
        appr.setdefault("history", []).append({"status": status, "user": user, "ts": now_iso(), "note": note})
        self.x("UPDATE versions SET status=?, approval_json=? WHERE case_id=? AND version=?",
               (status, _dumps(appr), case_id, version))

    # ---------- approvals (policy rule-set versions) ----------
    def approval(self, kind: str, key: str) -> dict | None:
        rows = self.q("SELECT * FROM approvals WHERE kind=? AND key=?", (kind, key))
        return rows[0] if rows else None

    def set_approval(self, kind: str, key: str, status: str, user: str, note: str) -> None:
        self.x("INSERT OR REPLACE INTO approvals VALUES (?,?,?,?,?,?)", (kind, key, status, user, now_iso(), note))

    # ---------- audit: append-only, hash-chained ----------
    def audit(self, case_id: str, user: str, action: str, target: str = "", *, before: Any = None,
              after: Any = None, reason: str = "", version: int | None = None, source_file: str = "",
              page: Any = "") -> dict:
        with self._lock:
            last = self._conn.execute("SELECT hash FROM audit ORDER BY seq DESC LIMIT 1").fetchone()
            prev = last["hash"] if last else GENESIS
            ev = {"case_id": case_id, "ts": now_iso(), "user": user, "action": action, "target": target,
                  "source_file": source_file or "", "page": str(page or ""),
                  "before_json": _dumps(before) if before is not None else "",
                  "after_json": _dumps(after) if after is not None else "", "reason": reason or "",
                  "version": version}
            h = hashlib.sha256((prev + _dumps(ev)).encode()).hexdigest()
            self._conn.execute(
                "INSERT INTO audit (case_id, ts, user, action, target, source_file, page, before_json, after_json,"
                " reason, version, prev_hash, hash) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (ev["case_id"], ev["ts"], ev["user"], ev["action"], ev["target"], ev["source_file"], ev["page"],
                 ev["before_json"], ev["after_json"], ev["reason"], ev["version"], prev, h))
            self._conn.commit()
            return {**ev, "hash": h, "prev_hash": prev}

    def audit_log(self, case_id: str | None = None) -> list[dict]:
        if case_id:
            return self.q("SELECT * FROM audit WHERE case_id=? ORDER BY seq", (case_id,))
        return self.q("SELECT * FROM audit ORDER BY seq")

    def verify_audit(self) -> dict:
        prev = GENESIS
        rows = self.q("SELECT * FROM audit ORDER BY seq")
        for r in rows:
            ev = {k: r[k] for k in ("case_id", "ts", "user", "action", "target", "source_file", "page",
                                    "before_json", "after_json", "reason", "version")}
            h = hashlib.sha256((prev + _dumps(ev)).encode()).hexdigest()
            if r["prev_hash"] != prev or r["hash"] != h:
                return {"ok": False, "events": len(rows), "broken_at_seq": r["seq"]}
            prev = h
        return {"ok": True, "events": len(rows), "head": prev}
