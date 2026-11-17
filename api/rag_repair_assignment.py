"""Read-only, exact-card projection of the existing HAL Codex lifecycle feed.

No dispatch, task mutation, credentials, native claims or new network route.
Assignment is distinct from ingest success and continuous process liveness.
"""
from datetime import datetime, timezone, timedelta
import json, math, re, threading, time
from urllib.request import urlopen

FEED_URL = 'http://192.168.0.13:8088/json/kanban_status.json'
TERMINAL = frozenset(('archived', 'complete', 'completed', 'done'))
THREAD = '01a17980-ce1b-752e-854e-180d13e080ce'
LOCK = threading.Lock()
_CACHE = None
_CACHE_AT = 0.0

def stamp(value):
    if not isinstance(value, str):
        raise ValueError('timestamp unavailable')
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if parsed.tzinfo is None:
        raise ValueError('unqualified clock')
    return parsed.astimezone(timezone.utc)

def unavailable(reason, now=None):
    now = now or datetime.now(timezone.utc)
    return dict(schema='rag.repair-assignment.v1', state='unavailable', qualified=False,
                card_id=None, observed_at=now.isoformat(), reason=reason)

def qualify(feed, now=None):
    now = now or datetime.now(timezone.utc)
    try:
        if not isinstance(feed, dict) or feed.get('schema') != 'kanban_bridge_v1' or feed.get('observed') is not True or feed.get('board') != 'fleet-coordination':
            return unavailable('feed_unqualified', now)
        updated = stamp(feed.get('updated'))
        if not 0 <= (now - updated).total_seconds() <= 150:
            return unavailable('feed_stale_or_future', now)
        columns = feed.get('columns')
        if not isinstance(columns, list) or any(not isinstance(c, dict) or not isinstance(c.get('tasks'), list) for c in columns):
            return unavailable('inventory_unqualified', now)
        all_rows = [row for col in columns for row in col['tasks'] if isinstance(row, dict)]
        # Native closed status excludes historical projections; it never proves activity.
        rows = [row for row in all_rows if row.get('external_worker_thread_id') == THREAD
                and isinstance(row.get('source_status'), str)
                and row['source_status'].lower() not in TERMINAL]
        if len(rows) != 1:
            return unavailable('current_worker_card_missing_or_duplicate', now)
        row = rows[0]
        card = row.get('id')
        receipt = row.get('external_worker_identity_receipt_sha256')
        if (not isinstance(card, str) or not re.fullmatch(r't_[0-9a-f]{8}', card)
                or sum(r.get('id') == card for r in all_rows) != 1
                or not row.get('source_status')
                or row.get('external_worker_identity_source') != 'HAL_reporting_registry'
                or not isinstance(receipt, str) or not re.fullmatch(r'[0-9a-f]{64}', receipt)):
            return unavailable('current_registry_binding_unqualified', now)
        expected = dict(external_worker_kind='codex', external_worker_host='SMEDLEY',
                        external_worker_thread_id=THREAD, external_worker_host_verified=True,
                        external_lifecycle_valid=True, external_lifecycle_stale=False,
                        external_lifecycle_revision_conflict=False, external_lifecycle_provenance='Codex operation')
        if any(type(row.get(k)) is not type(v) or row[k] != v for k, v in expected.items()) or row.get('external_worker_identity_error'):
            return unavailable('binding_or_lifecycle_unqualified', now)
        revision, source_age = row.get('external_lifecycle_revision'), row.get('external_lifecycle_source_age_s')
        lifecycle_at = stamp(row.get('external_lifecycle_updated_at'))
        if type(revision) is not int or revision < 1 or type(source_age) not in (int, float) or not math.isfinite(source_age) or source_age < 0 or lifecycle_at > now:
            return unavailable('lifecycle_clock_or_revision_unqualified', now)
        state = row.get('external_lifecycle_state')
        if state not in ('Active', 'Scheduled', 'Complete', 'Archived'):
            return unavailable('worker_paused_or_state_unknown', now)
        return dict(schema='rag.repair-assignment.v1', state='assigned' if state == 'Active' else 'unassigned',
                    qualified=True, card_id=card, binding_source='HAL_reporting_registry',
                    binding_policy='unique_current_worker_card', binding_receipt_sha256=receipt, worker_kind='codex', host='SMEDLEY', thread_id=THREAD,
                    observed_at=now.isoformat(), valid_until=min(now + timedelta(seconds=15), updated + timedelta(seconds=150)).isoformat(),
                    feed_updated_at=updated.isoformat(), lifecycle_updated_at=lifecycle_at.isoformat(),
                    revision=revision, evidence='reviewed_external_lifecycle', ingestion_success_inferred=False)
    except (ValueError, TypeError, OverflowError):
        return unavailable('feed_schema_or_clock_invalid', now)

def fetch_feed():
    # Fixed registrar-confirmed published route; never accepts a caller URL.
    with urlopen(FEED_URL, timeout=0.8) as response:
        if response.status != 200:
            raise ValueError('feed unavailable')
        raw = response.read(2_000_001)
    if len(raw) > 2_000_000:
        raise ValueError('feed too large')
    return json.loads(raw)

def snapshot():
    global _CACHE, _CACHE_AT
    now = datetime.now(timezone.utc)
    tick = time.monotonic()
    if _CACHE is not None and 0 <= tick - _CACHE_AT < 5:
        if _CACHE.get('state') == 'unavailable' or stamp(_CACHE['valid_until']) > now:
            return dict(_CACHE)
    if not LOCK.acquire(blocking=False):
        return unavailable('assignment_refresh_in_progress', now)
    try:
        try:
            result = qualify(fetch_feed(), now)
        except Exception:
            result = unavailable('assignment_feed_unavailable', now)
        _CACHE, _CACHE_AT = result, tick
        return dict(result)
    finally:
        LOCK.release()
