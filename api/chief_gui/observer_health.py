"""Strict delivery-health metadata only: no message text, IDs, URLs or keys."""
ROOM='212320ea54408196a7cdc61cb03f148a'
CODES={'NO_QUALIFIED_SNAPSHOT','SNAPSHOT_OK','DIAGNOSTIC_OK','OBSERVER_HTTP_403','OBSERVER_HTTP_409','OBSERVER_HTTP_OTHER','OBSERVER_NETWORK_FAILURE','OBSERVER_SENDER_REJECTED','OBSERVER_DELIVERY_NOT_ACKNOWLEDGED','OBSERVER_RUNTIME_DELIVERY_FAILED','OBSERVER_RESPONSE_TIMEOUT'}
def validate_observer_health(data):
    keys={'schema','kind','room','sampled_at_ms','visibility','last_attempt_ms','last_snapshot_success_ms','last_diagnostic_success_ms','last_result_code','row_count','snapshot_byte_count','profile_marker_present','dom_exact_room_row_count','message_text_selector_row_count','checkpoint_owner_present','checkpoint_reply_present'}
    if not isinstance(data,dict) or set(data)!=keys:raise ValueError('Diagnostic keys')
    if data['schema']!='chief.observer-health.v1' or data['kind']!='observer_health_diagnostic' or data['room']!=ROOM:raise ValueError('Diagnostic identity')
    if data['visibility'] not in ('visible','hidden','unknown') or data['last_result_code'] not in CODES:raise ValueError('Diagnostic code')
    if type(data['sampled_at_ms']) is not int or data['sampled_at_ms']<0:raise ValueError('Diagnostic sample clock')
    for key in ('last_attempt_ms','last_snapshot_success_ms','last_diagnostic_success_ms'):
        value=data[key]
        if value is not None and (type(value) is not int or value<0 or value>data['sampled_at_ms']):raise ValueError('Diagnostic clock')
    if type(data['row_count']) is not int or not 0<=data['row_count']<=64:raise ValueError('Diagnostic row count')
    value=data['snapshot_byte_count']
    if value is not None and (type(value) is not int or not 0<=value<=2147483647):raise ValueError('Diagnostic byte count')
    if type(data['profile_marker_present']) is not bool:raise ValueError('Profile marker')
    for key in ('dom_exact_room_row_count','message_text_selector_row_count'):
        if type(data[key]) is not int or not 0<=data[key]<=4096:raise ValueError('DOM row count')
    if data['message_text_selector_row_count']>data['dom_exact_room_row_count']:raise ValueError('Text selector count')
    for key in ('checkpoint_owner_present','checkpoint_reply_present'):
        if data[key] is not None and type(data[key]) is not bool:raise ValueError('Checkpoint boolean')
    return data
