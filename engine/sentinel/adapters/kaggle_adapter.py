"""Kaggle Fraud_Data.csv -> canonical events. Labels are returned SEPARATELY so
they can never leak into detection; they are only used for evaluation."""
from __future__ import annotations

import csv
from datetime import datetime, timezone
from typing import Iterator, Tuple

from sentinel.canonical import CanonicalEvent


def read_kaggle(path: str) -> Iterator[Tuple[CanonicalEvent, int]]:
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    rows.sort(key=lambda r: r["purchase_time"])
    for i, r in enumerate(rows):
        at = datetime.strptime(r["purchase_time"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        ev = CanonicalEvent(
            event_id=f"kaggle-{i}", source="kaggle", kind="payment_succeeded", occurred_at=at,
            account_id=r["user_id"], amount_minor=int(float(r["purchase_value"]) * 100), currency="usd",
            device_id=r["device_id"], client_ip=r["ip_address"], email=None, card_fingerprint=None,
            payment_intent_id=None, charge_id=None, risk_score=None, risk_level=None,
        )
        yield ev, int(r["class"])
