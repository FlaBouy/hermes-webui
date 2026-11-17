"""Finite owner-selected Notes/Review data context; never source/write authority."""
from __future__ import annotations
import hashlib,json
from pathlib import Path
from api.briefing_curation import reference,instant,Conflict,Unavailable
SCHEMA='briefing-source-context-v1'
NAMESPACES=frozenset({'biggy_note','project_review'})
ORIGIN={'module':'workspace','scope_id':'briefing_sources','source':'briefing_sources','provenance':'owner_gui'}
KEYS={'schema','ref','title','body','status','coverage','source_time','source_clock_encoding','body_truncated','module_context'}
BODY_LIMIT=12000

def canonical(value):
 return json.dumps(value,sort_keys=True,ensure_ascii=False,allow_nan=False).encode('utf-8')
def snapshot_hash(value):return hashlib.sha256(canonical(value)).hexdigest()
def validate(value):
 """Return an exact copy or None; acquisition clocks deliberately are not part of this snapshot."""
 try:
  if not isinstance(value,dict) or set(value)!=KEYS or value['schema']!=SCHEMA:return None
  ref=reference(value['ref'])
  if ref['namespace'] not in NAMESPACES or value['module_context']!=ORIGIN:return None
  for key,maximum in (('title',240),('body',BODY_LIMIT),('status',100),('coverage',1000),('source_clock_encoding',100)):
   if not isinstance(value[key],str) or len(value[key])>maximum:return None
  if not value['title'].strip() or type(value['body_truncated']) is not bool:return None
  instant(value['source_time'],True)
  if len(canonical(value))>64000:return None
  return json.loads(canonical(value))
 except (ValueError,TypeError,KeyError,UnicodeError,OverflowError):return None

def project(detail):
 """Project only stable saved content and source modified-clock; no fetched/observed time."""
 row=detail['record'];ref=reference(row['ref'])
 if ref['namespace'] not in NAMESPACES:raise ValueError('This source does not support discussion')
 body=row['body']
 if not isinstance(body,str):raise ValueError('Invalid source body')
 value={'schema':SCHEMA,'ref':ref,'title':row['title'],'body':body[:BODY_LIMIT],
        'status':row['status'],'coverage':detail['coverage'],'source_time':row['source_time'],
        'source_clock_encoding':row['source_clock_encoding'],
        'body_truncated':bool(row.get('body_truncated',False)) or len(body)>BODY_LIMIT,'module_context':dict(ORIGIN)}
 if len(canonical(value))>64000:
  # Retain a deterministic prefix for escape-heavy valid text, without breaking source detail.
  low,high=0,len(value['body'])
  value['body_truncated']=True
  while low<high:
   middle=(low+high+1)//2;value['body']=body[:middle]
   if len(canonical(value))<=64000:low=middle
   else:high=middle-1
  value['body']=body[:low]
 validated=validate(value)
 if validated is None:raise ValueError('Source discussion context is unavailable')
 return validated

def qualify(value,home:Path,*,sources_factory=None):
 """Before accepted user/native turn, compare exact captured data against a fresh authoritative read."""
 frozen=validate(value)
 if frozen is None:raise ValueError('Invalid briefing source snapshot')
 if sources_factory is None:
  from api.briefing_sources import Sources
  sources_factory=Sources
 sources=sources_factory(home)
 try:current=project(sources.detail(frozen['ref']))
 except Conflict:raise
 except (OSError,ValueError,TypeError,KeyError) as exc:
  raise Unavailable('Selected source is unavailable. Your question is retained; nothing was submitted.') from None
 if current!=frozen:
  raise Conflict('Selected source changed. Open its current version before discussing; your question is retained.')
 return frozen

def identity(value):
 snapshot=validate(value)
 if snapshot is None:raise ValueError('Invalid briefing source snapshot')
 ref=snapshot['ref'];return ref['id'],ref['observed_revision']

def preaccept(session,body,*,home=None,sources_factory=None):
 """Exact finite pre-submit refusal. Never claims an uncertain submitted turn was rejected."""
 value=body.get('workspace_discussion')
 if not isinstance(value,dict) or value.get('schema')!=SCHEMA:return None
 frozen=validate(value)
 if frozen is None:return {'error':'Invalid briefing source snapshot','_status':400}
 try:
  if str(getattr(session,'profile','') or '').lower()!='biggy':raise Conflict('Open a Biggy conversation before discussing this source.')
  if home is None:
   from api.profiles import get_active_hermes_home
   home=get_active_hermes_home()
  qualify(frozen,home,sources_factory=sources_factory)
  return None
 except (Conflict,Unavailable) as exc:
  return {'error':str(exc),'_status':409 if isinstance(exc,Conflict) else 503,
          'status':'briefing_source_changed' if isinstance(exc,Conflict) else 'briefing_source_unavailable',
          'session_id':str(getattr(session,'session_id','') or ''),'request_id':body.get('request_id'),
          'workspace_snapshot_hash':snapshot_hash(frozen),'native_journal_submission':False,'question_retained':True}
