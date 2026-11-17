"""Provider catalog and disabled bindings. Importing never probes or starts agents."""
from copy import deepcopy

CATALOG = {
    'codex_local': {'interface': 'Codex SDK / exec / app-server', 'support': 'documented',
                    'gap': 'Installed interface, identity, grants, receipt mapping and owner task not qualified'},
    'codex_cloud': {'interface': 'Experimental codex cloud exec/list', 'support': 'documented_experimental',
                    'gap': 'Account/environment access and exact receipt/cancellation semantics not qualified'},
    'hosted_agents': {'interface': 'OpenAI managed Agents API', 'support': 'documented',
                    'gap': 'API permissions, environment and existing-task integration not qualified'},
    'hermes': {'interface': 'Existing Hermes execution and telemetry route', 'support': 'source_only',
               'gap': 'Exact worker/run identity and trusted adapter absent; maintenance/light changes only'},
    'nats_fleet': {'interface': 'Existing authenticated FleetComms', 'support': 'historical_receipts',
                   'gap': 'No fresh request this session; per-action capability/permissions unverified'},
    'n8n': {'interface': 'Existing workflow/execution route', 'support': 'historical_source',
            'gap': 'Workflow/version/execution permission and cancellation receipt unqualified'},
    'biggy': {'interface': 'Existing Coordination TrustedAdapter boundary', 'support': 'isolated_contract',
              'gap': 'Distinct Biggy identity, existing exact Chief and production adapter unqualified'},
    'cloud_extension': {'interface': 'ProviderAdapter v1', 'support': 'contract_only',
                        'gap': 'No provider configured or discovered'},
}


class DisabledAdapter:
    def __init__(self, provider):
        if provider not in CATALOG:
            raise ValueError('unknown_provider')
        self.provider = provider

    def capabilities(self):
        return dict(provider=self.provider, **deepcopy(CATALOG[self.provider]),
                    qualified=False, observation='unverified', dispatch=False,
                    cancel='unknown', live_acceptance='unexecuted')

    def _disabled(self, *args, **kwargs):
        raise PermissionError('provider_unqualified_no_io')

    observe = reconcile = submit_once = cancel_once = _disabled
