"""
BHAM – Archivio del Centro Collaudo (SQLite).

Conserva campagne di trend, eventi, piani e risultati delle prove. Sta su disco
e non in memoria perché una registrazione di una notte deve sopravvivere alla
chiusura del browser, al riavvio del demone e a un'interruzione di corrente:
ogni ciclo di campionamento è una transazione conclusa.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Iterable, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS campaigns (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, interval_s REAL NOT NULL,
    duration_s REAL, status TEXT NOT NULL, created_at REAL NOT NULL,
    ended_at REAL, overruns INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS points (
    id INTEGER PRIMARY KEY, campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    spec TEXT NOT NULL, low REAL, high REAL
);
CREATE TABLE IF NOT EXISTS samples (
    point_id INTEGER NOT NULL REFERENCES points(id) ON DELETE CASCADE,
    ts REAL NOT NULL, value REAL, error TEXT,
    PRIMARY KEY (point_id, ts)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY, campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    point_id INTEGER, ts REAL NOT NULL, kind TEXT NOT NULL, value REAL, message TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_points_campaign ON points(campaign_id);
CREATE INDEX IF NOT EXISTS idx_events_campaign ON events(campaign_id, ts);
CREATE TABLE IF NOT EXISTS plans (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, checks TEXT NOT NULL, updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY, plan_id TEXT NOT NULL, finished_at REAL NOT NULL,
    document TEXT NOT NULL, digest TEXT NOT NULL
);
"""


class CommissioningStore:
    """Accesso serializzato al database; una connessione, protetta da lock."""

    def __init__(self, path: Optional[Path] = None) -> None:
        self._explicit_path = path
        self._conn: Optional[sqlite3.Connection] = None
        self._lock = threading.RLock()

    @property
    def path(self) -> Path:
        if self._explicit_path is not None:
            return self._explicit_path
        from core.paths import get_data_dir
        return get_data_dir() / "collaudo.db"

    def _db(self) -> sqlite3.Connection:
        if self._conn is None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(self.path, check_same_thread=False, timeout=5.0)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.executescript(SCHEMA)
            self._conn = conn
        return self._conn

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    def _all(self, sql: str, args: Iterable[Any] = ()) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self._db().execute(sql, tuple(args)).fetchall()]

    def _one(self, sql: str, args: Iterable[Any] = ()) -> Optional[dict[str, Any]]:
        rows = self._all(sql, args)
        return rows[0] if rows else None

    def _run(self, sql: str, args: Iterable[Any] = ()) -> int:
        with self._lock, self._db() as conn:
            return conn.execute(sql, tuple(args)).rowcount

    # ── Campagne di trend ─────────────────────────────────────────────────────

    def create_campaign(
        self, campaign_id: str, name: str, interval_s: float, duration_s: Optional[float],
        points: list[dict[str, Any]],
    ) -> list[int]:
        """`points`: dizionari con `spec` (dict), `low`, `high`. Ritorna gli id."""
        with self._lock, self._db() as conn:
            conn.execute(
                "INSERT INTO campaigns (id, name, interval_s, duration_s, status, created_at) "
                "VALUES (?, ?, ?, ?, 'running', ?)",
                (campaign_id, name, interval_s, duration_s, time.time()),
            )
            return [
                conn.execute(
                    "INSERT INTO points (campaign_id, spec, low, high) VALUES (?, ?, ?, ?)",
                    (campaign_id, json.dumps(p["spec"], ensure_ascii=False), p.get("low"), p.get("high")),
                ).lastrowid
                for p in points
            ]

    def add_cycle(
        self, campaign_id: str, ts: float,
        samples: list[tuple[int, Optional[float], Optional[str]]],
        events: list[dict[str, Any]],
    ) -> None:
        """Un ciclo di campionamento è una sola transazione: tutto o niente."""
        with self._lock, self._db() as conn:
            conn.executemany(
                "INSERT OR REPLACE INTO samples (point_id, ts, value, error) VALUES (?, ?, ?, ?)",
                [(pid, ts, value, error) for pid, value, error in samples],
            )
            conn.executemany(
                "INSERT INTO events (campaign_id, point_id, ts, kind, value, message) VALUES (?, ?, ?, ?, ?, ?)",
                [(campaign_id, e.get("point_id"), ts, e["kind"], e.get("value"), e["message"]) for e in events],
            )

    def finish_campaign(self, campaign_id: str, status: str, overruns: int = 0) -> None:
        self._run("UPDATE campaigns SET status=?, ended_at=?, overruns=? WHERE id=?",
                  (status, time.time(), overruns, campaign_id))

    def mark_interrupted(self) -> int:
        """All'avvio nessuna campagna può essere in corso: quelle che risultano tali sono state troncate."""
        return self._run(
            "UPDATE campaigns SET status='interrupted', ended_at=COALESCE("
            "(SELECT MAX(s.ts) FROM samples s JOIN points p ON p.id=s.point_id "
            " WHERE p.campaign_id=campaigns.id), created_at) WHERE status='running'")

    _CAMPAIGNS = (
        "SELECT c.*, (SELECT COUNT(*) FROM points p WHERE p.campaign_id=c.id) AS point_count, "
        "(SELECT COUNT(*) FROM events e WHERE e.campaign_id=c.id AND e.kind!='clear') AS event_count "
        "FROM campaigns c ")

    def list_campaigns(self) -> list[dict[str, Any]]:
        return self._all(self._CAMPAIGNS + "ORDER BY c.created_at DESC")

    def get_campaign(self, campaign_id: str) -> Optional[dict[str, Any]]:
        return self._one(self._CAMPAIGNS + "WHERE c.id=?", (campaign_id,))

    def delete_campaign(self, campaign_id: str) -> bool:
        return self._run("DELETE FROM campaigns WHERE id=?", (campaign_id,)) > 0

    def get_points(self, campaign_id: str) -> list[dict[str, Any]]:
        rows = self._all("SELECT * FROM points WHERE campaign_id=? ORDER BY id", (campaign_id,))
        for row in rows:
            row["spec"] = json.loads(row["spec"])
        return rows

    def point_stats(self, campaign_id: str) -> dict[int, dict[str, Any]]:
        rows = self._all(
            "SELECT p.id, COUNT(s.ts) AS total, COUNT(s.value) AS good, MIN(s.value) AS min, "
            "MAX(s.value) AS max, AVG(s.value) AS avg FROM points p "
            "LEFT JOIN samples s ON s.point_id=p.id WHERE p.campaign_id=? GROUP BY p.id", (campaign_id,))
        for row in rows:
            last = self._one("SELECT value, ts FROM samples WHERE point_id=? AND value IS NOT NULL "
                             "ORDER BY ts DESC LIMIT 1", (row["id"],))
            row["last"] = last["value"] if last else None
            row["last_ts"] = last["ts"] if last else None
            row["availability_pct"] = round(100.0 * row["good"] / row["total"], 2) if row["total"] else None
        return {row["id"]: row for row in rows}

    def series(self, point_id: int, max_buckets: int = 400) -> list[dict[str, Any]]:
        """
        Serie decimata per il grafico. Ogni intervallo conserva minimo e massimo:
        la sola media cancellerebbe proprio i picchi che si stanno cercando.
        """
        span = self._one("SELECT MIN(ts) AS t0, MAX(ts) AS t1, COUNT(*) AS n FROM samples WHERE point_id=?",
                         (point_id,))
        if not span or not span["n"]:
            return []
        if span["n"] <= max_buckets:
            return self._all("SELECT ts, value AS avg, value AS min, value AS max, "
                             "(value IS NULL) AS errors FROM samples WHERE point_id=? ORDER BY ts", (point_id,))
        width = (span["t1"] - span["t0"]) / max_buckets
        return self._all(
            "SELECT MIN(ts) AS ts, AVG(value) AS avg, MIN(value) AS min, MAX(value) AS max, "
            "SUM(value IS NULL) AS errors FROM samples WHERE point_id=? "
            "GROUP BY MIN(CAST((ts - ?) / ? AS INTEGER), ?) ORDER BY 1",
            (point_id, span["t0"], width, max_buckets - 1))

    def events(self, campaign_id: str, limit: int = 200) -> list[dict[str, Any]]:
        return self._all("SELECT * FROM events WHERE campaign_id=? ORDER BY ts DESC, id DESC LIMIT ?",
                         (campaign_id, limit))

    def event_count(self, campaign_id: str) -> int:
        """Eventi della campagna, rientri esclusi, senza il limite di `events`."""
        return self._one("SELECT COUNT(*) AS n FROM events WHERE campaign_id=? AND kind!='clear'", (campaign_id,))["n"]

    def raw_samples(self, campaign_id: str) -> Iterable[dict[str, Any]]:
        """Tutti i campioni in ordine di tempo, a blocchi (campagne da milioni di righe)."""
        last_ts, last_pid = -1.0, -1
        while True:
            rows = self._all(
                "SELECT s.ts, s.point_id, s.value, s.error FROM samples s JOIN points p ON p.id=s.point_id "
                "WHERE p.campaign_id=? AND (s.ts, s.point_id) > (?, ?) ORDER BY s.ts, s.point_id LIMIT 5000",
                (campaign_id, last_ts, last_pid))
            if not rows:
                return
            yield from rows
            last_ts, last_pid = rows[-1]["ts"], rows[-1]["point_id"]

    # ── Piani di collaudo ─────────────────────────────────────────────────────

    def save_plan(self, plan_id: str, name: str, checks: list[dict[str, Any]]) -> None:
        self._run(
            "INSERT INTO plans (id, name, checks, updated_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET name=excluded.name, checks=excluded.checks, updated_at=excluded.updated_at",
            (plan_id, name, json.dumps(checks, ensure_ascii=False), time.time()))

    def list_plans(self) -> list[dict[str, Any]]:
        rows = self._all("SELECT * FROM plans ORDER BY updated_at DESC")
        for row in rows:
            row["checks"] = json.loads(row["checks"])
        return rows

    def get_plan(self, plan_id: str) -> Optional[dict[str, Any]]:
        row = self._one("SELECT * FROM plans WHERE id=?", (plan_id,))
        if row:
            row["checks"] = json.loads(row["checks"])
        return row

    def delete_plan(self, plan_id: str) -> bool:
        # Le esecuzioni restano: sono documenti di collaudo già rilasciati.
        return self._run("DELETE FROM plans WHERE id=?", (plan_id,)) > 0

    def save_run(self, run_id: str, plan_id: str, finished_at: float, document: str, digest: str) -> None:
        self._run("INSERT INTO runs (id, plan_id, finished_at, document, digest) VALUES (?, ?, ?, ?, ?)",
                  (run_id, plan_id, finished_at, document, digest))

    def list_runs(self, limit: int = 100) -> list[dict[str, Any]]:
        return self._all("SELECT * FROM runs ORDER BY finished_at DESC LIMIT ?", (limit,))

    def get_run(self, run_id: str) -> Optional[dict[str, Any]]:
        return self._one("SELECT * FROM runs WHERE id=?", (run_id,))


store = CommissioningStore()
