"""Bounded read-only probes for trusted local managed-service registrations.

No subprocess, state writes, remote hosts, credential injection or HTTP redirects.
Application success is scoped to the evidence actually tested.
"""
from __future__ import annotations
import datetime as dt
import json
import math
from pathlib import Path
import time
import urllib.request
import urllib.error
import urllib.parse


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError('Health probe redirect refused')


def read_json(path):
    with Path(path).open('rb') as stream:
        raw = stream.read(2097153)
    if len(raw) > 2097152:
        raise ValueError('Health evidence exceeds bounded read size')
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError('Health evidence is not an object')
    return data


def age_seconds(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        stamp = value
    elif isinstance(value, str):
        parsed = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
        if parsed.tzinfo is None:
            raise ValueError('Evidence timestamp has no timezone')
        stamp = parsed.timestamp()
    else:
        raise ValueError('Evidence timestamp missing')
    if not math.isfinite(stamp):
        raise ValueError('Invalid evidence timestamp')
    age = time.time() - stamp
    if age < -5:
        raise ValueError('Evidence timestamp is in the future')
    return round(age, 1)


def probe(spec):
    kind = spec['kind']
    if kind in ('http_json', 'http_text', 'http_file_prefix'):
        url = urllib.parse.urlsplit(spec['url'])
        if url.scheme != 'http' or url.hostname != '127.0.0.1' or url.username or url.password or url.fragment or url.query:
            raise ValueError('Only credential-free loopback health URLs are allowed')
        with urllib.request.build_opener(NoRedirect).open(spec['url'], timeout=1.5) as response:
            raw = response.read(1024 if kind == 'http_file_prefix' else 131073)
        if len(raw) > 131072:
            raise ValueError('Health response exceeds bounded read size')
        if kind == 'http_text':
            if raw.decode('utf-8').strip() != spec['expect_text']:
                raise ValueError('Unexpected health response text')
            return 'healthy', spec['summary'], {'source': spec['url'], 'checked_at': dt.datetime.now(dt.timezone.utc).isoformat()}
        if kind == 'http_file_prefix':
            with Path(spec['compare_path']).open('rb') as source:
                expected = source.read(1024)
            if not expected or raw[:len(expected)] != expected:
                raise ValueError('Served file prefix does not match local mounted source')
            return 'healthy', spec['summary'], {'source': spec['url'], 'matched_prefix_bytes': len(expected)}
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError('Health response is not an object')
        for key, expected in spec.get('expect', {}).items():
            if key not in data or type(data[key]) is not type(expected) or data[key] != expected:
                raise ValueError('Health assertion failed: ' + key)
        for key in spec.get('nonempty_lists', []):
            if not isinstance(data.get(key), list) or not data[key]:
                raise ValueError('Healthy list missing or empty: ' + key)
        if not spec.get('expect') and not spec.get('nonempty_lists'):
            raise ValueError('Probe has no application health assertions')
        return 'healthy', spec['summary'], {'source': spec['url'], 'checked_at': dt.datetime.now(dt.timezone.utc).isoformat()}
    if kind in ('json_file', 'project_review', 'cursor_bridge', 'dashboard_feed'):
        data = read_json(spec['path'])
        age = age_seconds(data.get(spec['timestamp']))
        evidence = {'source': spec['path'], 'age_seconds': age, 'reported_state': data.get('state') or data.get('status')}
        if kind == 'json_file' and data.get('status') in ('error', 'failed', 'degraded'):
            return 'failing', 'Evidence reports application error', evidence
        if age > spec.get('max_age_seconds', 120):
            return 'stale', 'Evidence heartbeat is stale', evidence
        for key, expected in spec.get('expect', {}).items():
            if data.get(key) != expected:
                return 'failing', 'Evidence reports failure: ' + key, evidence
        if kind == 'dashboard_feed':
            rag = data.get('rag_jarvis_kb') or {}
            project = (rag.get('watcher_details') or {}).get('project') or {}
            evidence['project_source'] = project.get('source')
            evidence['reported_rag_state'] = rag.get('state')
            if project.get('source') != 'project-review':
                return 'degraded', 'Dashboard still uses retired project heartbeat', evidence
            if rag.get('state') == 'ALARM':
                return 'degraded', 'Fresh dashboard; current RAG receipts require review', evidence
            if rag.get('state') not in ('INACTIVE', 'ACTIVE'):
                return 'unverified', 'Dashboard RAG outcome unknown', evidence
        if kind == 'project_review':
            receipts = read_json(spec['receipts'])
            counts = {}
            for value in receipts.values():
                if isinstance(value, dict):
                    state = str(value.get('state', 'unknown'))
                    counts[state] = counts.get(state, 0) + 1
            evidence['receipt_states'] = counts
            if counts.get('FAILED') or counts.get('NEEDS_REVIEW'):
                return 'degraded', 'Root ready; stored receipts require review', evidence
        if kind == 'cursor_bridge':
            log = Path(spec['log'])
            with log.open('rb') as stream:
                stream.seek(max(0, log.stat().st_size - 65536))
                tail = stream.read().decode('utf-8', 'replace')
            if time.time() - log.stat().st_mtime < spec.get('max_age_seconds', 120) and 'skip malformed work order' in tail:
                return 'degraded', 'Bridge checkpoint fresh; malformed work orders skipped', evidence
        return spec.get('success_state', 'healthy'), spec['summary'], evidence
    raise ValueError('Unsupported registered health probe')


def observe(service, row, errors):
    review = service.get('verification', {})
    row.update(verification=review, health_state='unverified', health_evidence=None,
               health_limitation=review.get('blocker') or review.get('limitation'))
    spec = service.get('health_probe')
    if not spec and not review:
        return
    if not spec:
        row['health_state'] = review.get('classification', 'unverified')
        row['application_status'] = review.get('finding', 'Unverified: no safe application evidence')
        return
    try:
        state, summary, evidence = probe(spec)
        row.update(health_state=state, health_evidence=evidence, application_status=summary)
        if state in ('failing', 'stale', 'degraded'):
            errors.append(summary)
    except urllib.error.HTTPError as exc:
        row.update(health_state='failing' if 500 <= exc.code < 600 else 'unverified', application_status='Health endpoint returned HTTP ' + str(exc.code))
        errors.append('Health observation: HTTP ' + str(exc.code) + ' ' + str(exc.reason))
    except (OSError, ValueError, TypeError, KeyError) as exc:
        row.update(health_state='unverified', application_status='Health probe unavailable or failed')
        errors.append('Health observation: ' + str(exc))
