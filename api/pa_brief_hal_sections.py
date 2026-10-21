"""Project existing HAL dashboard passive JSON into Brief source rows (no new providers)."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math
import re
from typing import Any

from .pa_oura_summary_contract import CONTRACT as OURA_SUMMARY_CONTRACT, METRICS as _OURA_DATA_ALLOW


def _aware_iso(value: str) -> datetime:
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        raise ValueError("aware clock required")
    return stamp.astimezone(timezone.utc)


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def project_hal_silver(feed: dict, *, fetched_at: datetime) -> dict:
    """SI=F futures proxy from silver_status.json — not true spot XAG/USD."""
    if not isinstance(feed, dict):
        raise ValueError("hal silver payload required")
    spot = _number(feed.get("spot"))
    unit = str(feed.get("unit") or "USD/ozt").strip()[:32]
    source = str(feed.get("source") or "").strip()[:32]
    updated = feed.get("updated")
    if spot is None or not source:
        raise ValueError("hal silver spot/source required")
    if source.upper() == "SI=F":
        instrument = "futures_proxy"
        instrument_note = "SI=F futures proxy; not regulated spot XAG/USD."
    else:
        instrument = "dashboard_reference"
        instrument_note = f"source={source}; instrument qualification not asserted."
    collector_observed = None
    if isinstance(updated, str) and updated.strip():
        collector_observed = _aware_iso(updated.strip())
    collector_clock = collector_observed.isoformat() if collector_observed else None
    change = _number(feed.get("change"))
    pct = _number(feed.get("pct"))
    parts = [
        f"Silver {instrument}: {spot:g} {unit}",
        instrument_note,
        "Provider exchange quote time unknown on this feed.",
    ]
    if collector_clock:
        parts.append(f"HAL dashboard collector updated {collector_clock} (not provider quote time).")
    if change is not None and pct is not None:
        parts.append(f"Session change {change:+.2f} ({pct:+.2f}%).")
    text = " ".join(parts)
    rows = [{"kind": "fact", "source_id": "hal:silver_status.json", "text": text}]
    coverage = {
        "complete": True,
        "collection_success": True,
        "scope": "hal_passive_dashboard_feed",
        "instrument": instrument,
        "source_symbol": source,
        "unit": unit,
        "provider_quote_time": "unknown",
        "collector_updated_at": collector_clock,
        "gaps": [],
    }
    revision = hashlib.sha256(
        json.dumps({"feed": feed, "fetched_at": fetched_at.isoformat()}, sort_keys=True).encode()
    ).hexdigest()
    return {
        "state": "verified",
        "observation_kind": "source",
        "observed_at": collector_observed or fetched_at,
        "fetched_at": fetched_at,
        "revision": revision,
        "rows": rows,
        "coverage": coverage,
    }


def project_hal_oura(envelope: dict, *, fetched_at: datetime) -> dict:
    """glass_oura_v1 cache summary — allowlisted metrics only."""
    if not isinstance(envelope, dict) or envelope.get("schema") != "glass_oura_v1":
        raise ValueError("glass_oura_v1 envelope required")
    if envelope.get("mock") is not False:
        raise ValueError("oura mock rejected")
    if envelope.get("error") not in (None, ""):
        raise ValueError("oura cache error present")
    state = str(envelope.get("state") or "").strip().lower()
    if state not in {"ok", "stale"}:
        raise ValueError("oura cache state unqualified")
    cache_clock = envelope.get("observed_at") or envelope.get("updated")
    if not isinstance(cache_clock, str) or not cache_clock.strip():
        raise ValueError("oura cache observation clock required")
    observed_at = _aware_iso(cache_clock.strip())
    payload = envelope.get("payload")
    if not isinstance(payload, dict) or payload.get("available") is not True:
        raise ValueError("oura unavailable")
    if payload.get("authorized") is not True:
        raise ValueError("oura unauthorized")
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ValueError("oura data missing")
    rows = []
    for key in sorted(_OURA_DATA_ALLOW):
        if key not in data:
            continue
        value = data[key]
        if value is None or isinstance(value, bool) or (isinstance(value, (int, float)) and not math.isfinite(value)):
            continue
        if isinstance(value, (int, float)) and key.endswith("_score"):
            text = f"Oura {key.replace('_', ' ')}: {value}; metric sample clock unknown; cache observed {observed_at.isoformat()}."
        elif isinstance(value, (int, float)) and key == "current_hr":
            text = f"Oura current HR sample: {value} bpm; sample clock unknown; cache observed {observed_at.isoformat()}."
        elif isinstance(value, str) and key == "sleep_night_ended":
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()):
                continue
            text = f"Oura sleep night ended {value.strip()}; cache observed {observed_at.isoformat()}."
        elif isinstance(value, (int, float)):
            text = f"Oura {key}: {value}; cache observed {observed_at.isoformat()}."
        else:
            continue
        rows.append({"kind": "fact", "source_id": f"hal:oura:{key}", "text": text})
    if not rows:
        raise ValueError("oura allowlisted summary empty")
    coverage = {
        "complete": state == "ok",
        "collection_success": True,
        "scope": "hal_passive_oura_cache",
        "summary_contract": OURA_SUMMARY_CONTRACT,
        "cache_authorized": True,
        "cache_mock": False,
        "cache_observed_at": observed_at.isoformat(),
        "metric_sample_clocks": "unknown",
        "gaps": (["cache_stale"] if state == "stale" else []),
    }
    revision = hashlib.sha256(
        json.dumps({"envelope": envelope, "fetched_at": fetched_at.isoformat()}, sort_keys=True).encode()
    ).hexdigest()
    return {
        "state": "verified" if state == "ok" else "stale",
        "observation_kind": "source",
        "observed_at": observed_at,
        "fetched_at": fetched_at,
        "revision": revision,
        "rows": rows,
        "coverage": coverage,
    }
