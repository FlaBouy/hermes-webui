"""Automatic S26 ECG pickup (Rick 2026-11-22: every Health reading downloads automatically).

Asks Phantom on the S26 (POST /ecg/pull over the Phantom link, no adb) to run Samsung Health Monitor's
"Download data" and return the ECG CSVs newer than the last pickup, then stores new recordings through the
existing ECG store intake. Health Monitor writes the LOCAL END time with no zone; each recording is stored with
its exact START time and Central offset, matching the S26 imports made on 2026-11-22.

Run: python3 -m api.phone_health.ecg_auto   (launchd ai.biggy.health-ecg-pull, every 15 minutes)
"""
import csv, io, json, os, sqlite3, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path('/Users/rick/.hermes/profiles/biggy/webui-state/phone-health-private')
STATE = ROOT / 'ecg-auto-v1.json'
ZONE = ZoneInfo('America/Chicago')


def _state():
    try:
        return json.loads(STATE.read_text())
    except (OSError, ValueError):
        return {'since': '20261121035354'}   # newest S26 ECG already imported by hand on 2026-11-22


def _save(state):
    tmp = STATE.with_suffix('.tmp')
    tmp.write_text(json.dumps(state, indent=1)); os.chmod(tmp, 0o600); os.replace(tmp, STATE)


def _normalise(text):
    """Health Monitor CSV -> same CSV with exact start time (+offset) and no name/birth date."""
    rows = list(csv.reader(io.StringIO(text.lstrip('﻿'))))
    created = next(r[1] for r in rows if r and r[0] == 'Created time')
    samples = sum(1 for r in rows[14:] if len(r) == 1 and r[0].strip())
    end_local = datetime.strptime(created.strip(), '%Y-%m-%d %H:%M:%S').replace(tzinfo=ZONE)
    start = end_local - timedelta(seconds=round(samples / 500))
    out = io.StringIO(); w = csv.writer(out, lineterminator='\n')
    for r in rows:
        if r and r[0] == 'Created time': r = ['Created time', start.isoformat(sep=' ')]
        elif r and r[0] in ('Name', 'Date of birth'): r = [r[0], '']
        w.writerow(r)
    return out.getvalue().encode(), start.astimezone(timezone.utc)


def run():
    from api.phantom_watch import _link, LinkError
    from api.phone_health.store import Identity
    from api.phone_health import ecg_store
    state = _state()
    state['last_attempt'] = datetime.now(timezone.utc).isoformat()
    try:
        reply = _link('POST', '/ecg/pull', {'since': state['since'], 'download': True}, timeout=90)
    except LinkError as e:
        state['last_state'] = 'link_unavailable: ' + str(e); _save(state); return state
    state['last_state'] = reply.get('state') or reply.get('download') or ('ok' if reply.get('ok') else 'error')
    owner = sqlite3.connect('file:' + str(ROOT / 'health.sqlite3') + '?mode=ro', uri=True).execute('select owner from admission limit 1').fetchone()[0]
    who = Identity(owner, None)
    known = [datetime.fromisoformat(r['recorded_at']) for r in ecg_store.catalog(ROOT, who)['recordings'] if r.get('recorded_at')]
    added = 0
    for f in reply.get('files') or []:
        try:
            raw, start = _normalise(f['csv'])
            if not any(abs((start - k).total_seconds()) <= 2 for k in known):
                ecg_store.ingest(ROOT, who, raw); known.append(start); added += 1
            state['since'] = max(state['since'], f['name'][:14])
        except Exception as e:  # one bad file never blocks the rest
            state.setdefault('rejected', []).append(f.get('name', '?') + ': ' + type(e).__name__)
            state['rejected'] = state['rejected'][-10:]
    state['added_last_run'] = added
    if reply.get('ok'): state['last_ok'] = state['last_attempt']
    _save(state)
    return state


if __name__ == '__main__':
    sys.path.insert(0, '/Users/rick/hermes-webui')
    print(json.dumps(run()))
