from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime
from typing import Optional


@dataclass(frozen=True)
class CanonicalEvent:
    event_id: str
    source: str                 # "stripe" now; "kaggle" and "paypal" later
    kind: str                   # payment_succeeded | payment_failed | refund
    occurred_at: datetime       # UTC
    account_id: Optional[str]
    amount_minor: int
    currency: str
    device_id: Optional[str]
    client_ip: Optional[str]
    email: Optional[str]
    card_fingerprint: Optional[str]
    payment_intent_id: Optional[str]
    charge_id: Optional[str]
    risk_score: Optional[int]   # Radar score: a decision-time signal, never a label
    risk_level: Optional[str]
