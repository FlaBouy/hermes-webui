"""Existing Biggy auth/CSRF dispatch boundary; server-derived profile only."""
import json,sqlite3
from urllib.parse import parse_qs
from api.briefing_curation import Curation,Conflict,Unavailable,MAX_BYTES
from api.briefing_sources import Sources

def captured():
 from api.profiles import get_active_hermes_home
 home=get_active_hermes_home()
 sources=Sources(home)
 return sources,Curation(home/'webui-state/briefing/curation.sqlite',sources.qualify)

def handle(handler,parsed,*,post=False):
 from api.helpers import j
 try:
  sources,store=captured()
  if post:
   if parsed.path!='/api/biggy/pa/briefing/curation':raise ValueError('Read-only source endpoint')
   if (handler.headers.get('Content-Type') or '').split(';',1)[0].strip().lower()!='application/json':raise ValueError('JSON required')
   length=int(handler.headers.get('Content-Length','0'))
   if not 0<length<=MAX_BYTES:raise ValueError('Invalid briefing request size')
   request=json.loads(handler.rfile.read(length))
   return j(handler,{**store.act(request),'binding_id':sources.binding_id})
  if len(parsed.query or '')>8192:raise ValueError('Source query is too large')
  query=parse_qs(parsed.query or '',keep_blank_values=True,max_num_fields=8)
  if parsed.path=='/api/biggy/pa/briefing/source':
   if set(query)!={'namespace','account_id','id','observed_revision'} or any(len(values)!=1 or not values[0] for values in query.values()):raise ValueError('Exact source identity required')
   detail=sources.detail({key:values[0] for key,values in query.items()})
   if detail['record']['ref']['namespace'] in {'biggy_note','project_review'}:
    from api.briefing_discussion import project
    detail['discussion_snapshot']=project(detail)
   return j(handler,detail)
  if parsed.path=='/api/biggy/pa/briefing/sources':
   if set(query)=={'namespace','mail_panel'} and query['namespace']==['mail_message'] and query['mail_panel']==['1']:
    from api.biggy_pa_sources import mail_panel_snapshot
    try:return j(handler,mail_panel_snapshot(sources.home))
    except Exception:return j(handler,{'error':'Mail account could not be qualified. Refresh before continuing.'},status=503)
   if set(query)=={'namespace','daily_date','timezone','calendar_ids'} and query['namespace']==['calendar_event']:
    if any(len(values)!=1 for values in query.values()) or len(query['calendar_ids'][0])>4096:raise ValueError('Invalid Daily calendar query')
    calendar_ids=json.loads(query['calendar_ids'][0])
    from api.biggy_pa_sources import daily_calendar_snapshot
    try:return j(handler,daily_calendar_snapshot(sources.home,query['daily_date'][0],query['timezone'][0],calendar_ids))
    except PermissionError:return j(handler,{'error':'Calendar account or destination is unavailable. Refresh before continuing.'},status=403)
    except RuntimeError:return j(handler,{'error':'Calendar could not be checked. Refresh before continuing.'},status=503)
   if any(len(values)!=1 or not values[0] or len(values[0])>512 for values in query.values()):raise ValueError('Source query fields are unsupported')
   if set(query)=={'namespace','calendar_id','event_id'} and query['namespace'][0]=='calendar_event':return j(handler,sources.resolved_snapshot('calendar_event',calendar_id=query['calendar_id'][0],event_id=query['event_id'][0]))
   if set(query)=={'namespace','id'} and query['namespace'][0] in {'workspace_task','office_planner'}:return j(handler,sources.resolved_snapshot(query['namespace'][0],ident=query['id'][0]))
   if set(query)-{'namespace'}:raise ValueError('Source query fields are unsupported')
   return j(handler,sources.snapshot(query.get('namespace',[None])[0]))
  if 'operation_id' in query or 'payload_hash' in query:
   if set(query)!={'operation_id','payload_hash'} or any(len(values)!=1 or not values[0] for values in query.values()):raise ValueError('Exact receipt query required')
   return j(handler,{**store.receipt(query['operation_id'][0],query['payload_hash'][0]),'binding_id':sources.binding_id})
  if set(query)-{'after','limit'} or any(len(values)!=1 for values in query.values()):raise ValueError('Invalid history query')
  return j(handler,{**store.snapshot(after=int(query.get('after',['0'])[0]),limit=int(query.get('limit',['100'])[0])),'binding_id':sources.binding_id})
 except (OSError,sqlite3.Error):return j(handler,{'error':'Briefing storage is unavailable. Check the retained operation before retrying.'},status=503)
 except Conflict as exc:return j(handler,{'error':str(exc)},status=409)
 except Unavailable as exc:return j(handler,{'error':str(exc)},status=503)
 except (ValueError,TypeError,KeyError,OverflowError) as exc:return j(handler,{'error':str(exc)},status=400)
