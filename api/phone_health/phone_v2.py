"""S26 (selected phone) daily series for the full-Health tabs (2026-11-22).

Reads the same private stores the Health charts use (current phone plus retained previous-phone
history), and reduces them to one value per America/Chicago day for the requested range.
Read-only: never creates storage, never changes admissions.
"""
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ZONE = ZoneInfo("America/Chicago")
# name: (store metric, unit, reducer, day basis)
SERIES = {
    "s26_sleep_duration": ("samsung_sdk_sleep_duration", "s", "max", "end"),
    "s26_sleep_score": ("samsung_sdk_sleep_score", "score / 100", "max", "end"),
    "s26_energy_score": ("samsung_sdk_energy_score", "score / 100", "last", "start"),
    "s26_steps": ("samsung_sdk_steps", "steps", "sum", "start"),
    "s26_active_calories": ("samsung_sdk_active_calories", "kcal", "sum", "start"),
    "s26_active_time": ("samsung_sdk_active_time", "s", "sum", "start"),
    "s26_skin_temperature": ("samsung_sdk_skin_temperature", "°C", "mean", "start"),
    "s26_hr_avg": ("phone_current_hr", "bpm", "mean", "start"),
    "s26_hr_min": ("phone_current_hr", "bpm", "min", "start"),
    "s26_spo2": ("oxygen_saturation", "%", "mean", "start"),
    "s26_bp_systolic": ("samsung_sdk_blood_pressure", "mmHg", "last_sys", "start"),
    "s26_bp_diastolic": ("samsung_sdk_blood_pressure", "mmHg", "last_dia", "start"),
}


def _day(stamp):
    try:
        return datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone(ZONE).date()
    except (ValueError, AttributeError):
        return None


def _reduce(kind, values):
    if kind == "sum": return sum(values)
    if kind == "max": return max(values)
    if kind == "min": return min(values)
    if kind == "mean": return sum(values) / len(values)
    return values[-1]  # last / last_sys / last_dia (values are time ordered)


def collect(root, owner, end_day, days):
    """Return {"series": {name: {"unit", "points": [{"day","value"}]}}, "sources": [...]}."""
    from .store import Store, Identity
    from datetime import timezone
    root = Path(root)
    who = Identity(owner, None)
    now = datetime.now(timezone.utc)
    lanes, sources = [], []
    try:
        if (root / "health.sqlite3").exists():
            store = Store(root)
            try:
                out = store.display(who, now); lanes += out["series"]; sources += out["sources"]
            finally:
                store.close()
        direct = root / "samsung-direct"
        if direct.exists():
            from .samsung_store import SamsungStore
            store = SamsungStore(direct)
            try:
                out = store.display(who, now); lanes += out["series"]; sources += out["sources"]
            finally:
                store.close()
    except Exception:
        return {"state": "unavailable", "series": {}, "sources": []}
    start_day = end_day - timedelta(days=days - 1)
    result = {}
    for name, (metric, unit, kind, basis) in SERIES.items():
        buckets = {}
        for lane in lanes:
            # Current phone first; a previous phone's readings fill only days the current phone lacks.
            if lane.get("metric") != metric:
                continue
            previous = lane.get("previous_phone") is True
            for point in sorted(lane.get("points", []), key=lambda p: p.get("measured_at", "")):
                day = _day(point.get("measurement_end_at") if basis == "end" and point.get("measurement_end_at") else point.get("measured_at"))
                if not day or day > end_day:
                    continue
                value = point.get("value")
                if kind == "last_sys": value = value.get("systolic") if isinstance(value, dict) else None
                elif kind == "last_dia": value = value.get("diastolic") if isinstance(value, dict) else None
                if not isinstance(value, (int, float)):
                    continue
                buckets.setdefault(day, {}).setdefault(previous, []).append(float(value))
        points, latest = [], None
        for day in sorted(buckets):
            values = buckets[day].get(False) or buckets[day].get(True)
            whole = unit in ("score / 100", "steps", "kcal", "bpm", "s", "mmHg")
            entry = {"day": day.isoformat(), "value": round(_reduce(kind, values)) if whole else round(_reduce(kind, values), 1)}
            latest = entry  # newest reading on disk, shown on tiles even when older than the chart range
            if day >= start_day:
                points.append(entry)
        # Same series shape as the Oura trends, so the tab charts draw them unchanged.
        from statistics import median
        result[name] = {"unit": unit, "points": points, "coverage": {"valid": len(points), "days": days},
                        "trend": {"method": "median", "version": "daily-median-v1", "value": median([p["value"] for p in points])}
                        if points and len(points) >= days * .7 else None,
                        "baseline": None, "latest": latest}
    summary = [{"label": s.get("label"), "state": s.get("state"), "last_sync_at": s.get("last_sync_at")} for s in sources]
    return {"state": "available", "series": result, "sources": summary}
