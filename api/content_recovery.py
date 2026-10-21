"""Receipt-only native Content recovery. Never dispatch, initialize, reconcile or run.
Unknown means preserve the original Core execution intent; never resend.
"""
import json,sqlite3,uuid
from urllib.parse import quote
from api import content_poc as core
from api.content_tool_schemas import CONTENT_NATIVE_TOOL_SCHEMAS

def recover(adapter,tool,args,*,binding_id):
    if adapter.capability not in {'read','write'}:raise PermissionError('Trusted native PA context required')
    if binding_id!=adapter.store.content.binding_id:raise PermissionError('Content authority changed')
    if tool not in CONTENT_NATIVE_TOOL_SCHEMAS:raise PermissionError('Unsupported native content tool')
    if not isinstance(args,dict) or set(args)!={'operation_id','values'}:raise ValueError('Exact native envelope required')
    op=args['operation_id'];values=args['values']
    if not isinstance(op,str) or str(uuid.UUID(op))!=op or not isinstance(values,dict):raise ValueError('Exact mutation identity required')
    store=adapter.store
    unknown={'state':'outcome_unknown','operation_id':op,'binding_id':binding_id,'resend':False}
    actions={'content.create':'create','content.text.update':'update_text','content.source.adopt':'adopt_source'}
    if tool in actions:
        request=dict(action=actions[tool],operation_id=op,binding_id=binding_id,**values)
        receipt=store.content.receipt(op,core.digest(request))
        return dict(state='committed',operation_id=op,binding_id=binding_id,result=receipt) if receipt else unknown
    if tool not in {'content.compose','content.populate','content.export'} or not store.path.exists():return unknown
    # Existing path safety/private/schema checks; query_only additionally makes all SQL read-only.
    from api.pa_planner_passive_cache import _safe_path
    _safe_path(store.path)
    info=store.path.lstat()
    import os,stat
    if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode)!=0o600 or info.st_uid!=os.getuid():raise core.Unavailable('Private artifact store required')
    db=sqlite3.connect('file:'+quote(str(store.path))+'?mode=ro',uri=True,timeout=10)
    try:
        db.execute('PRAGMA query_only=ON');db.execute('PRAGMA trusted_schema=OFF')
        if db.execute('PRAGMA application_id').fetchone()[0]!=1111966034 or db.execute('PRAGMA user_version').fetchone()[0]!=1:raise core.Unavailable('Unknown artifact schema')
        if tool=='content.export':
            row=db.execute('SELECT payload FROM jobs WHERE id=?',(op,)).fetchone()
            if not row:return unknown
            job=json.loads(row[0])
            if job['request']!=values:raise core.Conflict('Export identity content mismatch')
            return dict(state='committed',operation_id=op,binding_id=binding_id,result=job)
        row=db.execute('SELECT hash,payload FROM operations WHERE id=?',(op,)).fetchone()
        if not row:return unknown
        if row[0]!=core.digest(values):raise core.Conflict('Composition identity content mismatch')
        intent=json.loads(row[1]);request=intent['core_request']
        if request['binding_id']!=binding_id:raise core.Conflict('Composition authority mismatch')
        receipt=store.content.receipt(request['operation_id'],core.digest(request))
        if not receipt:return unknown
        scene=dict(intent['scene'],version=receipt['record_version'],record_id=receipt['record_id'])
        return dict(state='committed',operation_id=op,binding_id=binding_id,result=scene)
    finally:db.close()
