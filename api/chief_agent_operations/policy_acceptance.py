"""Independent host checks for the bounded supplied-source acceptance task."""
import hashlib
import json
from .exact_task_adapter import Refused, digest
from .codex_observations import native_observation


EXPECTED = dict(codex_only=True, no_generation_retry=True, exact_cancel=True, terminal_evidence=False)


def verify_policy_analysis(state, supplied_source, approved_source_sha256):
    source_hash = hashlib.sha256(supplied_source.encode('utf-8')).hexdigest()
    if source_hash != approved_source_sha256: raise Refused('approved_source_changed')
    observation = native_observation(state)
    if observation['execution_observation'] != 'completed': raise Refused('native_completed_turn_required')
    thread_id, turn_id = observation['native_task_id'], observation['native_run_id']
    texts = []
    for event in state['events']:
        if event.get('thread_id') != thread_id or event.get('turn_id') != turn_id: continue
        if event['kind'] != 'turn_event': continue
        native = event.get('payload') or {}
        if native.get('method') != 'item/completed': continue
        item = (native.get('params') or {}).get('item') or {}
        if item.get('type') not in {'agentMessage', 'reasoning', 'plan'}:
            raise Refused('unexpected_native_tool_or_item_in_analysis')
        if item.get('type') == 'agentMessage':
            text = item.get('text')
            if not isinstance(text, str) or len(text.encode('utf-8')) > 6000: raise Refused('bounded_native_output_required')
            texts.append(text)
    if len(texts) != 1: raise Refused('one_exact_native_final_output_required')
    output = json.loads(texts[0])
    if not isinstance(output, dict) or set(output) != {'findings'}: raise Refused('analysis_shape')
    findings = output['findings']
    if not isinstance(findings, list) or len(findings) != 4: raise Refused('analysis_check_count')
    seen = set()
    for finding in findings:
        if not isinstance(finding, dict) or set(finding) != {'check','answer','quote','reasoning'}: raise Refused('analysis_finding_shape')
        key = finding['check']
        if key not in EXPECTED or key in seen or finding['answer'] is not EXPECTED[key]: raise Refused('analysis_policy_answer')
        quote = finding['quote']
        if not isinstance(quote, str) or not 30 <= len(quote) <= 350 or quote not in supplied_source: raise Refused('analysis_source_quote')
        reasoning = finding['reasoning']
        if not isinstance(reasoning, str) or not 20 <= len(reasoning) <= 350: raise Refused('analysis_reasoning')
        seen.add(key)
    return dict(schema='chief.agent-operations.policy-acceptance.v1', provider='codex',
        request_id=state.get('request_id'), operation_id=state.get('operation_id'),
        native_task_id=thread_id,native_run_id=turn_id, supplied_source_sha256=source_hash,
        output_sha256=hashlib.sha256(texts[0].encode('utf-8')).hexdigest(),
        source_journal_sha256=digest(state), checks=sorted(seen), accepted=True,
        scope='Host verified supplied-source analysis; no worker file-read or general production completion claim.')
