from __future__ import annotations
from datetime import datetime, timezone
from typing import Optional

from sentinel.canonical import CanonicalEvent

KINDS = {
    "charge.succeeded": "payment_succeeded",
    "charge.failed": "payment_failed",
    "charge.refunded": "refund",
}


def _norm_email(value: Optional[str]) -> Optional[str]:
    return value.strip().lower() if value else None


def from_stripe_event(raw: dict) -> Optional[CanonicalEvent]:
    kind = KINDS.get(raw.get("type"))
    if kind is None:
        return None
    obj = raw["data"]["object"]
    meta = obj.get("metadata") or {}
    card = (obj.get("payment_method_details") or {}).get("card") or {}
    outcome = obj.get("outcome") or {}
    billing = obj.get("billing_details") or {}
    email = billing.get("email") or obj.get("receipt_email")
    return CanonicalEvent(
        event_id=raw["id"],
        source="stripe",
        kind=kind,
        occurred_at=datetime.fromtimestamp(raw["created"], tz=timezone.utc),
        account_id=meta.get("account_id") or obj.get("customer"),
        amount_minor=int(obj.get("amount") or 0),
        currency=obj.get("currency") or "",
        device_id=meta.get("device_id"),
        client_ip=meta.get("client_ip"),
        email=_norm_email(email),
        card_fingerprint=card.get("fingerprint"),
        payment_intent_id=obj.get("payment_intent"),
        charge_id=obj.get("id"),
        risk_score=outcome.get("risk_score"),
        risk_level=outcome.get("risk_level"),
    )
