"""Nonsecret GUI generation lease. Does not create a native connection or send."""
import fcntl
import json
import os
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

CHIEF = '01a1024e-59d3-759b-bd36-ff88ecba600e'
CORE = 'cD6uUqpzXQl3n3iU'

class LeaseStore:
    def __init__(self, root, clock=time.time):
        self.root = Path(root)
        self.clock = clock

    @contextmanager
    def locked(self):
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (self.root / 'lease.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def read(self):
        try:
            row = json.loads((self.root / 'lease.json').read_text())
            if row['target_chief_id'] != CHIEF or row['core_workflow_id'] != CORE:
                raise ValueError('foreign_target_or_core')
            uuid.UUID(row['generation'])
            return row
        except FileNotFoundError:
            return None

    def save(self, row):
        temp = self.root / 'lease.json.tmp'
        with temp.open('w') as f:
            os.chmod(temp, 0o600)
            json.dump(row, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, self.root / 'lease.json')

    def update(self, op, generation):
        uuid.UUID(generation)
        now = self.clock()
        with self.locked():
            row = self.read()
            if op == 'launch':
                # Repeated launch of the SAME generation must not reopen a closed lease.
                if row and row['generation'] == generation:
                    return row
                row = dict(generation=generation, target_chief_id=CHIEF,
                           core_workflow_id=CORE, started_at=now,
                           expires_at=now + 75, open=True)
            elif op in ('renew', 'close'):
                if not row or row['generation'] != generation or not row['open']:
                    raise ValueError('stale_or_closed_generation')
                if row['expires_at'] <= now:
                    raise ValueError('expired_generation')
                row['open'] = op != 'close'
                row['expires_at'] = now + 75 if row['open'] else now
            else:
                raise ValueError('unknown_operation')
            self.save(row)
            return row

    def status(self, generation=None):
        with self.locked():
            row = self.read()
            alive = bool(row and row['open'] and row['expires_at'] > self.clock()
                         and (generation is None or generation == row['generation']))
            return dict(gui_alive=alive, generation=row['generation'] if row else None,
                        target_chief_id=CHIEF, core_workflow_id=CORE,
                        dispatcher_verified=False, send_available=False,
                        connection_state='disconnected')

def hook_output(event, status):
    # Hooks can guide an existing trusted turn; they cannot wake an idle chat.
    if not status['gui_alive']:
        return {'continue': True}
    reason = ('Biggy GUI lease is live. Use existing n8n Core cD6uUqpzXQl3n3iU '
              'and reviewed hosted outbox dispatcher in this trusted session; '
              'preserve journal no-resend guards. Do not spawn an external native client.')
    if event == 'SessionStart':
        return {'hookSpecificOutput': {'hookEventName': event, 'additionalContext': reason}}
    if event == 'Stop':
        return {'decision': 'block', 'reason': reason}
    raise ValueError('unsupported_event')

if __name__ == '__main__':
    import sys
    # Explicit state directory: never read desktop-session metadata or credentials.
    store = LeaseStore(sys.argv[1])
    msg = json.load(sys.stdin)
    if msg.get('hook_event_name') in ('SessionStart', 'Stop'):
        result = hook_output(msg['hook_event_name'], store.status())
    elif msg.get('op') == 'status':
        result = store.status(msg.get('generation'))
    else:
        result = store.update(msg['op'], msg['generation'])
    print(json.dumps(result))
