"""Radar value-list enforcement. Plain REST (no SDK) so it works across Stripe SDK versions."""
from __future__ import annotations

import os
import time
from typing import Any, Dict, List

import uuid

import requests

URL = "https://api.stripe.com/v1/radar/value_list_items"


def add_ips(ips: List[str], list_id: str, api_key: str, idem_prefix: str, http=requests) -> List[Dict[str, Any]]:
    out = []
    for ip in ips:
        r = http.post(URL, auth=(api_key, ""), data={"value_list": list_id, "value": ip},
                      headers={"Idempotency-Key": f"{idem_prefix}-{ip}"}, timeout=15)
        if r.status_code == 200:
            body = r.json()
            created = body.get("created")
            # Stripe replays the saved response when an idempotency key is reused (for about 24h).
            # An item created well before this request means nothing new was written.
            if isinstance(created, (int, float)) and time.time() - created > 120:
                out.append({"ip": ip, "result": "already_present", "item": body.get("id")})
            else:
                out.append({"ip": ip, "result": "added", "item": body.get("id")})
            continue
        try:
            err = r.json().get("error", {})
        except Exception:
            err = {}
        if err.get("code") == "resource_already_exists" or "already exists" in str(err.get("message", "")).lower():
            out.append({"ip": ip, "result": "already_present"})
        else:
            out.append({"ip": ip, "result": "error", "status": r.status_code,
                        "message": err.get("message", r.text[:200])})
    return out


def default_enforcer():
    list_id = os.environ.get("RADAR_IP_LIST_ID", "")
    api_key = os.environ.get("STRIPE_SECRET_KEY", "")

    def enforce(cluster_key: str, ips: List[str]) -> List[Dict[str, Any]]:
        if not ips:
            return []
        if not list_id or not api_key:
            return [{"ip": ip, "result": "error", "message": "RADAR_IP_LIST_ID / STRIPE_SECRET_KEY not set"} for ip in ips]
        return add_ips(ips, list_id, api_key, f"sentinel-{cluster_key}-{uuid.uuid4().hex[:12]}")

    return enforce
