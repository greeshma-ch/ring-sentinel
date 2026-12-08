"""Label-free baseline on Kaggle Fraud_Data.csv.

Detection never sees labels. Labels are used only here, afterwards, to measure
how many flagged transactions were fraud (precision), how much fraud was caught
(recall) and the lift over the population fraud rate.

Usage (from engine/):  python -m benchmarks.label_free_baseline data/Fraud_Data.csv
"""
import sys
from collections import defaultdict

from sentinel.adapters.kaggle_adapter import read_kaggle
from sentinel.entity_graph import EntityGraph, MIN_CLUSTER_SIZE


def main(path: str) -> None:
    g = EntityGraph()
    txns = defaultdict(int)
    frauds = defaultdict(int)
    total = total_fraud = 0
    for ev, label in read_kaggle(path):
        g.ingest(ev.account_id, device=ev.device_id, ip=ev.client_ip,
                 amount_minor=ev.amount_minor, at=ev.occurred_at)
        txns[ev.account_id] += 1
        frauds[ev.account_id] += label
        total += 1
        total_fraud += label

    base = total_fraud / total
    verdicts = [g.verdict(r) for r in g.roots() if len(g._members[r]) >= MIN_CLUSTER_SIZE]
    print(f"transactions={total} accounts={len(g.accounts)} baseline_fraud_rate={base:.3%}")
    print(f"candidate clusters (size>={MIN_CLUSTER_SIZE}): {len(verdicts)}")
    print(f"{'thr':>4} {'clusters':>8} {'txns_flagged':>12} {'precision':>9} {'recall':>7} {'lift':>6}")
    for thr in range(40, 100, 5):
        fl = [v for v in verdicts if v["risk_score"] >= thr]
        ft = sum(txns[a] for v in fl for a in v["accounts"])
        ff = sum(frauds[a] for v in fl for a in v["accounts"])
        prec = ff / ft if ft else 0.0
        rec = ff / total_fraud if total_fraud else 0.0
        lift = prec / base if base else 0.0
        print(f"{thr:>4} {len(fl):>8} {ft:>12} {prec:>9.1%} {rec:>7.1%} {lift:>5.1f}x")
    print("\nNOTE: score is label-free. Pick the threshold from this sweep, then confirm on a held-out time split.")


if __name__ == "__main__":
    main(sys.argv[1])
