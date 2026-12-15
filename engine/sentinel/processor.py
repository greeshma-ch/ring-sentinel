"""Pure message-processing logic (no Kafka imports), so it is unit-testable.

raw Stripe event JSON -> canonical event -> streaming graph -> cluster verdicts.
"""
from __future__ import annotations

import dataclasses
import json
from typing import Dict, List, NamedTuple, Optional, Set, Tuple

from sentinel.adapters.stripe_adapter import from_stripe_event
from sentinel.entity_graph import EntityGraph, MIN_CLUSTER_SIZE


class Out(NamedTuple):
    topic: str
    key: str
    value: str


def _canon_json(ev) -> str:
    d = dataclasses.asdict(ev)
    d["occurred_at"] = ev.occurred_at.isoformat()
    return json.dumps(d)


class Processor:
    def __init__(self, threshold: float = 60.0, min_size: int = MIN_CLUSTER_SIZE):
        self.graph = EntityGraph()
        self.threshold = threshold
        self.min_size = min_size
        self._seen: Set[str] = set()
        self._last: Dict[str, Tuple[int, float]] = {}

    def handle(self, raw_json: str) -> List[Out]:
        try:
            raw = json.loads(raw_json)
            ev = from_stripe_event(raw)
        except Exception as exc:  # malformed payload -> dead-letter, never crash the consumer
            return [Out("events.dlq", "bad", json.dumps({"error": repr(exc), "raw": raw_json[:2000]}))]
        if ev is None:
            return []
        if ev.event_id in self._seen:
            return []
        self._seen.add(ev.event_id)
        if ev.kind != "payment_succeeded":
            return [Out("events.canonical", ev.account_id or ev.event_id, _canon_json(ev))]
        if not ev.account_id:
            return [Out("events.dlq", ev.event_id, json.dumps({"error": "missing account_id", "event_id": ev.event_id}))]

        outs = [Out("events.canonical", ev.account_id, _canon_json(ev))]
        root = self.graph.ingest(ev.account_id, device=ev.device_id, ip=ev.client_ip,
                                 email=ev.email, amount_minor=ev.amount_minor, at=ev.occurred_at)
        v = self.graph.verdict(root)
        v["threshold"] = self.threshold
        if v["size"] >= self.min_size and v["risk_score"] >= self.threshold:
            sig = (v["size"], v["risk_score"])
            if self._last.get(v["cluster_id"]) != sig:
                self._last[v["cluster_id"]] = sig
                outs.append(Out("cluster.verdicts", v["cluster_id"], json.dumps(v)))
        return outs
