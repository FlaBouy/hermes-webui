"""Durable existing-Core record return; no alternate executor or owner replay."""
from __future__ import annotations

import copy

from api.core_disposition_journal import get_scoped_core_phase, get_scoped_source_request, resolve_core_phase
from api.core_source_contract import source_packet_envelope
from api.core_source_interpretation import build_interpretation_request, verified_interpretation_output


class CorePhaseUncertain(RuntimeError):
    """A reserved phase has no authenticated terminal receipt; never POST again."""


def retained_receipt(view):
    if not isinstance(view, dict) or not isinstance(view.get('receipt'), dict):
        raise CorePhaseUncertain('core_phase_receipt_uncertain')
    return copy.deepcopy(view['receipt'])


def complete_record_read(primary, binding, admission, output, disposition, *,
                         conversation_scope, sources, transport, child_native_call, state_dir=None, lesson_turn=None):
    """Only a retained Core selection can read, then a distinct native turn interprets."""
    from api.biggy_gpt import begin_governed_handoff, consume_governed_handoff, get_scoped_gpt_request_row
    from api.core_read_result import adapt_core_governed_read_result
    from api.native_gpt_entry import core_admission_for_native_journal
    from api.core_source_contract import canonical_hash

    if disposition.get('status') != 'SOURCE_REQUESTED':
        result = adapt_core_governed_read_result(primary, disposition, binding=binding,
                                                admission_receipt=admission, native_output=output)
        if (disposition.get('status') == 'TOOL_PENDING'
                and result.get('core_terminal_reason') == 'nonterminal_core_read'
                and not disposition.get('unsupported_capabilities')
                and disposition.get('requestedTools')):
            # Core has admitted an existing PA tool route, not a record-source
            # read or a final answer. Preserve its validated native plan so the
            # ordinary governed continuation consumes it once and runs that route.
            continued = copy.deepcopy(primary)
            continued['core_admission_receipt'] = copy.deepcopy(admission)
            continued['core_disposition_receipt'] = copy.deepcopy(disposition)
            continued['agent_handoff'] = True
            return continued
        return result
    rid=binding['request_id']
    selection=disposition['source_request']
    def verify(request):
        retained=get_scoped_source_request(request, conversation_scope=conversation_scope, state_dir=state_dir)
        return retained == disposition
    if verify(selection) is not True:
        raise ValueError('record_source_disposition_not_retained')
    prior=get_scoped_core_phase(rid, conversation_scope=conversation_scope, phase='source_result', state_dir=state_dir)
    if prior is not None:
        payload=prior['phase_payload']
    else:
        if selection['namespace'] == 'daily_brief':
            from api.core_disposition_journal import resolve_brief_source_read
            packet=resolve_brief_source_read(binding,admission,output,selection,
                read=lambda:sources.read(selection,verify_disposition=verify),state_dir=state_dir)
        elif selection['namespace'] == 'library_document':
            from api.core_disposition_journal import resolve_document_source_read
            packet=resolve_document_source_read(binding,admission,output,selection,
                read=lambda:sources.read(selection,verify_disposition=verify),state_dir=state_dir)
        elif selection['namespace'] in {'original_armory','original_armory_registry'}:
            from api.core_disposition_journal import resolve_record_source_read
            packet=resolve_record_source_read(binding,admission,output,selection,
                read=lambda reservation:sources.read(selection,verify_disposition=verify,
                    admitted_core_capabilities=copy.deepcopy(admission['source_capabilities']),read_reservation=reservation),state_dir=state_dir)
        elif selection['namespace'] in {'profile_lessons','tool_catalog','paperclip_retained'}:
            from api.core_disposition_journal import resolve_record_source_read
            packet=resolve_record_source_read(binding,admission,output,selection,
                read=lambda reservation:sources.read(selection,verify_disposition=verify,
                    admitted_core_capabilities=copy.deepcopy(admission['source_capabilities']),read_reservation=reservation),state_dir=state_dir)
        else:
            from api.core_disposition_journal import resolve_record_source_read
            packet=resolve_record_source_read(binding,admission,output,selection,
                read=lambda:sources.read(selection,verify_disposition=verify),state_dir=state_dir)
        payload=source_packet_envelope(packet)
    if lesson_turn is not None and selection['namespace'] == 'profile_lessons':
        # Includes retained source-result recovery: never use an old packet as
        # current context without the same authenticated lifetime/source checks.
        lesson_turn.capture(payload['source_packet'])
        lesson_turn.check_evidence()
    evidence=retained_receipt(resolve_core_phase(
        binding, admission, output, phase='source_result', phase_payload=payload, state_dir=state_dir,
        submit=lambda b,a,o,p:transport['source_result'](b,a,disposition,p['source_packet'])))
    if evidence.get('status') != 'EVIDENCE_READY':
        raise ValueError('record_evidence_not_ready')
    # The parent planning journal is not reused as a new native request. Consume
    # only after the exact saved source receipt is validated above.
    parent=get_scoped_gpt_request_row(rid, conversation_scope=conversation_scope, state_dir=state_dir)
    if not parent.get('handoff_consumed'):
        begin_governed_handoff(rid, conversation_scope=conversation_scope, state_dir=state_dir)
        consume_governed_handoff(rid, conversation_scope=conversation_scope, state_dir=state_dir)
    intent=build_interpretation_request(binding, admission, evidence, conversation_scope=conversation_scope)
    meta=intent['interpretation_binding']
    child_binding={'request_id':intent['request_id'], 'session_id':binding['session_id'],
                   'conversation_scope_hash':binding['conversation_scope_hash'], 'input_hash':meta['input_hash'],
                   'module_context':None, 'module_context_hash':canonical_hash(None), 'inference_tier':'ordinary',
                   'objective':intent['messages'][-1]['content']}
    def admit_child(reservation):
        if (reservation.get('request_id') != child_binding['request_id']
                or reservation.get('conversation_scope') != conversation_scope
                or reservation.get('input_hash') != child_binding['input_hash']):
            raise ValueError('record_child_reservation_conflict')
        return core_admission_for_native_journal(reservation, transport['child_admission'](child_binding))
    child=child_native_call(intent, admit_child)
    if not isinstance(child,dict) or child.get('delivery_state') != 'completed':
        raise CorePhaseUncertain('record_child_native_uncertain')
    interpreted=verified_interpretation_output(intent, child, state_dir=state_dir, include_admission=True)
    final_payload={**copy.deepcopy(payload), **interpreted}
    final=retained_receipt(resolve_core_phase(
        binding, admission, output, phase='final_disposition', phase_payload=final_payload, state_dir=state_dir,
        submit=lambda b,a,o,p:transport['final_disposition'](
            b,a,disposition,evidence,p['native_output'],interpretation_admission_receipt=p['interpretation_admission_receipt'])))
    result=adapt_core_governed_read_result(
        primary, final, binding=binding, admission_receipt=admission,
        source_disposition_receipt=disposition, source_result_receipt=evidence,
        native_output=interpreted)
    # Internal child output has now been retained as the original owner's exact
    # final Core receipt. It must not block the next owner follow-up in this scope.
    from api.biggy_gpt import acknowledge_history
    acknowledge_history(intent['request_id'], state_dir=state_dir)
    result['module_context']=copy.deepcopy(binding.get('module_context'))
    result['module_context_hash']=binding['module_context_hash']
    return result


def retained_record_result(request_id, conversation_scope, *, state_dir=None):
    """Read an exact saved final; no source transport, native call or history write."""
    from api.biggy_gpt import get_scoped_gpt_request_row, _result
    from api.core_read_result import adapt_core_governed_read_result
    native=get_scoped_gpt_request_row(request_id, conversation_scope=conversation_scope, state_dir=state_dir)
    phase=get_scoped_core_phase(request_id, conversation_scope=conversation_scope,
                                phase='final_disposition', state_dir=state_dir)
    if phase is None or phase.get('state') not in {'completed','partial_evidence'}:
        return None
    retained=native['core_phases']['final_disposition']
    evidence=get_scoped_core_phase(request_id, conversation_scope=conversation_scope,
                                   phase='source_result', state_dir=state_dir)
    if evidence is None:
        raise ValueError('retained_record_evidence_missing')
    payload=phase['phase_payload']
    result=adapt_core_governed_read_result(_result(native), phase['receipt'],
        binding=retained['binding'], admission_receipt=native['core_admission'],
        source_disposition_receipt=native['core_disposition']['receipt'],
        source_result_receipt=evidence['receipt'], native_output=payload['native_output'],
        interpretation_admission_receipt=payload['interpretation_admission_receipt'])
    result['module_context']=copy.deepcopy(retained['binding'].get('module_context'))
    result['module_context_hash']=retained['binding']['module_context_hash']
    return result
