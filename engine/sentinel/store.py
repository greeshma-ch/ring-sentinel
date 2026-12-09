"""SQLite store: latest verdict per cluster, review status, append-only audit log."""
from __future__ import annotations

import json
import sqlite3
import time
from typing import Any, Dict, List, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS clusters(
  cluster_key TEXT PRIMARY KEY,
  size INTEGER NOT NULL, risk_score REAL NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending',
  verdict_json TEXT NOT NULL, updated_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS audit_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, actor TEXT NOT NULL,
  action TEXT NOT NULL, cluster_key TEXT, details_json TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;
"""


def connect(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def upsert_verdict(conn: sqlite3.Connection, v: Dict[str, Any]) -> None:
    key, accts = v["cluster_id"], set(v["accounts"])
    status = "pending"
    for r in conn.execute("SELECT cluster_key, status, verdict_json FROM clusters").fetchall():
        old = set(json.loads(r["verdict_json"])["accounts"])
        if r["cluster_key"] == key:
            status = r["status"] if old == accts else "pending"  # grown ring needs a fresh review
        elif r["status"] == "pending" and old <= accts:
            conn.execute("DELETE FROM clusters WHERE cluster_key=?", (r["cluster_key"],))  # superseded
    conn.execute(
        "INSERT INTO clusters(cluster_key,size,risk_score,status,verdict_json,updated_at) VALUES(?,?,?,?,?,?) "
        "ON CONFLICT(cluster_key) DO UPDATE SET size=excluded.size, risk_score=excluded.risk_score, "
        "status=excluded.status, verdict_json=excluded.verdict_json, updated_at=excluded.updated_at",
        (key, v["size"], v["risk_score"], status, json.dumps(v), time.time()),
    )
    conn.commit()


def list_clusters(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM clusters ORDER BY (status='pending') DESC, risk_score DESC, updated_at DESC").fetchall()
    return [{"cluster_key": r["cluster_key"], "status": r["status"], "updated_at": r["updated_at"],
             **json.loads(r["verdict_json"])} for r in rows]


def get_cluster(conn: sqlite3.Connection, key: str) -> Optional[sqlite3.Row]:
    return conn.execute("SELECT * FROM clusters WHERE cluster_key=?", (key,)).fetchone()


def audit(conn: sqlite3.Connection, actor: str, action: str, key: Optional[str], details: Dict[str, Any]) -> None:
    conn.execute("INSERT INTO audit_log(ts,actor,action,cluster_key,details_json) VALUES(?,?,?,?,?)",
                 (time.time(), actor, action, key, json.dumps(details)))


def transition(conn: sqlite3.Connection, key: str, new_status: str, actor: str, details: Dict[str, Any]) -> bool:
    """Atomically move pending -> new_status and write exactly one audit row."""
    cur = conn.execute("UPDATE clusters SET status=?, updated_at=? WHERE cluster_key=? AND status='pending'",
                       (new_status, time.time(), key))
    if cur.rowcount != 1:
        conn.rollback()
        return False
    audit(conn, actor, new_status, key, details)
    conn.commit()
    return True


def list_audit(conn: sqlite3.Connection, limit: int = 100) -> List[Dict[str, Any]]:
    rows = conn.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [{"id": r["id"], "ts": r["ts"], "actor": r["actor"], "action": r["action"],
             "cluster_key": r["cluster_key"], "details": json.loads(r["details_json"])} for r in rows]
