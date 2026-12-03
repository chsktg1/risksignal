"""Decision stores: in-memory and sqlite (stdlib sqlite3)."""
from __future__ import annotations
import json
import sqlite3
import threading
from typing import List
from .models import Decision, SignalContribution


class InMemoryStore:
    def __init__(self):
        self._by_account = {}

    def save(self, d: Decision):
        self._by_account.setdefault(d.account_id, []).append(d)

    def for_account(self, account_id: str) -> List[Decision]:
        return list(self._by_account.get(account_id, []))


class SQLiteStore:
    def __init__(self, path: str = ":memory:"):
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._lock = threading.Lock()
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS decisions ("
            "offset_id INTEGER, event_id TEXT, account_id TEXT, score REAL, band TEXT,"
            " reason_codes TEXT, contributions TEXT, model_scores TEXT, policy_version TEXT)")
        self._conn.commit()

    def save(self, d: Decision):
        with self._lock:
            self._conn.execute(
                "INSERT INTO decisions VALUES (?,?,?,?,?,?,?,?,?)",
                (d.offset, d.event_id, d.account_id, d.score, d.band,
                 json.dumps(d.reason_codes),
                 json.dumps([c.__dict__ for c in d.contributions]),
                 json.dumps(d.model_scores), d.policy_version))
            self._conn.commit()

    def for_account(self, account_id: str) -> List[Decision]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT offset_id,event_id,account_id,score,band,reason_codes,"
                "contributions,model_scores,policy_version FROM decisions "
                "WHERE account_id=? ORDER BY offset_id", (account_id,)).fetchall()
        out = []
        for r in rows:
            out.append(Decision(
                event_id=r[1], account_id=r[2], score=r[3], band=r[4],
                reason_codes=json.loads(r[5]),
                contributions=[SignalContribution(**c) for c in json.loads(r[6])],
                model_scores=json.loads(r[7]), policy_version=r[8], offset=r[0]))
        return out
