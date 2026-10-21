"""Three-turn, owner-scoped live read trial. No write tools; no automatic replay."""
import concurrent.futures,json,sqlite3,time,uuid,re,math,urllib.parse
from pathlib import Path
_POOL=concurrent.futures.ThreadPoolExecutor(max_workers=3,thread_name_prefix='pa-advisory')
_ACTION=re.compile(r'\b(book|booking|reserve|reservation|purchase|pay|cancel|send|call|delete|change)\b',re.I)

def _root():
 from api.config import STATE_DIR
 return Path(STATE_DIR)/'parallel-live-trial'
def _connect(root):
 db=sqlite3.connect(root/'ledger.sqlite',timeout=2)
 db.execute('create table if not exists turns(rid text primary key,sid text,input_hash text,state text,result text)');return db

def _advisory(message,context,rid,root):
 start=time.monotonic()
 try:
  from api.models import new_session
  from api.routes import _request_core_voice
  session=new_session(profile='biggy',model='openai/gpt-oss-120b',model_provider='lmstudio');session.title='Parallel live trial — GPT advisory'
  prompt='Discussion only. Interpret this request and context; do not execute tools, request a handoff, book, or claim results. The local read branch already owns execution. '+json.dumps({'request':message,'context':context})
  reply=_request_core_voice(session,prompt,conversation_request_id='advisory-'+rid,discussion_only=True,personality='biggy',history=[],system_context='Advisory reasoning only; never dispatch or claim tool results.')
  session.messages=[{'role':'user','content':prompt},{'role':'assistant','content':reply.get('reply') or reply.get('error') or ''}];session.save()
  out={'seconds':round(time.monotonic()-start,3),'reply':reply.get('reply'),'delivery_state':reply.get('delivery_state'),'tool_dispatch_enabled':False}
 except Exception as exc:out={'error':type(exc).__name__,'tool_dispatch_enabled':False}
 p=root/(rid+'-gpt.json');p.write_text(json.dumps(out));p.chmod(0o600)

def try_turn(session,message,request_id):
 root=_root();flag=root/'control.json'
 try:config=json.loads(flag.read_text())
 except (OSError,ValueError):return None
 if not config.get('enabled') or config.get('session_id')!=session.session_id or time.time()>config.get('expires_at',0):return None
 if not isinstance(request_id,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,100}',request_id):return None
 text=re.sub(r'\b(?:no booking|do not book|don.t book)\b','',message,flags=re.I)
 if _ACTION.search(text):return None
 from api.active_trip_context import active_trip_context
 trip_context=active_trip_context(session) or {}
 if not re.search(r'\b(map|route|hotel|lodging|accommodations?|closest|compare|nearer)\b',message,re.I):return None
 from api.biggy_owner_route_origin import resolve_explicit_owner_route_origin,extract_owner_supplied_origin
 origin=extract_owner_supplied_origin(message) or trip_context.get('origin') or (resolve_explicit_owner_route_origin() or {}).get('label')
 if not origin:return None
 from datetime import datetime
 from zoneinfo import ZoneInfo
 context={'active_trip':trip_context,'origin':origin,'current_date':datetime.now(ZoneInfo('America/Chicago')).date().isoformat()}
 with _connect(root) as db:
  if db.execute('select 1 from turns where rid=?',(request_id,)).fetchone():return {'status':'routing_error','routed':{'delivery_state':'delivery_uncertain','error':'Trial request already reserved; nothing resent.'}}
  if db.execute('select count(*) from turns').fetchone()[0]>=min(int(config.get('max_rounds',3)),3):return None
 from api.pa_parallel_router_trial import route_local,PREFIX
 started=time.monotonic()
 local=route_local(PREFIX+' '+message,context,model='qwen/qwen3.5-35b-a3b')
 if not local.get('ok'):return None
 plan=local['candidate']
 if plan.get('lane')!='travel' or plan.get('needs_clarification') or any(t not in ['maps','lodging','research'] for t in plan.get('tools',[])):return None
 if not isinstance(plan.get('destination'),str) or not plan['destination'] or len(plan['destination'])>240:return None
 if plan.get('followup') and not re.search(r'\b(closest|nearest|nearer|distance)\b',message,re.I):return None
 import hashlib
 digest=hashlib.sha256(message.encode()).hexdigest()
 with _connect(root) as db:
  db.execute('begin immediate')
  if db.execute('select 1 from turns where rid=?',(request_id,)).fetchone():return {'status':'routing_error','routed':{'delivery_state':'delivery_uncertain','error':'Trial request already reserved; nothing resent.'}}
  count=db.execute('select count(*) from turns').fetchone()[0]
  if count>=min(int(config.get('max_rounds',3)),3):return None
  db.execute('insert into turns values(?,?,?,?,?)',(request_id,session.session_id,digest,'reserved',None))
 # GPT advisory and local evidence now run together; neither waits for GPT.
 _POOL.submit(_advisory,message,context,request_id,root)
 try:
  if plan.get('followup') and trip_context:
   prior=next((r for r in reversed(session.messages) if r.get('role')=='assistant' and r.get('map_view_model')),None)
   if not prior:raise ValueError('retained trip unavailable')
   mv=prior['map_view_model'];groups=(prior.get('trip_plan_view_model') or {}).get('categories',[])
   hotels=next((g.get('options',[]) for g in groups if g.get('category')=='lodging'),[])
   ranked=[]
   for h in hotels:
    q=urllib.parse.parse_qs(urllib.parse.urlsplit(h.get('url','')).query).get('query',[''])[0]
    try:lon,lat=map(float,q.split(','))
    except ValueError:continue
    d=mv['destination'];p1,p2=map(math.radians,[d['lat'],lat]);a=math.sin((p2-p1)/2)**2+math.cos(p1)*math.cos(p2)*math.sin(math.radians(lon-d['lon'])/2)**2
    ranked.append((6371*2*math.atan2(math.sqrt(a),math.sqrt(1-a)),h))
   if not ranked:raise ValueError('retained coordinates unavailable')
   ranked.sort(key=lambda x:x[0]);reply='Among the retained listings, '+', '.join(f'{h["name"]}, {km:.2f} kilometers' for km,h in ranked[:3])+'. Those are straight-line distances to the stadium, not walking routes. Room availability and rates are unverified.'
   routed={'reply':reply,'trip_plan_view_model':prior.get('trip_plan_view_model'),'citations':[{'title':h['name'],'url':h['url']} for _,h in ranked[:3]]}
  else:
   from api.argus_travel import plan_trip
   result=plan_trip(origin=origin,destination=plan['destination'])
   if not result.get('ok'):raise ValueError('route evidence unavailable')
   groups=result['recommendation_view_models'];hotels=next((g.get('options',[]) for g in groups if g.get('category')=='lodging'),[])
   miles=result['map_view_model']['route']['distance_m']/1609.344
   reply=f'The route to {plan["destination"]} is about {miles:.0f} miles. '+('Nearby public lodging listings include '+', '.join(h['name'] for h in hotels[:3])+'. ' if hotels else 'No nearby lodging listings were returned. ')+ 'The map and listings are on screen; date-specific availability and rates are unverified.'
   routed={'reply':reply,'map_view_model':result['map_view_model'],'trip_plan_view_model':{'schema':'jarvis.trip_plan_view_model.v1','categories':groups},'recommendation_view_model':next((g for g in groups if g['category']=='lodging'),{}),'citations':[{'title':h['name'],'url':h['url']} for h in hotels]}
  routed.update(backend='pa_parallel_live_trial',delivery_state='completed',voice_personality='argus',assistant_identity='argus',timing={'request_id':request_id,'lane':'a3b_parallel_live_trial','router_ms':local['seconds']*1000,'final_text_ms':round((time.monotonic()-started)*1000,2)})
  with _connect(root) as db:db.execute('update turns set state=?,result=? where rid=?',('completed',json.dumps(routed),request_id))
  return {'status':'completed','routed':routed}
 except Exception as exc:
  with _connect(root) as db:db.execute('update turns set state=?,result=? where rid=?',('failed',json.dumps({'error':type(exc).__name__}),request_id))
  return {'status':'routing_error','routed':{'delivery_state':'delivery_uncertain','error':'Local trial read did not complete; nothing was resent.'}}
