"""Brief adapters: passive HAL dashboard feeds (existing HTTP routes only)."""
from __future__ import annotations

import asyncio
import os
from datetime import datetime, timezone

from api.pa_brief_preview import PassiveAdapter
from api.pa_brief_hal_sections import project_hal_oura, project_hal_silver


def _hal_feed_path(rel: str) -> str:
    """Use existing WebUI HAL transport; base from env when set."""
    base = os.environ.get("BIGGY_HAL_DASHBOARD_BASE", "").strip()
    if not base:
        from api.biggy_pa_sources import _HAL_FEED_BASE  # approved fleet default

        base = _HAL_FEED_BASE
    return f"{base.rstrip('/')}/{rel.lstrip('/')}"


def _fetch_json(rel: str) -> dict:
    from api.biggy_pa_sources import _weather_json

    payload = _weather_json(_hal_feed_path(rel), timeout=2.5)
    if not isinstance(payload, dict):
        raise ValueError("hal json object required")
    return payload


def hal_silver_adapter(profile: str):
    async def read():
        try:
            fetched = datetime.now(timezone.utc)
            feed = await asyncio.to_thread(_fetch_json, "silver_status.json")
            return project_hal_silver(feed, fetched_at=fetched)
        except Exception:
            return {
                "state": "unavailable",
                "reason": "hal_silver_feed_unqualified",
                "coverage": {"complete": False},
                "rows": [],
            }

    return PassiveAdapter("silver", profile, "hal-dashboard-silver-v1", read, max_age_seconds=900)


def hal_oura_adapter(profile: str):
    async def read():
        try:
            fetched = datetime.now(timezone.utc)
            envelope = await asyncio.to_thread(
                _fetch_json, "HAL_HA_Glass/fixtures/cache/oura_last_good.json"
            )
            return project_hal_oura(envelope, fetched_at=fetched)
        except Exception:
            return {
                "state": "unavailable",
                "reason": "hal_oura_cache_unqualified",
                "coverage": {"complete": False},
                "rows": [],
            }

    return PassiveAdapter(
        "oura", profile, "hal-dashboard-oura-v1", read, max_age_seconds=900, owner_summary_admitted=True
    )


def hal_owner_feed_adapters(profile: str):
    return (hal_silver_adapter(profile), hal_oura_adapter(profile))
