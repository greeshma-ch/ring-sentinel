"""Review API + dashboard. Verdicts arrive from Kafka (cluster.verdicts)."""
from __future__ import annotations

import json
import os
import re
import threading
from typing import Callable, Dict, List, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse

from sentinel import explain_store, store
from sentinel.evidence import build_evidence, headline, template_narrative
from sentinel.explain_llm import LLM, explain as llm_explain, model_name

Enforcer = Callable[[str, List[str]], List[Dict]]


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


def create_app(db_path: str, enforcer: Enforcer, start_sink: bool = False, llm: Optional[LLM] = None) -> FastAPI:
    app = FastAPI(title="Ring Sentinel")
    stop = threading.Event()

    if start_sink:
        brokers = os.environ.get("KAFKA_BROKERS", "localhost:9092")
        group = os.environ.get("SINK_GROUP", "sentinel-api")
        t = threading.Thread(target=run_sink, args=(db_path, brokers, group, stop), daemon=True)
        t.start()

    def load_verdict(conn, key: str) -> dict:
        row = store.get_cluster(conn, key)
        if row is None:
            raise HTTPException(404, "unknown cluster")
        return json.loads(row["verdict_json"])

    @app.get("/api/clusters")
    def clusters():
        conn = store.connect(db_path)
        return [{**c, "headline": headline(c)} for c in store.list_clusters(conn)]

    @app.get("/api/clusters/{key}/evidence")
    def evidence(key: str):
        """Deterministic evidence: numbered facts, exact score breakdown, members. No model involved."""
        return build_evidence(load_verdict(store.connect(db_path), key))

    @app.post("/api/clusters/{key}/explain")
    def explain_cluster(key: str):
        """Cited narrative: AI if configured and validated, otherwise a deterministic template. Cached."""
        conn = store.connect(db_path)
        v = load_verdict(conn, key)
        sig = explain_store.signature(v)
        cached = explain_store.get(conn, key, sig)
        if cached:
            return {**cached, "citations": sorted(set(re.findall(r"\[(F\d+)\]", cached["text"])))}
        exp = llm_explain(v, llm, template_narrative)
        if exp["source"] != "llm":  # cache only validated AI answers; a fallback can always be retried
            out = {**exp, "model": model_name() if llm else "none"}
        else:
            explain_store.save(conn, key, sig, exp, model_name() if llm else "none")
            out = explain_store.get(conn, key, sig)
        return {**out, "citations": sorted(set(re.findall(r"\[(F\d+)\]", out["text"])))}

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


PAGE = r"""<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Ring Sentinel</title>
<style>
:root{color-scheme:light dark;--bd:#8884;--ok:#2e9e5b}
body{font:15px system-ui,sans-serif;margin:2rem auto;max-width:980px;padding:0 1rem}
h1{font-size:1.4rem} small,.mut{opacity:.75} code{font-size:.85rem}
.card{border:1px solid var(--bd);border-radius:10px;padding:1rem;margin:.8rem 0}
.row{display:flex;gap:1rem;align-items:center;justify-content:space-between;flex-wrap:wrap}
.pill{border-radius:99px;padding:.1rem .6rem;font-size:.8rem;border:1px solid var(--bd)}
button{font:inherit;padding:.4rem .9rem;border-radius:8px;border:1px solid var(--bd);cursor:pointer}
.actions{display:flex;gap:.5rem;flex-wrap:wrap;margin-top:.7rem}
.panel{display:grid;grid-template-rows:0fr;transition:grid-template-rows .28s ease}
.panel.open{grid-template-rows:1fr}
.panel>.inner{overflow:hidden;min-height:0}
.body{border-top:1px solid var(--bd);margin-top:.8rem;padding-top:.6rem}
.sec{margin:1rem 0 .3rem;font-weight:600;font-size:.9rem}
table{border-collapse:collapse;width:100%;font-size:.85rem}
td,th{padding:.25rem .5rem;border-bottom:1px solid var(--bd);text-align:left;vertical-align:top}
tr.hl,tr.pin{background:#2e9e5b33;outline:2px solid #2e9e5b}
.bar{height:.45rem;background:#8883;border-radius:99px;overflow:hidden;min-width:90px}
.bar>i{display:block;height:100%;background:var(--ok)}
.cite{font-size:.72rem;border:1px solid var(--bd);border-radius:6px;padding:0 .3rem;margin:0 .1rem;cursor:pointer}
ul{margin:.2rem 0;padding-left:1.2rem} pre{overflow:auto;font-size:.8rem}
</style>
<h1>Ring Sentinel <small>defense-only: a human approves every action</small></h1>
<div id="list">loading...</div>
<h2 style="font-size:1.1rem">Audit log</h2><pre id="audit"></pre>
<script>
const esc=s=>String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const st={open:new Set(),ev:{},nar:{}};
let last='';
const money=m=>'$'+(m/100).toFixed(2);

function cited(text,k){
  const by={}; (((st.ev[k]||{}).facts)||[]).forEach(f=>by[f.id]=f);
  return esc(text).replace(/\[F(\d+)\]/g,(m,n)=>{const f=by['F'+n];
    const tip=f?`${f.label}: ${f.display}. ${f.how}`:'';
    return `<span class="cite" data-f="F${n}" title="${esc(tip)}">F${n}</span>`;});
}
function evidenceHTML(e){
  if(!e) return '<p class="mut">Loading evidence...</p>';
  const rows=e.breakdown.rows.map(r=>`<tr><td>${esc(r.name)}<br><small>${esc(r.detail)}</small></td>
    <td><div class="bar"><i style="width:${r.max?Math.round(100*r.points/r.max):0}%"></i></div></td>
    <td>${r.points} / ${r.max}</td></tr>`).join('');
  const facts=e.facts.map(f=>`<tr data-f="${esc(f.id)}"><td>${esc(f.id)}</td><td>${esc(f.label)}</td>
    <td><b>${esc(f.display)}</b></td><td><small>${esc(f.how)}</small></td></tr>`).join('');
  const members=e.members.length?`<table><tr><th>Account</th><th>Payments</th><th>Amount</th><th>Device</th><th>IP</th></tr>`+
    e.members.map(m=>`<tr><td><code>${esc(m.account)}</code></td><td>${esc(m.payments)}</td><td>${money(m.amount_minor)}</td>
    <td><code>${esc(m.devices.join(', '))}</code></td><td><code>${esc(m.ips.join(', '))}</code></td></tr>`).join('')+`</table>`
    :'<p class="mut">Per-account detail is not available for this older verdict.</p>';
  return `<div class="sec">How it was caught</div><ul>${e.how_caught.map(x=>`<li>${esc(x)}</li>`).join('')}</ul>
    <div class="sec">Why it scored ${esc(e.breakdown.total)}</div>
    <table>${rows}<tr><td><b>Total</b></td><td></td><td><b>${esc(e.breakdown.total)} / 100</b></td></tr></table>
    <small class="mut">${esc(e.breakdown.note)}</small>
    <div class="sec">Facts (each can be checked below)</div>
    <table><tr><th>Tag</th><th>Fact</th><th>Value</th><th>How it is computed</th></tr>${facts}</table>
    <div class="sec">Members</div>${members}
    <div class="sec">Before you decide</div><ul>${e.verify.map(x=>`<li>${esc(x)}</li>`).join('')}</ul>`;
}
function narrativeHTML(n,k){
  if(!n) return '<p class="mut">Writing summary...</p>';
  const label=n.source==='llm'?'AI-written; every sentence cited and checked against the facts':'Template summary';
  const why=n.source==='llm'||!n.reasons.length?'':`<br><small class="mut">AI text not used: ${esc(n.reasons.join('; '))}</small>`;
  return `<p>${cited(n.text,k)}</p><small class="mut"><span class="pill">${esc(label)}</span>${why}</small>`;
}
function bodyHTML(k){
  return `<div class="sec" style="margin-top:0">Summary</div>${narrativeHTML(st.nar[k],k)}${evidenceHTML(st.ev[k])}`;
}
function cardHTML(c,i){
  const k=c.cluster_key, open=st.open.has(k);
  const ips=((c.shared_identifiers||{}).ip||[]).join(', ')||'none';
  return `<div class="card" data-key="${esc(k)}"><div class="row"><b>${esc(c.size)} accounts</b>
    <span>risk <b>${esc(c.risk_score)}</b> <span class="pill">${esc(c.status)}</span></span></div>
    <p>${esc(c.headline)}</p><small>shared IPs: <code>${esc(ips)}</code></small>
    <div class="actions"><button data-act="toggle">${open?'Hide details':'Why flagged'}</button>
    ${c.status==='pending'?`<button data-act="approve">Approve: add shared IPs to Radar list</button><button data-act="reject">Reject</button>`:''}</div>
    <div class="panel ${open?'open':''}"><div class="inner"><div class="body">${open?bodyHTML(k):''}</div></div></div></div>`;
}
async function load(){
  const cs=await (await fetch('/api/clusters')).json();
  const sig=JSON.stringify(cs.map(c=>[c.cluster_key,c.status,c.risk_score,c.size]));
  if(sig!==last){last=sig;
    document.getElementById('list').innerHTML=cs.map(cardHTML).join('')||'<p>No flagged clusters yet.</p>';}
  const a=await (await fetch('/api/audit')).json();
  document.getElementById('audit').textContent=a.map(r=>new Date(r.ts*1000).toISOString()+'  '+r.actor+'  '+r.action+'  '+r.cluster_key).join('\n')||'(empty)';
}
async function toggle(card,k){
  const panel=card.querySelector('.panel'), btn=card.querySelector('[data-act=toggle]'), body=card.querySelector('.body');
  if(st.open.has(k)){st.open.delete(k);panel.classList.remove('open');btn.textContent='Why flagged';return;}
  st.open.add(k);body.innerHTML=bodyHTML(k);panel.classList.add('open');btn.textContent='Hide details';
  const enc=encodeURIComponent(k);
  if(!st.ev[k]){try{st.ev[k]=await (await fetch(`/api/clusters/${enc}/evidence`)).json();}catch(e){st.ev[k]=null}}
  body.innerHTML=bodyHTML(k);
  if(!st.nar[k]||st.nar[k].source!=='llm'){try{st.nar[k]=await (await fetch(`/api/clusters/${enc}/explain`,{method:'POST'})).json();}catch(e){st.nar[k]=null}}
  if(st.open.has(k)) body.innerHTML=bodyHTML(k);
}
async function act(k,what){
  const r=await fetch(`/api/clusters/${encodeURIComponent(k)}/${what}`,{method:'POST'});
  if(!r.ok){alert('Failed: '+await r.text())}
  last=''; load();
}
const list=document.getElementById('list');
list.addEventListener('click',e=>{
  const ch=e.target.closest('.cite');
  if(ch){const cd=ch.closest('.card'); const row=cd&&cd.querySelector(`tr[data-f="${ch.dataset.f}"]`);
    if(row){row.classList.add('pin');row.scrollIntoView({behavior:'smooth',block:'center'});
      setTimeout(()=>row.classList.remove('pin'),2500);} return;}
  const b=e.target.closest('button[data-act]'); if(!b) return;
  const card=b.closest('.card'), k=card.dataset.key, what=b.dataset.act;
  if(what==='toggle') toggle(card,k); else act(k,what);
});
function hl(e,on){
  const c=e.target.closest('.cite'); if(!c) return;
  const card=c.closest('.card'); if(!card) return;
  card.querySelectorAll(`tr[data-f="${c.dataset.f}"]`).forEach(r=>r.classList.toggle('hl',on));
}
list.addEventListener('mouseover',e=>hl(e,true));
list.addEventListener('mouseout',e=>hl(e,false));
load(); setInterval(load,4000);
</script>"""
