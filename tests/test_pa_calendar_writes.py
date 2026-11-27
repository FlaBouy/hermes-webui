import copy,json,uuid
from types import SimpleNamespace
import pytest
from api import biggy_pa_sources as source,biggy_pa_tools as tools,pa_calendar_writes as cal
class Error(Exception):
 def __init__(self,status):self.resp=SimpleNamespace(status=status)
class Request:
 def __init__(self,run):self.run=run;self.headers={}
 def execute(self,**kw):assert kw=={'num_retries':0};return self.run(self)
class Google:
 def __init__(self):
  self.saved={};self.effects=[];self.timeout=False;self.race=False;self.tamper=False
  self.sources=[{'id':'primary','summary':'Personal','primary':True,'access_role':'owner'},{'id':'chaos-id','summary':'Scheduled Chaos','primary':False,'access_role':'owner'}]
  self.metadata={'primary':{'id':'flabouy@gmail.com','summary':'Personal','primary':True,'accessRole':'owner','timeZone':'America/Chicago'},'chaos-id':{'id':'chaos-id','summary':'Scheduled Chaos','primary':False,'accessRole':'owner','timeZone':'America/Chicago'}}
 def calendarList(self):return SimpleNamespace(get=lambda **k:Request(lambda r:copy.deepcopy(self.metadata[k['calendarId']])))
 def events(self):return self
 def get(self,**k):
  def run(r):
   if (k['calendarId'],k['eventId']) not in self.saved:raise Error(404)
   item=copy.deepcopy(self.saved[k['calendarId'],k['eventId']])
   if self.tamper:item['summary']='Concurrent title'
   return item
  return Request(run)
 def insert(self,**k):
  def run(r):
   assert k['sendUpdates']=='none';body=copy.deepcopy(k['body']);key=k['calendarId'],body['id']
   if key in self.saved:raise Error(409)
   body.update(etag='"v1"',status='confirmed');self.saved[key]=body;self.effects.append(('insert',k))
   if self.timeout:raise TimeoutError()
   return copy.deepcopy(body)
  return Request(run)
 def patch(self,**k):
  def run(r):
   assert k['sendUpdates']=='none';key=k['calendarId'],k['eventId'];old=self.saved[key]
   if self.race:old['etag']='"raced"'
   if r.headers.get('If-Match')!=old['etag']:raise Error(412)
   self.saved[key]={**old,**copy.deepcopy(k['body']),'etag':'"v2"'};self.effects.append(('patch',k))
   if self.timeout:raise TimeoutError()
   return copy.deepcopy(self.saved[key])
  return Request(run)
@pytest.fixture
def g(tmp_path,monkeypatch):
 import api.profiles
 google=Google();monkeypatch.setattr(api.profiles,'get_active_hermes_home',lambda:tmp_path)
 for name,fn in {'_daily_profile':lambda h:'profile:test','_daily_fence':lambda:(1,2,3,4,5,6,7),'_daily_account':lambda:cal.ACCOUNT,'_calendar_sources':lambda **k:(copy.deepcopy(google.sources),''),'_google_service':lambda *a:google,'_require_scope':lambda *a:None,'_daily_invalidate_calendar_cache':lambda:None}.items():monkeypatch.setattr(source,name,fn)
 return google

def fields():return {'summary':'Private review','start':'2026-11-25T09:00:00-06:00','end':'2026-11-25T10:00:00-06:00','timezone':'America/Chicago','location':'Study','description':'Keep me'}
def payload(calendar='primary',event=None):return {'schema':cal.SCHEMA,'operation_id':str(uuid.uuid4()),'expected':source.calendar_write_context(calendar,event)['expected'],'fields':fields(),'mode':'save'}
def create(g,calendar='primary'):
 p=payload(calendar);r=source.create_calendar_event(p);assert r['ok'];return p,r

def test_create_read_update_read_exact_distinct_calendar(g):
 p,r=create(g,'chaos-id');assert r['calendar_id']=='chaos-id';q=payload('chaos-id',r['event']['id']);q['fields']={'summary':'Updated'}
 result=json.loads(tools.calendar_update({**q, 'changed_fields': list(q['fields'])}));assert result['ok'];event=source.calendar_write_context('chaos-id',r['event']['id'])['event'];assert event['summary']=='Updated';assert event['location']=='Study';assert event['description']=='Keep me';assert event['start']==r['event']['start'];assert len(g.effects)==2

def test_primary_scheduled_chaos_alias(g):
 g.sources=g.sources[:1];g.sources[0]['summary']='Scheduled Chaos';g.metadata['primary']['summary']='Scheduled Chaos'
 assert source.calendar_write_context('primary')['expected']==source.calendar_write_context('Scheduled Chaos')['expected'];create(g,'Scheduled Chaos');assert g.effects[0][1]['calendarId']=='flabouy@gmail.com'
@pytest.mark.parametrize('target',['shared-id','Unknown','egscalendar'])
def test_wrong_target_never_redirected(g,target):
 with pytest.raises(PermissionError):payload(target)
 assert not g.effects

def test_duplicate_name_and_nonowner_denied(g):
 g.sources.append({'id':'other','summary':'Scheduled Chaos','access_role':'reader'})
 with pytest.raises(PermissionError):payload('Scheduled Chaos')
 g.sources[1]['access_role']='writer'
 with pytest.raises(PermissionError):payload('chaos-id')

def test_wrong_account(g,monkeypatch):
 p=payload();monkeypatch.setattr(source,'_daily_account',lambda:'google:wrong')
 with pytest.raises(PermissionError):source.create_calendar_event(p)
 assert not g.effects
@pytest.mark.parametrize('key',['binding_id','account_id','calendar_id','generation'])
def test_tampered_binding(g,key):
 p=payload();p['expected'][key]='wrong'
 with pytest.raises(PermissionError):source.create_calendar_event(p)
 assert not g.effects

def test_replay_content_change_and_check(g):
 p,r=create(g);assert source.create_calendar_event(p)['ok'];p['mode']='check';assert source.create_calendar_event(p)['ok'];assert len(g.effects)==1;p['fields']['summary']='Different'
 with pytest.raises(ValueError):source.create_calendar_event(p)
 assert len(g.effects)==1

def test_timeout_after_commit_check_recovers(g):
 p=payload();g.timeout=True;assert source.create_calendar_event(p)['status']=='unknown';g.timeout=False;p['mode']='check';assert source.create_calendar_event(p)['ok'];assert len(g.effects)==1

def test_reserved_no_result_never_resends(g):
 p=payload();home,*_=cal._binding(source);cal._reserved(home,p['operation_id'],cal.digest({'action':'create','expected':p['expected'],'fields':p['fields']}),True)
 assert source.create_calendar_event(p)['status']=='unknown';assert not g.effects

def test_check_new_is_readonly(g):
 p=payload();p['mode']='check';assert source.create_calendar_event(p)['status']=='not_submitted';assert not g.effects

def test_stale_etag_and_ifmatch_race(g):
 p,r=create(g);q=payload('primary',r['event']['id']);q['fields']={'location':'Desk'};g.saved['flabouy@gmail.com',r['event']['id']]['etag']='"new"'
 with pytest.raises(ValueError):source.update_calendar_event(q)
 q=payload('primary',r['event']['id']);q['fields']={'location':'Desk'};g.race=True;assert source.update_calendar_event(q)['status']=='conflict';assert len(g.effects)==1

def test_update_replay_empty_clear(g):
 p,r=create(g);q=payload('primary',r['event']['id']);q['fields']={'description':''};assert source.update_calendar_event(q)['event']['description']=='';assert source.update_calendar_event(q)['ok'];assert len(g.effects)==2
@pytest.mark.parametrize('field,value',[('attendees',[{'email':'someone@example.test'}]),('recurrence',['RRULE:FREQ=WEEKLY']),('organizer',{'self':False})])
def test_external_invited_recurring_denied(g,field,value):
 p,r=create(g);g.saved['flabouy@gmail.com',r['event']['id']][field]=value
 with pytest.raises(PermissionError):source.calendar_write_context('primary',r['event']['id'])
 assert len(g.effects)==1

def test_all_day_exclusive(g):
 p=payload();p['fields']={'summary':'Day','start':'2026-11-25','end':'2026-11-27','all_day':True};assert source.create_calendar_event(p)['event']['end']=={'date':'2026-11-27'}
@pytest.mark.parametrize('changes',[{'start':'2026-11-25T09:00:00'},{'start':'2026-03-08T02:30:00-06:00'},{'end':'2026-11-25T08:00:00-06:00'},{'attendees':[]},{'timezone':'Fake/Zone'},{'all_day':'true'}])
def test_invalid_zero_effects(g,changes):
 p=payload();p['fields'].update(changes)
 with pytest.raises((ValueError,KeyError)):source.create_calendar_event(p)
 assert not g.effects

def test_readback_mismatch_unknown(g):
 p=payload();g.tamper=True;assert source.create_calendar_event(p)['status']=='unknown';assert len(g.effects)==1

def test_delete_denied_all_entries(g):
 assert json.loads(tools.calendar_delete({'event_id':'any','confirmed':True}))['ok'] is False
 with pytest.raises(PermissionError):source.delete_calendar_event({'event_id':'any','confirmed':True})
 assert not g.effects

def test_tool_schema():
 specs={n:p for n,d,p,h in tools.TOOLS};assert set(specs['pa_calendar_update']['properties']['expected']['required'])=={'binding_id','account_id','calendar_id','generation','event_id','etag'}
 assert specs['pa_calendar_create']['properties']['fields']['additionalProperties'] is False

def test_private_visibility_and_preserved_update(g):
 p,r=create(g);assert g.saved['flabouy@gmail.com',r['event']['id']]['visibility']=='private'
 q=payload('primary',r['event']['id']);q['fields']={'location':'Desk'};assert source.update_calendar_event(q)['ok'];assert g.saved['flabouy@gmail.com',r['event']['id']]['visibility']=='private'
 g.saved['flabouy@gmail.com',r['event']['id']]['visibility']='public'
 with pytest.raises(PermissionError):source.calendar_write_context('primary',r['event']['id'])

def test_authority_expiry_at_effect_prevents_write(g):
 p=payload();checks=[]
 def live():
  checks.append(1)
  if len(checks)>1:raise PermissionError('Expired')
 with pytest.raises(PermissionError):source.create_calendar_event(p,_authority_check=live)
 assert not g.effects

def test_tool_move_inherits_exact_zone_duration_and_preserves_unrequested_fields(g):
 p,r=create(g);q=payload('primary',r['event']['id']);q['fields']={'start':'2026-11-25T11:00:00-06:00','summary':'','description':'','timezone':None};q['changed_fields']=['start'];r2=json.loads(tools.calendar_update(q));assert r2['ok'];assert r2['event']['start']['dateTime']=='2026-11-25T11:00:00-06:00';assert r2['event']['end']['dateTime']=='2026-11-25T12:00:00-06:00';assert r2['event']['description']=='Keep me';assert r2['event']['summary']=='Private review'

def test_tool_timed_create_inherits_calendar_zone(g):
 p=payload();p['fields'].pop('timezone');assert json.loads(tools.calendar_create(p))['ok']

def test_tool_all_day_ignores_extraneous_zone(g):
 p=payload();p['fields']={'summary':'Day','start':'2026-11-25','end':'2026-11-26','all_day':True,'timezone':'America/Chicago'};assert json.loads(tools.calendar_create(p))['ok']

def test_tool_mismatched_offset_fails_without_effect(g):
 p,r=create(g);q=payload('primary',r['event']['id']);q['fields']={'start':'2026-11-25T11:00:00-05:00'};q['changed_fields']=['start'];assert json.loads(tools.calendar_update(q))['ok'] is False;assert len(g.effects)==1

class Handler:
 def __init__(self,headers,body=None,path='/api/biggy/pa/calendar-action'):
  import io
  raw=json.dumps(body).encode() if body is not None else b'';self.headers={'Host':'127.0.0.1:19106','Origin':'http://127.0.0.1:19106','Content-Type':'application/json','Content-Length':str(len(raw)),**headers};self.rfile=io.BytesIO(raw);self.wfile=io.BytesIO();self.path=path;self.client_address=('127.0.0.1',12345);self.status=None
 def send_response(self,status):self.status=status
 def send_header(self,*a):pass
 def end_headers(self):pass

def signed_headers(auth_type=None,profile=None):
 from api import auth
 cookie=auth.create_session(auth_type=auth_type,bound_profile=profile)
 return {'Cookie':f'{auth.COOKIE_NAME}={cookie}',auth.CSRF_HEADER_NAME:auth.csrf_token_for_session(cookie)}

def test_actual_signed_legacy_http_bridge_create(g):
 from api.pa_calendar_http import handle
 from urllib.parse import urlsplit
 p=payload();h=Handler(signed_headers(),{**p,'action':'create'});handle(h,urlsplit(h.path),post=True);assert h.status==200;assert json.loads(h.wfile.getvalue())['ok'];assert len(g.effects)==1

@pytest.mark.parametrize('alter',['cookie_free','trusted','cross_origin','missing_csrf','legacy_schema','bad_content','partial_voice_identity'])
def test_http_authority_and_contract_refusals(g,alter):
 from api.pa_calendar_http import handle
 from urllib.parse import urlsplit
 headers=signed_headers('trusted') if alter=='trusted' else signed_headers();p={**payload(),'action':'create'}
 if alter=='cookie_free':headers={}
 if alter=='cross_origin':headers['Origin']='https://untrusted.example'
 if alter=='missing_csrf':headers.pop('X-Hermes-CSRF-Token')
 if alter=='legacy_schema':p={'action':'create','summary':'Old contract'}
 if alter=='bad_content':headers['Content-Type']='text/plain'
 if alter=='partial_voice_identity':headers['X-Biggy-Calendar-Owner']='someone'
 h=Handler(headers,p);handle(h,urlsplit(h.path),post=True);assert h.status>=400;assert not g.effects;assert h.close_connection

def test_concurrent_same_operation_at_most_one_effect(g):
 from concurrent.futures import ThreadPoolExecutor
 p=payload()
 def run():
  try:return source.create_calendar_event(copy.deepcopy(p))
  except Exception:return {'ok':False}
 with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(lambda _:run(),range(2)))
 assert len(g.effects)==1;assert any(r.get('ok') for r in results)

def test_symlink_operation_directory_refused_without_effect(g,tmp_path):
 home,*_=cal._binding(source);(home/'webui-state').mkdir();outside=home/'unrelated';outside.mkdir();(home/'webui-state/calendar-operations').symlink_to(outside,target_is_directory=True)
 with pytest.raises(OSError):source.create_calendar_event(payload())
 assert not g.effects;assert not list(outside.iterdir())
