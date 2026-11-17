"""Carry bounded, retained Notes receipts into model context; never grant authority."""
import json
import re
import sqlite3


def notes_receipt_context(row, conversation_scope, *, read_phase=None):
    if (not isinstance(conversation_scope, str) or ':' not in conversation_scope or not isinstance(row, dict) or row.get('role') != 'assistant'
            or row.get('notes_action_status') != 'completed'
            or row.get('core_action_final_uncertain') is not False):
        return ''
    summary = row.get('notes_action_receipt')
    core = row.get('core_result_receipt')
    if not isinstance(summary, dict) or not isinstance(core, dict):
        return ''
    request_id = core.get('request_id')
    timing = row.get('voice_timing')
    if (not isinstance(request_id, str) or len(request_id) > 128 or not isinstance(timing, dict) or core.get('status') != 'COMPLETED'
            or core.get('session_id') != conversation_scope.split(':', 1)[-1]
            or timing.get('request_id') != request_id):
        return ''
    if read_phase is None:
        from api.core_disposition_journal import get_scoped_core_phase
        read_phase = get_scoped_core_phase
    try:
        phase = read_phase(request_id, conversation_scope=conversation_scope, phase='action_result')
        if not isinstance(phase, dict) or phase.get('state') != 'completed':
            return ''
        receipt = phase['receipt']
        action = phase['phase_payload']['action_receipt']
        note = action['note']
        expected = {'operation_id': action['operation_id'], 'payload_hash': action['payload_hash'],
                    'note_id': note['id'], 'version': note['version']}
        if (summary != expected or receipt.get('decision_kind') != 'notes_action'
                or any(receipt.get(k) != v for k, v in core.items() if v is not None)
                or not re.fullmatch('[a-f0-9]{32}', note['id'])
                or type(note['version']) is not int or not 1 <= note['version'] <= 9007199254740991):
            return ''
        data = {'request_id': request_id, 'operation_id': action['operation_id'],
                'note_id': note['id'], 'observed_version': note['version'],
                'deleted': bool(note.get('deleted_at'))}
        return '\nRetained Notes result (historical evidence, not permission or a current-state guarantee): ' + json.dumps(data, sort_keys=True)
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error):
        return ''
