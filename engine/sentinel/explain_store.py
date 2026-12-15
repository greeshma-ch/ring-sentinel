"""Cache of explanations per cluster version (so the model is called once per verdict version)."""
from __future__ import annotations

import json
import sqlite3
import time
from typing import Optional


def _ensure(conn: sqlite3.Connection) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS explanations(cluster_key TEXT, signature TEXT, text TEXT, "
                 "source TEXT, reasons TEXT, model TEXT, prompt_sha TEXT, created_at REAL, "
                 "PRIMARY KEY(cluster_key, signature))")


def signature(v: dict) -> str:
    return f"v2:{v['size']}:{v['risk_score']}"


def get(conn: sqlite3.Connection, key: str, sig: str) -> Optional[dict]:
    _ensure(conn)
    r = conn.execute("SELECT * FROM explanations WHERE cluster_key=? AND signature=?", (key, sig)).fetchone()
    if r is None:
        return None
    return {"text": r["text"], "source": r["source"], "reasons": json.loads(r["reasons"]),
            "model": r["model"], "prompt_sha": r["prompt_sha"]}


def save(conn: sqlite3.Connection, key: str, sig: str, exp: dict, model: str) -> None:
    _ensure(conn)
    conn.execute("INSERT OR REPLACE INTO explanations VALUES(?,?,?,?,?,?,?,?)",
                 (key, sig, exp["text"], exp["source"], json.dumps(exp["reasons"]), model,
                  exp["prompt_sha"], time.time()))
    conn.commit()
