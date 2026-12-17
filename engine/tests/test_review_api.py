import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from sentinel import store
from sentinel.api import create_app
from sentinel.enforce import add_ips


def verdict(key="c1", accounts=("a", "b", "c"), ips=("198.51.100.7",)):
    return {"cluster_id": key, "size": len(accounts), "density": 1.0, "avg_shared_types": 2.0,
            "risk_score": 70.0, "accounts": list(accounts), "transactions": 6, "amount_minor": 6000,
            "shared_identifier_counts": {"device": 1, "ip": len(ips), "email": 0},
            "shared_identifiers": {"device": ["d"], "ip": list(ips), "email": []}}


@pytest.fixture
def setup(tmp_path):
    db = str(tmp_path / "t.db")
    conn = store.connect(db)
    store.upsert_verdict(conn, verdict())
    calls = []

    def ok(key, ips):
        calls.append((key, ips))
        return [{"ip": i, "result": "added"} for i in ips]

    return db, TestClient(create_app(db, ok)), calls


def test_approve_enforces_once_and_audits_once(setup):
    db, client, calls = setup
    r = client.post("/api/clusters/c1/approve")
    assert r.status_code == 200 and r.json()["status"] == "approved"
    assert calls == [("c1", ["198.51.100.7"])]
    again = client.post("/api/clusters/c1/approve")
    assert again.json()["note"] == "already decided"
    assert len(calls) == 1
    audit = client.get("/api/audit").json()
    assert [a["action"] for a in audit] == ["approved"]


def test_failed_enforcement_keeps_cluster_pending_and_logs_failure(tmp_path):
    db = str(tmp_path / "t.db")
    store.upsert_verdict(store.connect(db), verdict())
    client = TestClient(create_app(db, lambda k, ips: [{"ip": ips[0], "result": "error", "message": "boom"}]))
    assert client.post("/api/clusters/c1/approve").status_code == 502
    assert client.get("/api/clusters").json()[0]["status"] == "pending"
    assert [a["action"] for a in client.get("/api/audit").json()] == ["approve_failed"]


def test_reject_and_unknown(setup):
    db, client, _ = setup
    assert client.post("/api/clusters/c1/reject").json()["status"] == "rejected"
    assert client.post("/api/clusters/nope/approve").status_code == 404


def test_audit_log_is_append_only(setup):
    db, client, _ = setup
    client.post("/api/clusters/c1/reject")
    conn = store.connect(db)
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("UPDATE audit_log SET actor='x'")
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("DELETE FROM audit_log")


def test_grown_cluster_supersedes_pending_and_resets_review(tmp_path):
    conn = store.connect(str(tmp_path / "t.db"))
    store.upsert_verdict(conn, verdict("c1", ("a", "b", "c")))
    store.upsert_verdict(conn, verdict("c2", ("a", "b", "c", "d")))
    keys = [c["cluster_key"] for c in store.list_clusters(conn)]
    assert keys == ["c2"]
    store.transition(conn, "c2", "approved", "me", {})
    store.upsert_verdict(conn, verdict("c2", ("a", "b", "c", "d", "e")))
    assert store.list_clusters(conn)[0]["status"] == "pending"


class FakeResp:
    def __init__(self, code, body):
        self.status_code, self._b, self.text = code, body, json.dumps(body)

    def json(self):
        return self._b


class FakeHttp:
    def __init__(self, responses):
        self.responses, self.sent = list(responses), []

    def post(self, url, **kw):
        self.sent.append(kw)
        return self.responses.pop(0)


def test_add_ips_handles_added_duplicate_and_error():
    http = FakeHttp([FakeResp(200, {"id": "rsli_1"}),
                     FakeResp(400, {"error": {"code": "resource_already_exists"}}),
                     FakeResp(401, {"error": {"message": "bad key"}})])
    res = add_ips(["1.1.1.1", "2.2.2.2", "3.3.3.3"], "rsl_x", "sk_test_x", "p", http=http)
    assert [r["result"] for r in res] == ["added", "already_present", "error"]
    assert http.sent[0]["headers"]["Idempotency-Key"] == "p-1.1.1.1"
    assert http.sent[0]["data"] == {"value_list": "rsl_x", "value": "1.1.1.1"}


def test_add_ips_reports_replayed_old_item_as_already_present():
    import time
    http = FakeHttp([FakeResp(200, {"id": "rsli_old", "created": int(time.time()) - 86000}),
                     FakeResp(200, {"id": "rsli_new", "created": int(time.time())})])
    res = add_ips(["1.1.1.1", "2.2.2.2"], "rsl_x", "sk_test_x", "p", http=http)
    assert [r["result"] for r in res] == ["already_present", "added"]


def test_stripes_real_duplicate_message_counts_as_already_present():
    msg = "This item already exists in this case-insensitive list."
    http = FakeHttp([FakeResp(400, {"error": {"message": msg}}),
                     FakeResp(400, {"error": {"message": "Invalid value list"}})])
    res = add_ips(["198.51.100.8", "2.2.2.2"], "rsl_x", "sk_test_x", "p", http=http)
    assert [r["result"] for r in res] == ["already_present", "error"]


def test_each_approval_uses_a_fresh_idempotency_key(monkeypatch):
    from sentinel import enforce
    seen = []
    monkeypatch.setenv("RADAR_IP_LIST_ID", "rsl_x")
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_x")
    monkeypatch.setattr(enforce, "add_ips", lambda ips, lid, key, prefix, **k: seen.append(prefix) or [])
    f = enforce.default_enforcer()
    f("c1", ["1.1.1.1"])
    f("c1", ["1.1.1.1"])
    assert len(seen) == 2 and seen[0] != seen[1] and all(p.startswith("sentinel-c1-") for p in seen)
