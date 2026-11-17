"""Lazy existing Calendar/Gmail recipes under retained daily_brief permission.

No child-workflow execution is asserted. The parent owns durable single-read
reservation and supplies its exact retained source-request verifier.
"""
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path

from .pa_brief_preview import PassiveAdapter


@dataclass(frozen=True)
class MailAgendaBinding:
    profile: str
    session_id: str
    profile_home: Path
    state_root: Path
    source_request: dict


def _guard(config, request, binding, verify_disposition):
    # Compare the entire server-pinned request, not caller-selected section IDs.
    if (binding.profile != 'biggy' or config.profile != binding.profile
            or not binding.session_id or config.profile_home != binding.profile_home
            or config.state_root != binding.state_root
            or not isinstance(request, dict) or request != binding.source_request
            or request.get('profile') != binding.profile
            or request.get('session_id') != binding.session_id
            or request.get('namespace') != 'daily_brief'
            or request.get('operation') != 'current_refresh'
            or not isinstance(request.get('operation_id'), str) or not request['operation_id']
            or not callable(verify_disposition)):
        raise ValueError('mail_agenda_source_binding_invalid')
    from .core_brief_source import SOURCE_CONTRACTS, LEGACY_SOURCE_CONTRACTS, ACCEPTED_SOURCE_CONTRACTS, REQUEST_KEYS, valid_uuid, valid_day
    if (set(request) != REQUEST_KEYS or request.get('source_contracts') not in ACCEPTED_SOURCE_CONTRACTS
            or request.get('timezone') != 'America/Chicago'
            or not valid_uuid(request.get('request_id'))
            or request.get('refresh_id') != request['request_id']
            or not valid_day(request.get('local_date'))):
        raise ValueError('mail_agenda_source_contract_invalid')
    # An unknown/lost Core response is not permission. Require exact boolean.
    if verify_disposition(deepcopy(request)) is not True:
        raise ValueError('mail_agenda_retained_source_request_unverified')


def make_mail_agenda_adapters(config, request, *, binding, verify_disposition,
                             calendar_factory, mail_factory):
    """Construct recipes without creating a source client or reading local stores.

    Factory injection is server-owned. Existing calendar adapter validates
    Google account, exact window and pagination; existing mail adapter retains
    issuance/fetch clocks, redaction and USPS classifier. Factories must not be
    invoked earlier by passive_sources. Parent verifier is scoped native journal
    SOURCE_REQUESTED proof, not a supplied UI boolean.
    """
    frozen = deepcopy(request)
    frozen_binding = MailAgendaBinding(binding.profile, binding.session_id,
        binding.profile_home, binding.state_root, deepcopy(binding.source_request))
    if not callable(calendar_factory) or not callable(mail_factory):
        raise ValueError('mail_agenda_factory_required')

    def recipe(source_id, factory):
        async def reader():
            _guard(config, frozen, frozen_binding, verify_disposition)
            adapter = factory(config)  # First possible enrollment/store/client access.
            if (not isinstance(adapter, PassiveAdapter) or adapter.profile != 'biggy'
                    or adapter.source_id != source_id or not callable(adapter.reader)):
                raise ValueError('mail_agenda_existing_adapter_invalid')
            # Guard again if construction took time or altered bindings.
            _guard(config, frozen, frozen_binding, verify_disposition)
            value = await adapter.reader()
            if not isinstance(value, dict):
                raise ValueError('mail_agenda_source_packet_invalid')
            value = deepcopy(value)
            coverage = value.get('coverage')
            if not isinstance(coverage, dict):
                coverage = {'complete': False, 'collection_success': False,
                            'gaps': ['source_coverage_unqualified']}
            value['coverage'] = dict(coverage,
                acquisition_path='existing_profile_scoped_api_after_retained_core',
                core_operation_id=frozen['operation_id'],
                source_request_id=frozen['request_id'],
                n8n_child_execution_claimed=False)
            return value
        return PassiveAdapter(source_id, binding.profile,
                              'core-lazy-existing-'+source_id+'-v1', reader, 900)
    return (recipe('calendar', calendar_factory), recipe('mail', mail_factory))


def existing_mail_agenda_recipes(config, request, *, binding, verify_disposition,
                                legacy_mail_config):
    """Use the actual existing adapters; no eager USPS enrollment/file reader.

    Legacy USPS configuration is pinned by Root's existing routine mapping.
    Neither Google client module nor USPS adapter is constructed here.
    """
    def calendar_factory(current):
        from .pa_existing_calendar_read import calendar_adapter
        return calendar_adapter(current)

    def mail_factory(current):
        if (legacy_mail_config.profile != current.profile
                or legacy_mail_config.profile_home != current.profile_home
                or legacy_mail_config.state_root != current.state_root):
            raise ValueError('mail_agenda_legacy_mail_scope_invalid')
        from .pa_existing_mail_read import combined_mail_adapter
        return combined_mail_adapter(current, legacy_mail_config)

    return make_mail_agenda_adapters(config, request, binding=binding,
        verify_disposition=verify_disposition,
        calendar_factory=calendar_factory, mail_factory=mail_factory)
