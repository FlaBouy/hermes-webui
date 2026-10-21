"""Hooks called only after the existing router's authentication and CSRF gates."""
from pathlib import Path
from urllib.parse import parse_qs
from api.shared_backend_runtime import SharedBackendRuntime
from api.shared_backend_contract import validate_call

def handle_owner(handler,parsed,*,post=False):
    from api.routes import j,_safe_content_length
    from api.profiles import get_active_hermes_home,get_active_profile_name,get_hermes_home_for_profile
    from api.biggy_records import RequestContext,production_http
    try:
        home=Path(get_active_hermes_home());profile=get_active_profile_name()
        if profile!='biggy' or home!=Path(get_hermes_home_for_profile('biggy')):return j(handler,{'error':'Authenticated active Biggy profile required'},status=403)
        query=parse_qs(parsed.query,keep_blank_values=True)
        if any(len(v)!=1 for v in query.values()):return j(handler,{'error':'Duplicate shared query'},status=400)
        body=None
        if post:
            import json
            if handler.headers.get('Transfer-Encoding'):raise ValueError('Chunked shared body refused')
            length=_safe_content_length(handler,13*1024*1024)
            if length<=0:raise ValueError('Shared JSON body required')
            raw=handler.rfile.read(length)
            if len(raw)!=length:raise ValueError('Truncated shared JSON body')
            body=json.loads(raw.decode('utf-8'))
            if not isinstance(body,dict):raise ValueError('Shared object body required')
        # Server-derived identity, never selected by body/query/header. Runtime uses
        # existing upstream owner bridge; no local Workspace store or new transport.
        sources=SharedBackendRuntime(profile='biggy',session_id='authenticated-owner-gui',home=home,admit=False)
        if parsed.path.startswith('/api/biggy/shared/records/'):
            ctx=RequestContext(home,profile,'owner',True,frozenset({'records_read','records_write','records_initialize'}))
            status,value=production_http(ctx,'POST' if post else 'GET',parsed.path,body=body,query=query,headers=handler.headers,**sources.factories())
            return j(handler,value,status=status)
        prefix='/api/biggy/shared/tasks/'
        if not parsed.path.startswith(prefix):return j(handler,{'error':'Unknown shared route'},status=404)
        if post:
            if parsed.path!=prefix+'action' or query:return j(handler,{'error':'Unknown shared task mutation'},status=404)
            if handler.headers.get('X-Biggy-Shared-Binding')!=sources.facade.binding or handler.headers.get('X-Biggy-Shared-Profile')!='biggy':return j(handler,{'error':'Original active task authority required'},status=409)
            value=sources.facade.mutate(validate_call({'tool':'pa_workspace_mutate','access':'write','arguments':body})['arguments'])
        elif parsed.path==prefix+'catalog':
            if set(query)-{'limit','offset'}:raise ValueError('Unknown task query')
            value=sources.facade.catalog(**{k:int(v[0]) for k,v in query.items()})
        elif parsed.path==prefix+'receipt':
            args={k:v[0] for k,v in query.items()};validate_call({'tool':'pa_workspace_receipt','access':'read','arguments':args});value=sources.facade.reconcile(**args)
        else:return j(handler,{'error':'Unknown shared task route'},status=404)
        return j(handler,value)
    except Exception:
        # Parsing/profile/storage/transport exceptions do not prove that an earlier
        # request had no effect; clients retain their original operation envelope.
        return j(handler,{'error':'Shared authority unavailable; retain the original operation and draft.','state':'outcome_unknown','resend':False},status=503)
