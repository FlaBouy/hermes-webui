"""Owner-session extension of existing authoritative Workspace database.

Existing app enforces owner session before construction. Schema9 migration owns
stable authority identity/receipts. Model/client identity never selects authority.
"""
from __future__ import annotations
import hashlib
import json
import sqlite3
import uuid
from biggy_workspace.store import WorkspaceStore, ConflictError, ValidationError, _row_to_task, _row_to_project


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False, ensure_ascii=False)


class _NestedTransaction:
    """Run unchanged WorkspaceStore transaction inside authority's outer transaction."""
    def __init__(self, conn): self.conn = conn
    def execute(self, sql, args=()):
        if sql == 'BEGIN IMMEDIATE': return self.conn.execute('SAVEPOINT workspace_record')
        if sql == 'COMMIT': return self.conn.execute('RELEASE workspace_record')
        if sql == 'ROLLBACK':
            self.conn.execute('ROLLBACK TO workspace_record')
            return self.conn.execute('RELEASE workspace_record')
        return self.conn.execute(sql, args)


class WorkspaceAuthority:
    FIELDS = {
        'workspace_task': {'title', 'notes', 'priority', 'status', 'due_on', 'project_id', 'scheduled_start', 'scheduled_end', 'all_day', 'mail_source'},
        'workspace_project': {'name', 'status', 'notes'},
    }
    def __init__(self, conn):
        row=conn.execute('SELECT binding FROM workspace_authority WHERE singleton=1').fetchone()
        if not row or not isinstance(row[0],str) or not row[0].startswith('workspace:'):raise PermissionError('Formal Workspace authority migration required')
        self.conn,self.binding,self.actor=conn,row[0],'owner-session'

    def catalog(self, *, limit=100, offset=0):
        if type(limit) is not int or not 1 <= limit <= 200 or type(offset) is not int or offset < 0:
            raise ValidationError('limit must be 1..200; offset nonnegative integer')
        tasks = self.conn.execute('SELECT * FROM tasks WHERE deleted_at IS NULL ORDER BY id LIMIT ? OFFSET ?', (limit, offset)).fetchall()
        projects = self.conn.execute('SELECT * FROM projects WHERE deleted_at IS NULL ORDER BY id LIMIT ? OFFSET ?', (limit, offset)).fetchall()
        task_count = self.conn.execute('SELECT count(*) FROM tasks WHERE deleted_at IS NULL').fetchone()[0]
        project_count = self.conn.execute('SELECT count(*) FROM projects WHERE deleted_at IS NULL').fetchone()[0]
        return {'binding': self.binding, 'authority': 'workspace',
                'tasks': [self._record('workspace_task', _row_to_task(r)) for r in tasks],
                'projects': [self._record('workspace_project', _row_to_project(r)) for r in projects],
                'pagination': {'limit': limit, 'offset': offset, 'task_total': task_count, 'project_total': project_count,
                               'next_offset': offset + limit if max(task_count, project_count) > offset + limit else None},
                'excluded_models': ['scheduled_automation_job', 'fleet_execution_card'],
                'office_compatibility': 'Office authority remains on authenticated Hermes profile; no task migration'}

    def _record(self, namespace, record):
        return {'ref': {'namespace': namespace, 'account_id': self.binding, 'id': record['id'],
                        'observed_revision': 'revision:' + str(record['revision'])}, 'record': record}

    def receipt(self, operation_id):
        row = self.conn.execute('SELECT result_json FROM workspace_mutation_receipts WHERE binding=? AND operation_id=?',
                                (self.binding, operation_id)).fetchone()
        return json.loads(row[0]) if row else None

    def mutate(self, request):
        required = {'operation_id', 'authority_binding', 'namespace', 'action', 'target_id', 'expected_revision', 'values'}
        if not isinstance(request, dict) or set(request) != required:
            raise ValidationError('Exact mutation envelope required')
        if request['authority_binding']!=self.binding:raise ConflictError('Workspace authority binding changed')
        try: valid_id = str(uuid.UUID(request['operation_id'])) == request['operation_id']
        except (ValueError, TypeError, AttributeError): valid_id = False
        ns, action = request['namespace'], request['action']
        if not valid_id or ns not in self.FIELDS or action not in {'create', 'update'}:
            raise ValidationError('Invalid operation, namespace or action')
        values = request['values']
        if not isinstance(values, dict) or not values or set(values) - self.FIELDS[ns]:
            raise ValidationError('Unsupported or empty field delta')
        if action=='update' and 'mail_source' in values:raise ValidationError('Email source identity cannot be reassigned')
        if action == 'create':
            if request['target_id'] is not None or request['expected_revision'] is not None:
                raise ValidationError('Create identity is assigned by authority')
        elif (not isinstance(request['target_id'], str) or not request['target_id'] or
              type(request['expected_revision']) is not int or request['expected_revision'] < 1):
            raise ValidationError('Update requires exact target and observed integer revision')
        raw = canonical(request)
        if len(raw.encode()) > 16384: raise ValidationError('Mutation too large')
        digest = hashlib.sha256(raw.encode()).hexdigest()
        self.conn.execute('BEGIN IMMEDIATE')
        try:
            prior = self.conn.execute('SELECT payload_hash, result_json FROM workspace_mutation_receipts WHERE binding=? AND operation_id=?',
                                      (self.binding, request['operation_id'])).fetchone()
            if prior:
                if prior[0] != digest: raise ConflictError('Operation ID already bound to different payload')
                self.conn.execute('COMMIT')
                return json.loads(prior[1])
            store = WorkspaceStore(_NestedTransaction(self.conn), actor=self.actor)
            kind = 'task' if ns == 'workspace_task' else 'project'
            if action == 'create': record = getattr(store, 'create_' + kind)(values)
            else: record = getattr(store, 'update_' + kind)(request['target_id'], {**values, 'revision': request['expected_revision']})
            result = {'state': 'committed', 'operation_id': request['operation_id'], 'payload_hash': digest,
                      'binding': self.binding, 'actor': self.actor, **self._record(ns, record)}
            self.conn.execute('INSERT INTO workspace_mutation_receipts(binding,operation_id,payload_hash,actor,result_json) VALUES(?,?,?,?,?)',
                              (self.binding, request['operation_id'], digest, self.actor, canonical(result)))
            self.conn.execute('COMMIT')
            return result
        except Exception:
            if self.conn.in_transaction: self.conn.execute('ROLLBACK')
            raise

