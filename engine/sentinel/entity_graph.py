"""Streaming entity graph: incremental ring detection with a label-free score.

Accounts are nodes. Two accounts are linked when they share at least
`min_shared_types` distinct identifier TYPES (device, ip, email). With the
default of 2 and only device+ip available (Kaggle), this is exactly the
original batch rule: share a device AND share an IP.

Edges are only ever added, so components are tracked with union-find.
No labels are read anywhere in this module.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, Iterable, List, Optional, Set, Tuple

MIN_CLUSTER_SIZE = 3
RISK_THRESHOLD = 75.0  # provisional: tune with benchmarks/label_free_baseline.py
WEIGHTS = {"size": 0.30, "density": 0.25, "shared_attrs": 0.20}
ID_TYPES = ("device", "ip", "email")


@dataclass
class _Account:
    ids: Dict[str, Set[str]] = field(default_factory=lambda: {t: set() for t in ID_TYPES})
    txns: int = 0
    amount_minor: int = 0
    first_seen: Optional[datetime] = None
    last_seen: Optional[datetime] = None


def label_free_score(size: int, density: float, avg_weight: float) -> float:
    size_f = min(size / 10, 1.0)
    weight_f = min(avg_weight / 3, 1.0)
    raw = WEIGHTS["size"] * size_f + WEIGHTS["density"] * density + WEIGHTS["shared_attrs"] * weight_f
    return round(100 * raw / sum(WEIGHTS.values()), 1)


class EntityGraph:
    def __init__(self, min_shared_types: int = 2):
        self.min_shared_types = min_shared_types
        self.accounts: Dict[str, _Account] = {}
        self._index: Dict[str, Dict[str, Set[str]]] = {t: defaultdict(set) for t in ID_TYPES}
        self._parent: Dict[str, str] = {}
        self._members: Dict[str, Set[str]] = {}
        self._edge_w: Dict[Tuple[str, str], int] = {}
        self._edges_n: Dict[str, int] = defaultdict(int)
        self._weight_sum: Dict[str, int] = defaultdict(int)

    def _find(self, a: str) -> str:
        while self._parent[a] != a:
            self._parent[a] = self._parent[self._parent[a]]
            a = self._parent[a]
        return a

    def _union(self, a: str, b: str) -> str:
        ra, rb = self._find(a), self._find(b)
        if ra == rb:
            return ra
        if len(self._members[ra]) < len(self._members[rb]):
            ra, rb = rb, ra
        self._parent[rb] = ra
        self._members[ra] |= self._members.pop(rb)
        self._edges_n[ra] += self._edges_n.pop(rb, 0)
        self._weight_sum[ra] += self._weight_sum.pop(rb, 0)
        return ra

    def ingest(self, account_id: str, *, device: Optional[str] = None, ip: Optional[str] = None,
               email: Optional[str] = None, amount_minor: int = 0,
               at: Optional[datetime] = None) -> str:
        """Add one observation. Returns the root id of the account's cluster."""
        if account_id not in self.accounts:
            self.accounts[account_id] = _Account()
            self._parent[account_id] = account_id
            self._members[account_id] = {account_id}
        acct = self.accounts[account_id]
        acct.txns += 1
        acct.amount_minor += amount_minor
        if at is not None:
            acct.first_seen = at if acct.first_seen is None else min(acct.first_seen, at)
            acct.last_seen = at if acct.last_seen is None else max(acct.last_seen, at)

        candidates: Set[str] = set()
        for t, v in zip(ID_TYPES, (device, ip, email)):
            if not v:
                continue
            acct.ids[t].add(v)
            self._index[t][v].add(account_id)
            candidates |= self._index[t][v]
        candidates.discard(account_id)

        for other in candidates:
            w = self._shared_types(acct, self.accounts[other])
            if w >= self.min_shared_types:
                self._add_edge(account_id, other, w)
        return self._find(account_id)

    @staticmethod
    def _shared_types(a: _Account, b: _Account) -> int:
        return sum(1 for t in ID_TYPES if a.ids[t] & b.ids[t])

    def _add_edge(self, a: str, b: str, w: int) -> None:
        key = (a, b) if a < b else (b, a)
        old = self._edge_w.get(key)
        root = self._union(a, b)
        if old is None:
            self._edge_w[key] = w
            self._edges_n[root] += 1
            self._weight_sum[root] += w
        elif w > old:
            self._edge_w[key] = w
            self._weight_sum[root] += w - old

    def cluster_of(self, account_id: str) -> str:
        return self._find(account_id)

    def roots(self) -> Iterable[str]:
        return list(self._members.keys())

    def verdict(self, root: str) -> dict:
        root = self._find(root)
        members = self._members[root]
        n = len(members)
        e = self._edges_n.get(root, 0)
        density = (2 * e / (n * (n - 1))) if n > 1 else 0.0
        avg_w = (self._weight_sum.get(root, 0) / e) if e else 0.0
        accts = [self.accounts[m] for m in members]
        shared_ids = {
            t: sorted({val for m in members for val in self.accounts[m].ids[t]
                       if len(self._index[t][val] & members) >= 2})
            for t in ID_TYPES
        }
        firsts = [a.first_seen for a in accts if a.first_seen]
        lasts = [a.last_seen for a in accts if a.last_seen]
        span = (max(lasts) - min(firsts)).total_seconds() if firsts and lasts else None
        return {
            "cluster_id": root,
            "size": n,
            "density": round(density, 3),
            "avg_shared_types": round(avg_w, 2),
            "risk_score": label_free_score(n, density, avg_w),
            "accounts": sorted(members),
            "shared_identifier_counts": {t: len(v) for t, v in shared_ids.items()},
            "shared_identifiers": shared_ids,
            "transactions": sum(a.txns for a in accts),
            "amount_minor": sum(a.amount_minor for a in accts),
            "span_seconds": span,
            "members": [
                {"account": m, "payments": self.accounts[m].txns,
                 "amount_minor": self.accounts[m].amount_minor,
                 "devices": sorted(self.accounts[m].ids["device"]),
                 "ips": sorted(self.accounts[m].ids["ip"]),
                 "emails": len(self.accounts[m].ids["email"])}
                for m in sorted(members)
            ],
        }

    def flagged(self, threshold: float = RISK_THRESHOLD, min_size: int = MIN_CLUSTER_SIZE) -> List[dict]:
        out = []
        for r in self.roots():
            if len(self._members[r]) >= min_size:
                v = self.verdict(r)
                if v["risk_score"] >= threshold:
                    out.append(v)
        return sorted(out, key=lambda v: -v["risk_score"])
