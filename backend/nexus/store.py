"""State for the API: cases, the simulated day, human verdicts, student tracking tokens, audit log.

Backed by SQLite (stdlib). Cases are stored as JSON documents, one row each, because the event trail
is the unit everything reads and writes. `NEXUS_DB` picks the file; ":memory:" is used by tests.
"""
from __future__ import annotations

import hashlib
import json
import pathlib
import secrets
import sqlite3
import threading
import time
from dataclasses import dataclass, field

from .model import Case

SEED = pathlib.Path(__file__).parent / "data" / "seed_state.json"

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS cases (id TEXT PRIMARY KEY, ord INTEGER NOT NULL, doc TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS verdicts (case_id TEXT NOT NULL, detector TEXT NOT NULL, verdict TEXT NOT NULL,
                                     actor TEXT NOT NULL, at REAL NOT NULL, PRIMARY KEY (case_id, detector));
CREATE TABLE IF NOT EXISTS track_tokens (case_id TEXT PRIMARY KEY, token_hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS audit (id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, actor TEXT NOT NULL,
                                  role TEXT NOT NULL, action TEXT NOT NULL, case_id TEXT, detail TEXT);
"""


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@dataclass
class Store:
    path: str = ":memory:"
    day: int = 0
    cases: list[Case] = field(default_factory=list)
    next_id: int = 1101
    suppressed: dict[str, set[str]] = field(default_factory=dict)
    lock: threading.RLock = field(default_factory=threading.RLock, repr=False)

    def __post_init__(self):
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.executescript(SCHEMA)
        if self.db.execute("SELECT COUNT(*) FROM cases").fetchone()[0] == 0:
            self._seed()
        else:
            self._load()

    # ---- lifecycle ----
    @classmethod
    def seeded(cls, path: str = ":memory:") -> Store:
        return cls(path)

    def _seed(self):
        raw = json.loads(SEED.read_text())
        self.day, self.next_id, self.suppressed = raw["day"], 1101, {}
        self.cases = [Case.from_dict(c) for c in raw["cases"]]
        with self.db:
            self.db.execute("DELETE FROM cases"); self.db.execute("DELETE FROM verdicts")
            self.db.execute("DELETE FROM track_tokens"); self.db.execute("DELETE FROM meta")
            for i, c in enumerate(self.cases):
                self.db.execute("INSERT INTO cases VALUES (?,?,?)", (c.id, i, json.dumps(c.to_dict())))
            self._save_meta()

    def _load(self):
        meta = dict(self.db.execute("SELECT key, value FROM meta"))
        self.day, self.next_id = int(meta.get("day", 0)), int(meta.get("next_id", 1101))
        self.cases = [Case.from_dict(json.loads(d)) for (d,) in self.db.execute("SELECT doc FROM cases ORDER BY ord")]
        self.suppressed = {}
        for cid, det in self.db.execute("SELECT case_id, detector FROM verdicts WHERE verdict='false_positive'"):
            self.suppressed.setdefault(cid, set()).add(det)

    def close(self):
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def reset(self):
        with self.lock:
            self._seed()

    def _save_meta(self):
        self.db.executemany("INSERT OR REPLACE INTO meta VALUES (?,?)", [("day", str(self.day)), ("next_id", str(self.next_id))])

    # ---- reads ----
    def get(self, case_id: str) -> Case | None:
        return next((c for c in self.cases if c.id == case_id), None)

    def suppressed_for(self, case_id: str) -> frozenset[str]:
        return frozenset(self.suppressed.get(case_id, ()))

    def verdicts(self) -> list[tuple[str, str, str]]:
        return list(self.db.execute("SELECT case_id, detector, verdict FROM verdicts"))

    def audit_log(self, limit: int = 100) -> list[dict]:
        rows = self.db.execute("SELECT at, actor, role, action, case_id, detail FROM audit ORDER BY id DESC LIMIT ?", (limit,))
        return [dict(zip(("at", "actor", "role", "action", "case_id", "detail"), r, strict=True)) for r in rows]

    # ---- writes (call under self.lock) ----
    def save_case(self, c: Case):
        with self.db:
            row = self.db.execute("SELECT ord FROM cases WHERE id=?", (c.id,)).fetchone()
            if row is None:   # new cases go to the top of the list, like the demo
                self.db.execute("UPDATE cases SET ord = ord + 1")
                self.db.execute("INSERT INTO cases VALUES (?,?,?)", (c.id, 0, json.dumps(c.to_dict())))
            else:
                self.db.execute("UPDATE cases SET doc=? WHERE id=?", (json.dumps(c.to_dict()), c.id))
            self._save_meta()

    def save_all(self):
        with self.db:
            for c in self.cases:
                self.db.execute("UPDATE cases SET doc=? WHERE id=?", (json.dumps(c.to_dict()), c.id))
            self._save_meta()

    def set_verdict(self, case_id: str, detector: str, verdict: str, actor: str):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO verdicts VALUES (?,?,?,?,?)", (case_id, detector, verdict, actor, time.time()))
        s = self.suppressed.setdefault(case_id, set())
        (s.add if verdict == "false_positive" else s.discard)(detector)

    def issue_track_token(self, case_id: str) -> str:
        """A fresh secret for the student's 'where is my case' link. Only its hash is stored."""
        token = secrets.token_urlsafe(16)
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO track_tokens VALUES (?,?)", (case_id, _hash(token)))
        return token

    def check_track_token(self, case_id: str, token: str) -> bool:
        row = self.db.execute("SELECT token_hash FROM track_tokens WHERE case_id=?", (case_id,)).fetchone()
        return bool(row) and secrets.compare_digest(row[0], _hash(token or ""))

    def audit(self, actor: str, role: str, action: str, case_id: str | None = None, detail: str = ""):
        with self.db:
            self.db.execute("INSERT INTO audit (at, actor, role, action, case_id, detail) VALUES (?,?,?,?,?,?)",
                            (time.time(), actor, role, action, case_id, detail[:500]))
