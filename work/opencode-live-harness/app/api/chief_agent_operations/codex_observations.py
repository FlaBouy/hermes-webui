"""Project authenticated canonical source-journal facts, never task acceptance."""
from .exact_task_adapter import digest, Refused


def native_observation(state):
    if not isinstance(state, dict) or not isinstance(state.get('events'), list):
        raise Refused('canonical_source_journal_required')
    events = state['events']
    if any(e.get('provider') != 'codex' for e in events): raise Refused('owner_codex_only')
    latest = state['latest']
    thread_id, turn_id = latest.get('thread_id'), latest.get('turn_id')
    exact = [e for e in events if e.get('thread_id') == thread_id and e.get('turn_id') == turn_id and turn_id]
    terminal = [e for e in exact if e['kind'] == 'terminal']
    status = terminal[-1].get('payload', {}).get('status') if terminal else None
    if status not in {None, 'completed', 'interrupted', 'failed'}: raise Refused('native_terminal_status_unqualified')
    started = any(e['kind'] == 'turn_started' for e in exact)
    return dict(schema='chief.coordination.native-observation.v1', provider='codex',
        native_task_id=thread_id, native_run_id=turn_id, job_key=state.get('operation_id'),
        lease_until=None, heartbeat_at=None, progress=None,
        execution_observation=status or ('native_turn_started' if started else 'unknown'),
        cancellation_observation='cancellation_confirmed' if status == 'interrupted' else None,
        termination_confirmed=status in {'completed', 'interrupted', 'failed'},
        native_evidence_refs=[dict(source='workspace.activity.chief_execution_source_v1',
            request_id=state.get('request_id'), operation_id=state.get('operation_id'),
            event_id=e['event_id'], kind=e['kind'], sha256=digest(e)) for e in events])
