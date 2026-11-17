"""Current prerequisite metadata, never an assertion about a past exception."""
from pathlib import Path
import hashlib
import json
import re

CODE = 'ORIGINAL_ARMORY_RUNTIME_REVIEW_MISSING'


def current_missing_review(*, active_home, profile_home):
    """Server callbacks only; no content read, registration, import, or source retry."""
    before = Path(active_home()).resolve(strict=True)
    expected = Path(profile_home('biggy')).resolve(strict=True)
    if before != expected:
        return None
    parent = before / 'webui-state'
    if parent.is_symlink() or not parent.is_dir():
        return None
    target = parent / 'original-armory-runtime-review.json'
    # Broken symlink or nonregular object is not described as missing.
    if target.is_symlink() or target.exists():
        return None
    if Path(active_home()).resolve(strict=True) != before or Path(profile_home('biggy')).resolve(strict=True) != expected:
        return None
    if parent.is_symlink() or not parent.is_dir() or target.is_symlink() or target.exists():
        return None
    return CODE


def prerequisite_receipt(row, *, accepted, request_id, conversation_scope, verify, observe):
    """Requires exact saved source disposition; diagnostic is not a Core final."""
    if accepted is not True or not callable(verify) or not callable(observe):
        return None
    if type(row) is not dict:
        return None
    slot = row.get('record_source_read', {})
    source_disposition = row.get('core_disposition', {})
    phases = row.get('core_phases', {})
    if type(slot) is not dict or type(source_disposition) is not dict or type(phases) is not dict:
        return None
    request = slot.get('request', {})
    if type(request) is not dict:
        return None
    disposition = source_disposition.get('receipt')
    if (slot.get('state') != 'uncertain' or not isinstance(slot.get('attempt_id'), str)
            or not slot['attempt_id'] or not isinstance(slot.get('identity_hash'), str)
            or len(slot['identity_hash']) != 64
            or set(request) != {'namespace','operation','profile','session_id','request_id','operation_id'}
            or request.get('namespace') != 'original_armory' or request.get('operation') != 'directory'
            or request.get('profile') != 'biggy' or request.get('request_id') != request_id
            or conversation_scope != 'biggy:' + str(request.get('session_id'))
            or 'packet' in slot or phases.get('source_result') is not None):
        return None
    if verify(request) != disposition or not isinstance(disposition, dict) or disposition.get('status') != 'SOURCE_REQUESTED':
        return None
    identity = {'binding':row.get('core_disposition', {}).get('binding'),
                'admission':row.get('core_admission'), 'output':disposition.get('native_output'),
                'request':request}
    expected_hash = hashlib.sha256(json.dumps(identity,sort_keys=True,ensure_ascii=False,allow_nan=False).encode()).hexdigest()
    if slot['identity_hash'] != expected_hash or not re.fullmatch(r'[a-f0-9-]{36}', slot['attempt_id']):
        return None
    if observe() != CODE:
        return None
    return {'schema':'biggy.original-armory-prerequisite.v1',
            'status':'original_armory_prerequisite_unavailable',
            'request_id':request_id, 'session_id':request['session_id'],
            'submission_accepted':True, 'prerequisite_code':CODE,
            'observation_scope':'current_prerequisite_only',
            'source_outcome':'uncertain', 'original_exception_retained':False,
            'replay_allowed':False, 'final_answer_recorded':False,
            'message':'Original Armory runtime review is currently missing. The earlier source outcome remains uncertain; nothing was resent.'}
