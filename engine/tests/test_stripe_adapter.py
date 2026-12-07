import json
import pathlib

from sentinel.adapters.stripe_adapter import from_stripe_event

FIX = pathlib.Path(__file__).parent / "fixtures"


def test_charge_succeeded_maps_identifiers():
    raw = json.loads((FIX / "charge_succeeded.json").read_text())
    ev = from_stripe_event(raw)
    assert ev.kind == "payment_succeeded"
    assert ev.account_id == "acct_001"
    assert ev.device_id == "dev_001"
    assert ev.client_ip == "203.0.113.10"
    assert ev.card_fingerprint == "jQr3O6eL072UzlGq"
    assert ev.amount_minor == 2000
    assert ev.risk_score == 62


def test_unrelated_event_is_ignored():
    raw = {"id": "evt_x", "type": "customer.created", "created": 1, "data": {"object": {}}}
    assert from_stripe_event(raw) is None
