"""Receipt-only recovery of an exact native Records call. Never invokes a mutation."""
import base64,copy,hashlib
from api.biggy_structured_records import dump

def recover(adapter,tool,args):
    adapter.context.validate()
    if 'records_read' not in adapter.context.capabilities:raise PermissionError('Records recovery read capability required')
    a=copy.deepcopy(args);op=a.get('operation_id')
    unknown={'state':'outcome_unknown','resend':False}
    if not isinstance(op,str):return unknown
    store=adapter.store;ctx={'profile':adapter.profile,'actor':adapter.actor}
    try:
        if tool=='pa_records_mutate':
            if isinstance(a.get('values'),dict) and (a.get('action')=='create' or 'provenance' in a['values']):a['values']['provenance']='pa_proposal' if adapter.actor=='pa' else 'owner_statement'
            payload=a
        elif tool=='pa_records_workflow':
            payload={**a,'target_namespace':a.get('target_namespace','workspace_task'),'title':a.get('title')}
        elif tool=='pa_records_attach':
            data=base64.b64decode(a['data_base64'],validate=True)
            payload=[a['id'],hashlib.sha256(data).hexdigest(),a['filename'],a['expected_revision']]
        elif tool=='pa_records_import':payload=a['packet']
        elif tool=='pa_records_save_template':
            source=store.get(a['source_id'],revision=a['expected_revision'],**ctx)
            if source['kind'] not in {'collection','record'}:return unknown
            keys={'kind','title','body','tags','schema','fields','sections','children','links'}
            values={k:v for k,v in source.items() if k in keys}
            payload={'operation_id':op,'action':'create','values':{'kind':'template','title':a['title'],'provenance':'pa_proposal' if adapter.actor=='pa' else 'owner_statement','template_values':values,'template_source':{'id':source['id'],'revision':source['revision'],'account_id':adapter.profile}}}
        elif tool=='pa_records_populate_template':
            source=store.get(a['template_id'],revision=a['expected_revision'],**ctx)
            if source['kind']!='template':return unknown
            values={**source['template_values'],'title':a['title'],'provenance':'pa_proposal' if adapter.actor=='pa' else 'owner_statement','template_source':{'id':source['id'],'revision':source['revision'],'account_id':adapter.profile}}
            if values['kind']=='record':values['collection_id']=a.get('collection_id')
            payload={'operation_id':op,'action':'create','values':values}
        else:return unknown
        expected=hashlib.sha256(dump(payload).encode()).hexdigest()
        receipt=store.receipt(op,**ctx)
        if receipt.get('state')!='committed' or receipt.get('operation_id')!=op or receipt.get('digest')!=expected:return unknown
        return {**receipt,'binding_id':adapter.profile,'qualification':'exact_native_records_receipt'}
    except (KeyError,ValueError,TypeError):return unknown
