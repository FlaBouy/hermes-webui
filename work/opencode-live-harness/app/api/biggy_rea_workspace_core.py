"""Two-phase exact-operation authorization for the full REA workspace."""
import copy
from api.biggy_rea_workspace import digest


def authorize_workspace(action, exchange=None):
    if exchange is None:
        from api.rea_execution import existing_core_exchange
        exchange = existing_core_exchange
    body = copy.deepcopy(action)
    body.update(source='owner_gui_rea_workspace', authority='owner_local_biggy_chat',
        requester='owner_gui', profile='biggy', correlation_id='biggy-rea-workspace-' + body['request_id'])
    body['input_hash'] = digest(body)
    previous = None
    for phase in ['admission', 'disposition']:
        payload = {**body, 'core_phase': phase}
        if previous:
            payload['admission_receipt'] = previous
        receipt = exchange(payload)
        if (not isinstance(receipt, dict)
                or receipt.get('schema') != 'core.rea-workspace.' + phase + '.v1'
                or receipt.get('status') != ('ACTION_ADMITTED' if phase == 'admission' else 'ACTION_AUTHORIZED')
                or receipt.get('request_id') != body['request_id']
                or receipt.get('input_hash') != body['input_hash']
                or receipt.get('correlation_id') != body['correlation_id']
                or receipt.get('rea_session_id') != body['rea_session_id']
                or receipt.get('operation') != body['operation']
                or receipt.get('arguments_hash') != body['arguments_hash']
                or receipt.get('target_manifest_hash') != body['target_manifest_hash']
                or receipt.get('catalog_sha256') != body['catalog_sha256']
                or receipt.get('execution_authorized') is not (phase == 'disposition')
                or not isinstance(receipt.get('core_execution_id'), str)
                or not receipt['core_execution_id'].isdigit()
                or (previous and (receipt.get('admission_execution_id') != previous['core_execution_id']
                    or receipt['core_execution_id'] == previous['core_execution_id']))):
            raise RuntimeError('Core did not authorize this exact REA operation. Nothing started.')
        previous = receipt
    return previous
