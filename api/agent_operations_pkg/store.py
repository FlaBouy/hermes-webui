"""Reuse Workspace's existing local activity ledger. No schema or DB creation."""
import json
from contextlib import contextmanager
from datetime import datetime, timezone

KIND = 'agent_operations_v1'


class ActivityObservations:
    def __init__(self, connection):
        self.connection = connection

    @contextmanager
    def transaction(self):
        self.connection.execute('BEGIN IMMEDIATE')
        try:
            yield
            self.connection.execute('COMMIT')
        except BaseException:
            self.connection.execute('ROLLBACK')
            raise

    def events(self):
        return [json.loads(row[0]) for row in self.connection.execute(
            'SELECT after_json FROM activity WHERE entity_type=? ORDER BY seq', (KIND,))]

    def append(self, event):
        self.connection.execute(
            'INSERT INTO activity(entity_type,entity_id,at,actor,action,before_json,after_json) '
            'VALUES(?,?,?,?,?,NULL,?)',
            (KIND, event['entity_id'], datetime.fromtimestamp(event['at_ms']/1000, timezone.utc).isoformat(),
             'agent_operations_observer', event['kind'], json.dumps(event, allow_nan=False)))
