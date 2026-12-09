"""Review API + minimal dashboard. Verdicts arrive from Kafka (cluster.verdicts)."""
from __future__ import annotations

import json
import os
import threading
from typing import Callable, Dict, List

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse

from sentinel import store
from sentinel.enforce import default_enforcer

Enforcer = Callable[[str, List[str]], List[Dict]]


def explain(v: dict) -> str:
    c = v.get("shared_identifier_counts", {})
    names = {"device": "device", "ip": "IP address", "email": "email"}
    parts = [f"{c[t]} {names[t]}{'es' if (t == 'ip' and c[t] != 1) else ('s' if c[t] != 1 else '')}"
             for t in ("device", "ip", "email") if c.get(t)]
    return (f"{v['size']} accounts are linked to each other through shared {', '.join(parts) or 'identifiers'}. "
            f"Every account must share at least two identifier types with another account to be linked, "
            f"and {int(v['density'] * 100)}% of possible account pairs are linked. "
            f"They made {v['transactions']} payments in total.")


def run_sink(db_path: str, brokers: str, group: str, stop: threading.Event) -> None:
    from confluent_kafka import Consumer
    consumer = Consumer({"bootstrap.servers": brokers, "group.id": group, "auto.offset.reset": "earliest"})
    consumer.subscribe(["cluster.verdicts"])
    conn = store.connect(db_path)
    while not stop.is_set():
        m = consumer.poll(1.0)
        if m is None or m.error():
            continue
        store.upsert_verdict(conn, json.loads(m.value().decode("utf-8")))
    consumer.close()


def create_app(db_path: str, enforcer: Enforcer, start_sink: bool = False) -> FastAPI:
    app = FastAPI(title="Ring Sentinel")
    stop = threading.Event()

    if start_sink:
        brokers = os.environ.get("KAFKA_BROKERS", "localhost:9092")
        group = os.environ.get("SINK_GROUP", "sentinel-api")
        t = threading.Thread(target=run_sink, args=(db_path, brokers, group, stop), daemon=True)
        t.start()

    @app.get("/api/clusters")
    def clusters():
        conn = store.connect(db_path)
        return [{**c, "explanation": explain(c)} for c in store.list_clusters(conn)]

    @app.post("/api/clusters/{key}/approve")
    def approve(key: str, actor: str = "demo-reviewer"):
        conn = store.connect(db_path)
        row = store.get_cluster(conn, key)
        if row is None:
            raise HTTPException(404, "unknown cluster")
        if row["status"] != "pending":
            return {"status": row["status"], "note": "already decided"}
        v = json.loads(row["verdict_json"])
        results = enforcer(key, v.get("shared_identifiers", {}).get("ip", []))
        if any(r["result"] == "error" for r in results):
            store.audit(conn, actor, "approve_failed", key, {"results": results})
            conn.commit()
            raise HTTPException(502, detail=results)
        store.transition(conn, key, "approved", actor,
                         {"results": results, "size": v["size"], "risk_score": v["risk_score"],
                          "accounts": v["accounts"]})
        return {"status": "approved", "enforcement": results}

    @app.post("/api/clusters/{key}/reject")
    def reject(key: str, actor: str = "demo-reviewer"):
        conn = store.connect(db_path)
        row = store.get_cluster(conn, key)
        if row is None:
            raise HTTPException(404, "unknown cluster")
        v = json.loads(row["verdict_json"])
        done = store.transition(conn, key, "rejected", actor, {"size": v["size"], "risk_score": v["risk_score"]})
        return {"status": "rejected" if done else row["status"]}

    @app.get("/api/audit")
    def audit_log():
        return store.list_audit(store.connect(db_path))

    @app.get("/", response_class=HTMLResponse)
    def index():
        return PAGE

    return app


PAGE = """<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Ring Sentinel</title>
<style>
:root{color-scheme:light dark;--bd:#8884}
body{font:15px system-ui,sans-serif;margin:2rem auto;max-width:980px;padding:0 1rem}
h1{font-size:1.4rem} .card{border:1px solid var(--bd);border-radius:10px;padding:1rem;margin:.8rem 0}
.row{display:flex;gap:1rem;align-items:center;justify-content:space-between;flex-wrap:wrap}
.pill{border-radius:99px;padding:.1rem .6rem;font-size:.8rem;border:1px solid var(--bd)}
button{font:inherit;padding:.4rem .9rem;border-radius:8px;border:1px solid var(--bd);cursor:pointer}
code{font-size:.85rem} small{opacity:.75} pre{overflow:auto;font-size:.8rem}
</style>
<h1>Ring Sentinel <small>defense-only: a human approves every action</small></h1>
<div id="list">loading...</div>
<h2 style="font-size:1.1rem">Audit log</h2><pre id="audit"></pre>
<script>
const esc=s=>String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
async function load(){
  const cs=await (await fetch('/api/clusters')).json();
  document.getElementById('list').innerHTML=cs.map(c=>`
   <div class="card"><div class="row"><b>${esc(c.size)} accounts</b>
     <span>risk <b>${esc(c.risk_score)}</b> <span class="pill">${esc(c.status)}</span></span></div>
     <p>${esc(c.explanation)}</p>
     <small>shared IPs: <code>${esc(((c.shared_identifiers||{}).ip||[]).join(', ')||'none')}</code> &middot;
     accounts: <code>${esc(c.accounts.join(', '))}</code></small>
     ${c.status==='pending'?`<p><button onclick="act('${esc(c.cluster_key)}','approve')">Approve: add shared IPs to Radar list</button>
     <button onclick="act('${esc(c.cluster_key)}','reject')">Reject</button></p>`:''}</div>`).join('')||'<p>No flagged clusters yet.</p>';
  const a=await (await fetch('/api/audit')).json();
  document.getElementById('audit').textContent=a.map(r=>new Date(r.ts*1000).toISOString()+'  '+r.actor+'  '+r.action+'  '+r.cluster_key).join('\\n')||'(empty)';
}
async function act(k,what){const r=await fetch(`/api/clusters/${encodeURIComponent(k)}/${what}`,{method:'POST'});
  if(!r.ok){alert('Failed: '+await r.text())} load();}
load(); setInterval(load,4000);
</script>"""
