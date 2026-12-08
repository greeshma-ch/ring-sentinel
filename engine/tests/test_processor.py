import json

from sentinel.processor import Processor


def charge_event(i, account, device, ip, email=None, etype="charge.succeeded"):
    return json.dumps({
        "id": f"evt_{i}", "type": etype, "created": 1_700_000_000 + i,
        "data": {"object": {
            "id": f"ch_{i}", "amount": 2000, "currency": "usd", "payment_intent": f"pi_{i}",
            "metadata": {"account_id": account, "device_id": device, "client_ip": ip},
            "receipt_email": email,
            "payment_method_details": {"card": {"fingerprint": "fp"}},
            "outcome": {"risk_score": 62, "risk_level": "normal"},
        }},
    })


def topics(outs):
    return [o.topic for o in outs]


def test_ring_emits_verdict_once_it_is_big_enough_and_organic_does_not():
    p = Processor(threshold=60)
    all_outs = []
    for i in range(6):
        all_outs += p.handle(charge_event(i, f"ring{i}", "devR", "1.1.1.1"))
    for i in range(10):
        all_outs += p.handle(charge_event(100 + i, f"org{i}", f"dev{i}", f"10.0.0.{i}"))
    verdicts = [json.loads(o.value) for o in all_outs if o.topic == "cluster.verdicts"]
    assert verdicts, "ring should be flagged"
    assert all(set(v["accounts"]) <= {f"ring{i}" for i in range(6)} for v in verdicts)
    assert max(v["size"] for v in verdicts) == 6


def test_duplicate_event_is_ignored():
    p = Processor()
    e = charge_event(1, "a", "d", "i")
    assert p.handle(e)
    assert p.handle(e) == []


def test_unrelated_event_type_is_ignored_and_garbage_goes_to_dlq():
    p = Processor()
    assert p.handle(json.dumps({"id": "e", "type": "customer.created", "created": 1, "data": {"object": {}}})) == []
    assert topics(p.handle("not json")) == ["events.dlq"]


def test_missing_account_goes_to_dlq():
    p = Processor()
    raw = json.loads(charge_event(1, "a", "d", "i"))
    raw["data"]["object"]["metadata"] = {}
    assert topics(p.handle(json.dumps(raw))) == ["events.dlq"]


def test_same_verdict_is_not_republished():
    p = Processor(threshold=60)
    for i in range(3):
        p.handle(charge_event(i, f"r{i}", "devR", "1.1.1.1"))
    again = p.handle(charge_event(50, "r0", "devR", "1.1.1.1"))
    assert "cluster.verdicts" not in topics(again)
