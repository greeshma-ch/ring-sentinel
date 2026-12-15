"""Deterministic evidence for a flagged cluster: numbered facts, an exact score breakdown, the member table
and plain-language steps for a human reviewer. Nothing here calls a model; the AI narrative may only cite
the numbered facts produced here."""
from __future__ import annotations

from typing import Dict, List

from sentinel.entity_graph import MIN_CLUSTER_SIZE, WEIGHTS

RULE_NUMBERS = {2.0, 3.0, 100.0}  # link rule (2+ shared identifier types), minimum group size (3), score scale


def _g(x: float) -> str:
    return f"{x:g}"


def fact_list(v: dict) -> List[dict]:
    c = v.get("shared_identifier_counts", {})
    facts = [
        {"id": "F1", "label": "Accounts in the linked group", "value": v["size"], "display": str(v["size"]),
         "how": "Accounts in one connected group of the link graph"},
        {"id": "F2", "label": "Account pairs directly linked", "value": int(round(v["density"] * 100)),
         "display": f"{int(round(v['density'] * 100))}%",
         "how": "Linked pairs divided by all possible pairs in the group"},
        {"id": "F3", "label": "Identifier types shared per link (average)", "value": v["avg_shared_types"],
         "display": _g(v["avg_shared_types"]),
         "how": "For each link, how many of device / IP / email the two accounts share, averaged"},
        {"id": "F4", "label": "Payments made", "value": v["transactions"], "display": str(v["transactions"]),
         "how": "Successful charges from these accounts (charge.succeeded events)"},
        {"id": "F5", "label": "Total amount", "value": round(v["amount_minor"] / 100, 2),
         "display": f"${v['amount_minor'] / 100:.2f}", "how": "Sum of those charges"},
        {"id": "F6", "label": "Shared devices", "value": c.get("device", 0), "display": str(c.get("device", 0)),
         "how": "Distinct device IDs used by 2 or more accounts in the group"},
        {"id": "F7", "label": "Shared IP addresses", "value": c.get("ip", 0), "display": str(c.get("ip", 0)),
         "how": "Distinct IP addresses used by 2 or more accounts in the group"},
        {"id": "F8", "label": "Shared emails", "value": c.get("email", 0), "display": str(c.get("email", 0)),
         "how": "Distinct emails used by 2 or more accounts in the group"},
        {"id": "F9", "label": "Risk score (0 to 100)", "value": v["risk_score"], "display": _g(v["risk_score"]),
         "how": "Weighted score of group size, link density and shared identifiers; uses no fraud labels"},
    ]
    if v.get("span_seconds") is not None:
        secs = int(round(v["span_seconds"]))
        facts.append({"id": "F10", "label": "Seconds between first and last payment", "value": secs,
                      "display": str(secs), "how": "Latest minus earliest payment time across the group"})
    if v.get("threshold") is not None:
        facts.append({"id": "F11", "label": "Review threshold", "value": float(v["threshold"]),
                      "display": _g(float(v["threshold"])),
                      "how": "Groups scoring at or above this value are put in the review queue"})
    return facts


def score_breakdown(v: dict) -> dict:
    total_w = sum(WEIGHTS.values())
    size_f = min(v["size"] / 10, 1.0)
    weight_f = min(v["avg_shared_types"] / 3, 1.0)
    dens = v["density"]
    raw = [
        ("Group size", f"{v['size']} accounts (full credit at 10)", WEIGHTS["size"], size_f),
        ("Link density", f"{int(round(dens * 100))}% of possible pairs linked", WEIGHTS["density"], dens),
        ("Shared identifiers", f"{_g(v['avg_shared_types'])} types shared per link (full credit at 3)",
         WEIGHTS["shared_attrs"], weight_f),
    ]
    rows = [{"name": n, "detail": d, "points": round(100 * w * f / total_w, 1),
             "max": round(100 * w / total_w, 1)} for n, d, w, f in raw]
    return {"rows": rows, "total": v["risk_score"],
            "note": ("Rows are rounded to one decimal, so they can differ from the total by 0.1. This score measures "
             "how large and tightly linked the group is. On the Kaggle benchmark, precision rose by only about "
             "one percentage point between thresholds 40 and 90, so a higher score has not been shown to mean "
             "a higher chance of fraud.")}


def _plural(n: int, one: str, many: str) -> str:
    return one if n == 1 else many


def headline(v: dict) -> str:
    c = v.get("shared_identifier_counts", {})
    bits = []
    for key, one, many in (("device", "device", "devices"), ("ip", "IP address", "IP addresses"),
                           ("email", "email", "emails")):
        n = c.get(key, 0)
        if n:
            bits.append(f"{n} {_plural(n, one, many)}")
    shared = " and ".join(bits) if bits else "identifiers"
    return (f"{v['size']} accounts share {shared} · {int(round(v['density'] * 100))}% of pairs linked · "
            f"{v['transactions']} payments")


def template_narrative(v: dict) -> str:
    """Deterministic narrative that cites the same numbered facts the AI is asked to cite."""
    F = {f["id"]: f for f in fact_list(v)}
    bits = []
    for fid, one, many in (("F6", "shared device", "shared devices"),
                           ("F7", "shared IP address", "shared IP addresses"),
                           ("F8", "shared email", "shared emails")):
        n = F[fid]["value"]
        if n:
            bits.append(f"{n} {_plural(n, one, many)} [{fid}]")
    through = (", ".join(bits[:-1]) + " and " + bits[-1]) if len(bits) > 1 else (bits[0] if bits else "shared identifiers")
    s = [f"{F['F1']['display']} accounts [F1] are linked through {through}, and {F['F2']['display']} [F2] "
         f"of possible account pairs are directly linked.",
         f"They made {F['F4']['display']} payments [F4] totalling {F['F5']['display']} [F5]."]
    if "F10" in F:
        s.append(f"The first and last payments are {F['F10']['display']} seconds apart [F10].")
    last = f"The risk score is {F['F9']['display']} [F9]"
    if "F11" in F:
        last += f", at or above the review threshold of {F['F11']['display']} [F11]"
    s.append(last + ".")
    return " ".join(s)


def build_evidence(v: dict) -> dict:
    n = v["size"]
    ips = v.get("shared_identifiers", {}).get("ip", [])
    how = [
        "Two accounts are linked when they share at least 2 identifier types (device, IP address, email).",
        f"These {n} accounts form one connected group: {int(round(v['density'] * 100))}% of possible pairs are "
        f"directly linked, sharing {_g(v['avg_shared_types'])} identifier types per link on average.",
    ]
    if v.get("threshold") is not None:
        how.append(f"Flagged because the group has at least {MIN_CLUSTER_SIZE} accounts and its score "
                   f"{_g(v['risk_score'])} is at or above the review threshold {_g(float(v['threshold']))}.")
    verify = [
        "Cross-check the member table against the PaymentIntent metadata in Stripe (device_id, client_ip): "
        "the shared values should match.",
        (f"Approving adds only these shared IP addresses to the Radar list: {', '.join(ips)}." if ips
         else "No shared IP address was found, so approving will not change Radar."),
        "Shared IPs can belong to innocent networks (offices, mobile carriers). Rejecting changes nothing.",
    ]
    return {"headline": headline(v), "how_caught": how, "facts": fact_list(v),
            "breakdown": score_breakdown(v), "members": v.get("members", []),
            "will_add": ips, "verify": verify}
