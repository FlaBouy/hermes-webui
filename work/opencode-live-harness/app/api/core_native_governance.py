"""Paired native-frontier/Core callbacks using the existing PA ingress and journal."""
from __future__ import annotations

import copy
from typing import Any, Callable

from api.argus_route import exchange_native_core_phase
from api.biggy_gpt_governed_bridge import native_output_for_core_disposition
from api.workspace_discussion import workspace_context_for_core
from api.core_source_contract import describe_record_sources, canonical_hash, source_packet_envelope


def build_core_governance(
    session: Any, *, request_id: str, conversation_scope: str,
    opener: Callable, token_provider: Callable, state_dir=None, source_bindings=None,
    runtime_sources=None, durable_phases=False, child_native_call=None,
) -> dict[str, Any]:
    """Build callbacks; constructing them performs no HTTP, native RPC or source read.

    Transport dependencies are explicit so isolated tests cannot use live auth. The
    authenticated existing GUI caller and its native journal are the trust boundary.
    No source adapter is chosen by this factory.
    """
    profile = str(getattr(session, 'profile', None) or 'default').strip().lower()
    sid = str(getattr(session, 'session_id', '') or '')
    if (not isinstance(request_id, str) or not request_id.strip() or not sid
            or conversation_scope != f'{profile}:{sid}'
            or not callable(opener) or not callable(token_provider)):
        raise ValueError('core_governance_session_binding_invalid')
    context = workspace_context_for_core(session, request_id, conversation_scope)
    correlation_id = f'biggy-core-{request_id}'
    capabilities = (describe_record_sources(source_bindings, profile=profile, session_id=sid)
                    if source_bindings is not None else None)
    if runtime_sources is not None and (getattr(runtime_sources,'document_source',None) is not None
                                      or getattr(runtime_sources,'brief_source',None) is not None
                                      or getattr(runtime_sources,'catalog_factory',None) is not None
                                      or getattr(runtime_sources,'original_factory',None) is not None
                                      or getattr(runtime_sources,'registry_factory',None) is not None):
        capabilities=copy.deepcopy(runtime_sources.capabilities)

    if runtime_sources is not None:
        capabilities=copy.deepcopy(runtime_sources.capabilities)

    def envelope(binding):
        if (binding.get('request_id') != request_id or binding.get('session_id') != sid
                or binding.get('module_context') != context):
            raise ValueError('core_governance_callback_binding_invalid')
        if capabilities is not None and (binding.get('source_capabilities') != capabilities
                or binding.get('source_capabilities_hash') != canonical_hash(capabilities)):
            raise ValueError('core_governance_capabilities_binding_invalid')
        return {**copy.deepcopy(binding), 'source': 'biggy',
                'authority': 'owner_local_biggy_chat', 'correlation_id': correlation_id}

    def admission(binding):
        return exchange_native_core_phase(envelope(binding), phase='admission',
                                          opener=opener, token_provider=token_provider)

    def raw_disposition(binding, accepted, output):
        body = envelope(binding)
        body.update(admission_receipt=copy.deepcopy(accepted), native_output=copy.deepcopy(output))
        return exchange_native_core_phase(body, phase='disposition',
                                          opener=opener, token_provider=token_provider)

    def source_result(binding, accepted, source_disposition, packet):
        body = envelope(binding)
        body.update(admission_receipt=copy.deepcopy(accepted),
                    source_disposition_receipt=copy.deepcopy(source_disposition),
                    **source_packet_envelope(packet))
        return exchange_native_core_phase(body, phase='source_result',
                                          opener=opener, token_provider=token_provider)

    def final_disposition(binding, accepted, source_disposition, evidence_ready, output, *, interpretation_admission_receipt):
        body = envelope(binding)
        if not isinstance(interpretation_admission_receipt,dict):
            raise ValueError('core_interpretation_admission_missing')
        body.update(admission_receipt=copy.deepcopy(accepted),
                    source_disposition_receipt=copy.deepcopy(source_disposition),
                    source_result_receipt=copy.deepcopy(evidence_ready), native_output=copy.deepcopy(output),
                    interpretation_admission_receipt=copy.deepcopy(interpretation_admission_receipt))
        return exchange_native_core_phase(body, phase='final_disposition',
                                          opener=opener, token_provider=token_provider)

    def native_output(primary, binding):
        envelope(binding)  # Refuse a session/module switch before journal validation.
        return native_output_for_core_disposition(
            session, request_id=request_id, conversation_scope=conversation_scope,
            expected_input_hash=binding['input_hash'], native_result=primary,
            module_context=context, state_dir=state_dir)

    def disposition(binding, accepted, output):
        if not durable_phases:
            return raw_disposition(binding, accepted, output)
        from api.core_disposition_journal import resolve_core_disposition
        from api.core_record_orchestration import retained_receipt
        return retained_receipt(resolve_core_disposition(binding, accepted, output,
                                submit=raw_disposition, state_dir=state_dir))

    def child_admission(binding):
        if (binding.get('session_id') != sid or binding.get('module_context') is not None
                or binding.get('inference_tier') != 'ordinary'):
            raise ValueError('core_child_admission_context_invalid')
        body={**copy.deepcopy(binding), 'source':'biggy', 'authority':'owner_local_biggy_chat',
              'correlation_id':'biggy-core-'+binding['request_id']}
        return exchange_native_core_phase(body, phase='admission', opener=opener, token_provider=token_provider)

    def default_child_call(intent, callback):
        from api.biggy_gpt import request_gpt_reply
        from api.core_source_interpretation import source_interpretation_deadline_seconds
        seconds=source_interpretation_deadline_seconds(intent)
        timing={'deadline_seconds':seconds} if seconds!=55 else {}
        return request_gpt_reply(intent['messages'], request_id=intent['request_id'],
            conversation_scope=intent['conversation_scope'], state_dir=state_dir,
            on_delta=None, expect_governed_plan=False, core_admission=callback,
            **timing)

    def action_result(binding,accepted,decision,payload):
        body=envelope(binding)
        body.update(admission_receipt=copy.deepcopy(accepted),action_disposition_receipt=copy.deepcopy(decision),**copy.deepcopy(payload))
        return exchange_native_core_phase(body,phase='action_result',opener=opener,token_provider=token_provider)

    def finish_read(primary, binding, accepted, output, decision):
        if output.get('decision_kind') in {'shared_backend_action','shared_backend_read'}:
            from api.shared_backend_core import complete
            return complete(primary,binding,accepted,output,decision,conversation_scope=conversation_scope,
                sources=runtime_sources,submit=action_result,state_dir=state_dir)
        if output.get('decision_kind')=='notes_action':
            from api.core_notes_action import complete
            return complete(primary,binding,accepted,output,decision,conversation_scope=conversation_scope,
                sources=runtime_sources,submit=action_result,state_dir=state_dir)
        from api.core_record_orchestration import complete_record_read
        return complete_record_read(primary,binding,accepted,output,decision,
            conversation_scope=conversation_scope,sources=runtime_sources,state_dir=state_dir,
            child_native_call=child_native_call or default_child_call,
            transport={'source_result':source_result,'final_disposition':final_disposition,
                       'child_admission':child_admission})

    bundle = {'admission': admission, 'disposition': disposition, 'native_output': native_output,
              'source_result': source_result, 'final_disposition': final_disposition,
              'module_context': copy.deepcopy(context)}
    if runtime_sources is not None:
        if not durable_phases:
            raise ValueError('core_source_runtime_requires_durable_phases')
        bundle['finish_read']=finish_read
    if capabilities is not None:
        bundle['source_capabilities'] = copy.deepcopy(capabilities)
    return bundle


def existing_transport_core_governance(session, *, request_id, conversation_scope):
    """Use existing configured ingress/auth; this does not enable a new route or call it."""
    from urllib.request import urlopen
    from api.argus_route import _pa_core_token

    from api.core_record_runtime import RuntimeRecordSources, workspace_snapshot_via_existing_proxy
    from api.biggy_workspace_embed import load_upstream_origin
    from api.profiles import get_active_hermes_home
    from api.config import STATE_DIR
    home=get_active_hermes_home()
    from api.core_original_armory import is_original_context
    context=workspace_context_for_core(session,request_id,conversation_scope)
    from api.core_original_registry import is_registry_context
    if is_registry_context(context):
        from api.original_v8_registry import OriginalRegistrySource
        def registry_factory(*,binding,admitted_core_capabilities):
            return OriginalRegistrySource(binding.profile,binding.session_id,profile_home=home,state_dir=STATE_DIR/'biggy-gpt')
        sources=RuntimeRecordSources(profile=str(session.profile).lower(),session_id=session.session_id,
            profile_home=home,state_root=STATE_DIR,registry_factory=registry_factory)
        return build_core_governance(session,request_id=request_id,conversation_scope=conversation_scope,
            opener=urlopen,token_provider=_pa_core_token,source_bindings=sources.bindings.values(),
            runtime_sources=sources,durable_phases=True)
    if is_original_context(context):
        from api.original_v8_directory import OriginalDirectorySource,load_original_module
        def original_factory(*,binding,admitted_core_capabilities):
            return OriginalDirectorySource(binding.profile,binding.session_id,loader=lambda:load_original_module(profile_home=home))
        sources=RuntimeRecordSources(profile=str(session.profile).lower(),session_id=session.session_id,
            profile_home=home,state_root=STATE_DIR,original_factory=original_factory)
        return build_core_governance(session,request_id=request_id,conversation_scope=conversation_scope,
            opener=urlopen,token_provider=_pa_core_token,source_bindings=sources.bindings.values(),
            runtime_sources=sources,durable_phases=True)
    from api.core_document_source import RuntimeDocumentSource
    document_source=RuntimeDocumentSource(session)
    if document_source.capability is None:
        document_source=None
    from api.core_brief_source import RuntimeBriefSource
    from api.pa_brief_http import active_config
    def brief_factory(config,*,source_request,verify_disposition):
        from api.pa_brief_current_sources import make_current_brief_sources
        return make_current_brief_sources(config,source_request=source_request,verify_disposition=verify_disposition)
    brief_source=RuntimeBriefSource(session,active_config(),brief_factory) if str(session.profile).lower()=='biggy' else None
    def catalog_factory(*, binding, admitted_core_capabilities):
        from api.tool_armory import ToolArmorySource
        from api.tool_armory_runtime_metadata import snapshot_existing_catalog_metadata
        # Instantiated only by the retained, already-reserved catalog read.
        return ToolArmorySource(binding, admitted_core_capabilities=admitted_core_capabilities,
            inventory_provider=lambda:snapshot_existing_catalog_metadata(
                profile=binding.profile,session_id=binding.session_id,profile_home=home,
                admitted_core_capabilities=admitted_core_capabilities))
    sources=RuntimeRecordSources(profile=str(session.profile).lower(), session_id=session.session_id,
        profile_home=home, state_root=STATE_DIR, workspace_origin=load_upstream_origin(),
        workspace_fetcher=workspace_snapshot_via_existing_proxy,document_source=document_source,brief_source=brief_source,catalog_factory=catalog_factory)
    if str(session.profile).lower()=='biggy':
        from api.shared_backend_runtime import SharedBackendRuntime
        try:
            sources.shared_backend=SharedBackendRuntime(profile='biggy',session_id=session.session_id,home=home)
        except (ValueError,OSError):
            # Missing shared authority cannot widen admission or block existing Notes/conversation/read lanes.
            sources.shared_backend=None
        if sources.shared_backend is not None:
            sources.capabilities.append(sources.shared_backend.capability)
            sources.capabilities.sort(key=lambda c:c['namespace'])
    return build_core_governance(session, request_id=request_id, conversation_scope=conversation_scope,
        opener=urlopen, token_provider=_pa_core_token, source_bindings=sources.bindings.values(),
        runtime_sources=sources, durable_phases=True)
