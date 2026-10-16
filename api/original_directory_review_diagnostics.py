"""Closed bounded review stage metadata to EXISTING stderr; no request content.

No top-level IO. No new sink file, endpoint, logger configuration or fd flags.
Emission is best effort; OS stderr write can still block. Absence is not success.
"""
import json
import os
import time

PREFIX = b'BIGGY_ORIGINAL_DIRECTORY_REVIEW_DIAG '
STAGES = frozenset({'arrived', 'session_lookup_begin', 'session_lookup_complete',
    'principal_begin', 'principal_complete', 'repair_begin', 'repair_complete',
    'journal_enter_begin', 'journal_enter_complete', 'lock_wait', 'lock_acquired',
    'journal_read_begin', 'journal_read_complete', 'record_validation_begin',
    'record_validation_complete', 'journal_revalidate_begin', 'journal_revalidate_complete',
    'response_begin', 'response_complete', 'review_terminal'})
OUTCOMES = frozenset({'active', 'completed', 'refused', 'failed', 'response_error'})
MAX_EVENTS = 48
MAX_LINE_BYTES = 384

def _emit(record):
    raw = PREFIX + json.dumps(record, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('ascii') + b'\n'
    if len(raw) > MAX_LINE_BYTES:
        return False
    # One bounded write, no loop/retry/logging lock. A short write is a lost
    # diagnostic, never a reason to alter request eligibility or consumption.
    return os.write(2, raw) == len(raw)

class ReviewTrace:
    def __init__(self):
        self.count = 0
        self.finished = False
        try:self.started = time.monotonic()
        except Exception:self.started = None
        self.stage('arrived')

    def _record(self, stage, outcome):
        try:
            if self.started is None:elapsed = None
            else:elapsed = max(0, min(86400000, int((time.monotonic() - self.started) * 10) * 100))
            return _emit({'schema':'biggy.original-directory-review-stage.v1',
                'stage':stage,'elapsed_ms':elapsed,'outcome':outcome,'event_index':self.count})
        except Exception:
            return False

    def stage(self, stage):
        if self.finished or stage not in STAGES or stage == 'review_terminal' or self.count >= MAX_EVENTS - 1:
            return False
        self.count += 1
        return self._record(stage, 'active')

    def finish(self, outcome):
        if self.finished or outcome not in OUTCOMES - {'active'}:
            return False
        self.finished = True
        self.count += 1
        return self._record('review_terminal', outcome)

def start_review_trace():
    return ReviewTrace()

def stage(trace, value):
    if trace is not None:
        try:trace.stage(value)
        except Exception:pass

def respond(trace, responder, *args, outcome='completed', **kwargs):
    stage(trace, 'response_begin')
    try:
        result = responder(*args, **kwargs)
    except BaseException:
        if trace is not None:trace.finish('response_error')
        raise
    stage(trace, 'response_complete')
    if trace is not None:trace.finish(outcome)
    return result
