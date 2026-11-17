"""Auth-injected adapter. It does not authenticate client-supplied identity."""
import base64
from urllib.parse import unquote
from api.biggy_structured_records import Store,Conflict,Denied
from api.biggy_records_schema import TOOL_SCHEMAS
class Adapter:
    def __init__(self,store,*,profile=None,actor=None,authorized=False):
        self.store=store; self.profile=profile; self.actor=actor; self.authorized=authorized
    def dispatch(self,tool_name,args=None):
        if not self.authorized or not self.profile or not self.actor: raise Denied('authenticated server context required')
        args=dict(args or {})
        if set(args)&{'profile','actor','authorized','binding'}: raise Denied('caller cannot supply authority')
        schema=TOOL_SCHEMAS.get(tool_name)
        if schema is None or set(args)-set(schema['properties']): raise ValueError('unsupported explicit tool arguments')
        if set(schema['required'])-set(args): raise ValueError('required explicit tool argument missing')
        ctx={'profile':self.profile,'actor':self.actor}; s=self.store
        if tool_name=='pa_records_reconcile_promotion': return s.reconcile_promotion(**args,**ctx)
        if tool_name=='pa_records_workflow': return s.workflow(**args,**ctx)
        if tool_name=='pa_records_promotion_intents': return {'items':s.promotion_intents(**ctx)}
        if tool_name=='pa_records_receipt': return s.receipt(**args,**ctx)
        if tool_name=='pa_records_catalog': return {'collections':s.list(kind='collection',**ctx),'views':s.list(kind='view',**ctx),'templates':s.list(kind='template',**ctx),'namespaces':['collection_record','workspace_task','workspace_project','biggy_note','office_planner_task'],'note':'Collection records only. Task/Note authorities remain external.'}
        if tool_name=='pa_records_import_intents': return {'items':s.import_intents(**ctx)}
        if tool_name=='pa_records_attachment_intents': return {'items':s.attachment_intents(**ctx)}
        if tool_name=='pa_records_export': return s.export_packet(**ctx)
        if tool_name=='pa_records_import': return s.import_packet(**args,**ctx)
        if tool_name=='pa_records_save_template': return s.save_template(**args,**ctx)
        if tool_name=='pa_records_populate_template': return s.populate_template(**args,**ctx)
        if tool_name=='pa_records_mutate': return s.mutate(args,**ctx)
        if tool_name=='pa_records_get': return s.get(**args,**ctx)
        if tool_name=='pa_records_search': return s.search(**args,**ctx)
        if tool_name=='pa_records_view': return s.view(**args,**ctx)
        if tool_name=='pa_records_backlinks': return s.backlinks(**args,**ctx)
        if tool_name=='pa_records_events': return {'items':s.events(**args,**ctx)}
        if tool_name=='pa_records_attach':
            encoded=args.pop('data_base64')
            if not isinstance(encoded,str) or len(encoded)>12*1024*1024: raise ValueError('attachment size')
            return s.attach(data=base64.b64decode(encoded,validate=True),**args,**ctx)
        if tool_name=='pa_records_attachment':
            a,data=s.attachment(**args,**ctx); return {'attachment':a,'data_base64':base64.b64encode(data).decode()}
        raise KeyError('unknown records tool')
    def http(self,method,path,body=None,query=None):
        try:
            q=query or {}; args={k:(v[0] if isinstance(v,list) else v) for k,v in q.items()}
            for key in ('offset','limit','revision','after'):
                if key in args: args[key]=int(args[key])
            routes={('GET','/records/catalog'):'pa_records_catalog',('POST','/records/workflow'):'pa_records_workflow',('POST','/records/workflow/reconcile'):'pa_records_reconcile_promotion',('GET','/records/promotion-intents'):'pa_records_promotion_intents',('GET','/records/export'):'pa_records_export',('GET','/records/attachment-intents'):'pa_records_attachment_intents',('GET','/records/import-intents'):'pa_records_import_intents',('POST','/records/import'):'pa_records_import',('POST','/records/template/save'):'pa_records_save_template',('POST','/records/template/populate'):'pa_records_populate_template',('POST','/records/action'):'pa_records_mutate',('GET','/records/search'):'pa_records_search',('POST','/records/backlinks'):'pa_records_backlinks',('GET','/records/events'):'pa_records_events',('POST','/records/attach'):'pa_records_attach'}
            tool=routes.get((method,path))
            if method=='GET' and path.startswith('/records/receipt/'):
                tool='pa_records_receipt';args['operation_id']=unquote(path[len('/records/receipt/'):])
            elif method=='GET' and path.startswith('/records/item/'):
                tool='pa_records_get';args['id']=unquote(path[len('/records/item/'):])
            elif method=='GET' and path.startswith('/records/view/'):
                tool='pa_records_view';args['id']=unquote(path[len('/records/view/'):])
            elif method=='GET' and path.startswith('/records/attachment/'):
                tool='pa_records_attachment'; parts=path[len('/records/attachment/'):].split('/')
                if len(parts)!=2: raise ValueError('attachment path')
                args.update(id=parts[0],attachment_id=parts[1])
            if tool is None: return 404,{'error':'unknown records route'}
            result=self.dispatch(tool,body if method=='POST' else args)
            return 200,result
        except Denied as e: return 403,{'error':str(e)}
        except Conflict as e: return 409,{'error':str(e)}
        except KeyError: return 404,{'error':'record or revision not found'}
        except (ValueError,TypeError,OverflowError) as e: return 400,{'error':str(e)}

# Production integration: router captures existing authenticated profile once.
# Client constraints are checked against it; they never select a path or account.
from dataclasses import dataclass
from pathlib import Path
import hashlib
import json
import sqlite3
import os,stat

PREFIX='/api/biggy/shared'
@dataclass(frozen=True)
class RequestContext:
    profile_home: Path
    profile_name: str
    actor: str
    authenticated: bool
    capabilities: frozenset
    @property
    def binding_id(self): return 'profile:'+hashlib.sha256(str(self.profile_home).encode()).hexdigest()[:24]
    def validate(self):
        if self.authenticated is not True or self.profile_name!='biggy' or self.actor not in {'owner','pa'} or not isinstance(self.capabilities,frozenset): raise Denied('Authenticated Biggy records context required')
        home=Path(self.profile_home)
        if not home.is_absolute() or '..' in home.parts or not home.is_dir() or home.stat().st_uid!=os.getuid() or home.is_symlink() or any(p.is_symlink() for p in home.parents):raise Denied('Canonical profile home required')
        return self

def production_store(context,*,initialize=False,resolver=None,promoter=None,promotion_receipt=None,promotion_account=None):
    context.validate()
    return Store(context.profile_home/'webui-state/shared-records',owner_binding=context.binding_id,initialize=initialize,resolver=resolver,promoter=promoter,promotion_receipt=promotion_receipt,promotion_account=promotion_account)

def writes_enabled():return os.environ.get('HERMES_WEBUI_BIGGY_RECORDS_WRITES','1').strip().lower() not in {'0','false','off','no'}

READ_TOOLS={'pa_records_catalog','pa_records_get','pa_records_search','pa_records_view','pa_records_backlinks','pa_records_events','pa_records_attachment','pa_records_export','pa_records_receipt','pa_records_attachment_intents','pa_records_import_intents','pa_records_promotion_intents'}
class BoundAdapter(Adapter):
    def __init__(self,store,*,context):
        context.validate();self.context=context
        super().__init__(store,profile=context.binding_id,actor=context.actor,authorized=True)
    def dispatch(self,tool_name,args=None):
        self.context.validate()
        if tool_name not in READ_TOOLS and not writes_enabled():raise Denied('Shared records writes are disabled; saved records remain readable')
        if tool_name not in READ_TOOLS and 'records_write' not in self.context.capabilities:raise Denied('Records write capability unavailable')
        args=dict(args or {})
        if tool_name=='pa_records_catalog' and not (self.store.root/'records.sqlite').exists():
            if args:raise ValueError('unsupported explicit catalog arguments')
            return {'initialized':False,'collections':[],'views':[],'templates':[],'binding_id':self.context.binding_id,'profile':self.context.profile_name,'account_id':self.context.binding_id,'writes_enabled':writes_enabled()}
        if tool_name=='pa_records_mutate' and isinstance(args.get('values'),dict) and (args.get('action')=='create' or 'provenance' in args['values']):
            args['values']={**args['values'],'provenance':'pa_proposal' if self.context.actor=='pa' else 'owner_statement'}
        return super().dispatch(tool_name,args)

def production_adapter(context,**factories):
    context.validate()
    if 'records_read' not in context.capabilities:raise Denied('Records capability unavailable')
    return BoundAdapter(production_store(context,**factories),context=context)

def _refusal_proof(adapter,body,status,request_path):
    """Only a serialized absent receipt+durable-intent check proves no effect.
    Never used for pre-profile-guard failures or storage/unknown failures.
    """
    if status not in {400,403,404,409} or not isinstance(body,dict) or not isinstance(body.get('operation_id'),str):return None
    operation=body['operation_id']
    if not 1<=len(operation)<=160:return None
    store=adapter.store
    if not (store.root/'records.sqlite').exists():return None
    key=hashlib.sha256((adapter.profile+':'+operation).encode()).hexdigest()+'.json'
    with store.db(write=True) as db:
        marker_path=store.client_request_path(operation)
        if not marker_path.exists():return None
        marker=store.read_client_request(marker_path)
        expected_hash=hashlib.sha256(json.dumps(body,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()).hexdigest()
        if marker['request_path']!=request_path or marker['payload_hash']!=expected_hash:return None
        if db.execute('SELECT 1 FROM receipts WHERE profile=? AND operation_id=?',(adapter.profile,operation)).fetchone():return None
        if any((folder/key).exists() or (folder/key).is_symlink() for folder in (store.intents,store.imports,store.promotions)):return None
    digest=hashlib.sha256(json.dumps(body,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()).hexdigest()
    return {'operation_id':operation,'payload_hash':digest,'binding_id':adapter.profile,'profile':'biggy','no_effect':True}

def production_http(context,method,path,*,body=None,query=None,headers=None,resolver=None,promoter=None,promotion_receipt=None,promotion_account=None):
    """Return status,payload; caller retains existing auth/Origin/CSRF gates.

    Root routes.py alone captures context and supplies bridge/Notes factories.
    Never pass values from JSON/query/header as context.profile_home/actor/account.
    """
    try:
        context.validate();headers=headers or {};path=path.removeprefix(PREFIX)
        if not path.startswith('/records/'):return 404,{'error':'Unknown shared records route'}
        if 'records_read' not in context.capabilities:raise Denied('Records capability unavailable')
        guarded=headers.get('X-Biggy-Shared-Binding') is not None or headers.get('X-Biggy-Shared-Profile') is not None
        if guarded and (headers.get('X-Biggy-Shared-Binding')!=context.binding_id or headers.get('X-Biggy-Shared-Profile')!=context.profile_name):raise Conflict('Active profile changed. Retain the original operation and draft.')
        if path.startswith('/records/receipt/') and (headers.get('X-Biggy-Shared-Binding')!=context.binding_id or headers.get('X-Biggy-Shared-Profile')!=context.profile_name):raise Conflict('Original record account required for receipt reconciliation')
        if method=='POST':
            if path!='/records/backlinks' and not writes_enabled():raise Denied('Shared records writes are disabled; saved records remain readable')
            if headers.get('X-Biggy-Shared-Binding')!=context.binding_id or headers.get('X-Biggy-Shared-Profile')!=context.profile_name:raise Conflict('Active profile changed. Retain this draft and reopen its original profile before saving.')
            if 'records_write' not in context.capabilities:raise Denied('Records write capability unavailable')
        kwargs=dict(resolver=resolver,promoter=promoter,promotion_receipt=promotion_receipt,promotion_account=promotion_account)
        if method=='POST' and path=='/records/initialize':
            if context.actor!='owner' or 'records_initialize' not in context.capabilities:raise Denied('Owner initialization capability required')
            if body!={'confirmed':True}:raise ValueError('Explicit empty-store initialization confirmation required')
            store=production_store(context,initialize=True,**kwargs)
            return 200,{'initialized':True,'binding_id':context.binding_id,'profile':context.profile_name,'schema_version':store.VERSION}
        adapter=production_adapter(context,**kwargs)
        if method=='GET' and path=='/records/catalog' and not (adapter.store.root/'records.sqlite').exists():
            return 200,{'initialized':False,'collections':[],'views':[],'templates':[],'binding_id':context.binding_id,'profile':context.profile_name,'account_id':context.binding_id,'writes_enabled':writes_enabled()}
        if method=='GET' and path.startswith('/records/receipt/'):
            op=path[len('/records/receipt/'):];q={k:v[0] if isinstance(v,list) and len(v)==1 else v for k,v in (query or {}).items()}
            if set(q)!={'payload_hash','request_path'}:raise ValueError('Original operation payload hash and route required')
            marker_path=adapter.store.client_request_path(op)
            if not marker_path.exists():return 200,{'state':'not_found','resend':False,'operation_id':op,'binding_id':context.binding_id,'payload_hash':q['payload_hash'],'request_path':q['request_path']}
            marker=adapter.store.read_client_request(marker_path)
            if marker['payload_hash']!=q['payload_hash'] or marker['request_path']!=q['request_path']:raise Conflict('Original operation identity differs; no reconciliation performed')
            result=adapter.store.receipt(op,profile=context.binding_id,actor=context.actor)
            return 200,{**result,'binding_id':context.binding_id,'payload_hash':marker['payload_hash'],'request_path':marker['request_path'],'profile':context.profile_name}
        if method=='POST' and isinstance(body,dict) and isinstance(body.get('operation_id'),str) and path!='/records/workflow/reconcile':adapter.store.pin_client_request(path,body)
        code,payload=adapter.http(method,path,body=body,query=query)
        if method=='POST' and code in {400,403,404,409} and isinstance(payload,dict):
            proof=_refusal_proof(adapter,body,code,path)
            if proof is not None:payload={**payload,'refusal_proof':proof}
        if isinstance(payload,dict):payload={**payload,'binding_id':context.binding_id,'profile':context.profile_name}
        if code==200 and path=='/records/catalog':payload.update(initialized=True,account_id=context.binding_id,writes_enabled=writes_enabled())
        return code,payload
    except Denied as exc:return 403,{'error':str(exc)}
    except Conflict as exc:return 409,{'error':str(exc)}
    except (sqlite3.Error,OSError):return 503,{'error':'Shared records storage is unavailable. Preserve the operation and reconcile its saved result before retrying.'}
    except (ValueError,TypeError) as exc:return 400,{'error':str(exc)}
