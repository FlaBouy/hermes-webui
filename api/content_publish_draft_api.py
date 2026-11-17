"""Existing authenticated Content tool -> durable draft session -> dedicated actor."""
import json,time,uuid
from pathlib import Path
from api import content_poc as core
from api.content_publish_session import locations,request,execution_request
from api.content_publish_draft_flow import Flow,KIND,policy
from api.content_publish_execution import private_json

class DraftAPI:
 def __init__(self,workflow,session=request,transport=execution_request):self.w=workflow;self.session=session;self.transport=transport;self.runtime=locations()[0]
 def read(self,operation):
  if str(uuid.UUID(operation))!=operation:raise ValueError('Canonical draft UUID required')
  with self.w.store.db() as db:row=db.execute('select payload from jobs where id=?',(operation,)).fetchone()
  if not row:raise core.Conflict('Draft session absent')
  value=json.loads(row[0])
  if value.get('kind')!=KIND or value['package']['profile_binding']!=self.w.content.binding_id:raise core.Conflict('Draft session belongs to another profile')
  if value['state']=='prepared' and value.get('delivery_fenced_at'):value=dict(value,state='unknown',phase='delivery_intent')
  return value
 def start(self,operation,values):
  if str(uuid.UUID(operation))!=operation:raise ValueError('Canonical draft UUID required')
  core.exact(values,'selection review_hash confirmed draft_protocol')
  if values['confirmed'] is not True or type(values['draft_protocol']) is not int or values['draft_protocol']!=1:raise core.Conflict('Exact draft preview confirmation required')
  # Approval/withdrawal is checked before even querying the live actor.
  grant=private_json(self.runtime/'draft-session-approval.json')
  if not grant or not isinstance(grant.get('session_binding'),str):raise core.Unavailable('Fresh draft-session approval required')
  binding=grant['session_binding'];flow=Flow(self.w,None,{'session_binding':binding},self.runtime,None,None,None)
  item,_=flow.current(values['selection']);policy(self.runtime,item,binding)
  with self.w.store.db() as db:existing=db.execute('select 1 from jobs where id=?',(operation,)).fetchone()
  if existing:return self.read(operation)
  status=self.session('status')['result']
  if status.get('session_binding')!=binding or status.get('draft_protocol_version')!=1 or status.get('profile')!=str(locations()[1]) or status.get('state') not in {'login_window_ready','qualified_readonly'}:raise core.Unavailable('Qualified dedicated draft actor is unavailable')
  dispatch=str(uuid.uuid4());flow.create(operation,values['selection'],values['review_hash'],dispatch)
  with self.w.store.db() as db,db:
   db.execute('BEGIN IMMEDIATE');value=json.loads(db.execute('select payload from jobs where id=?',(operation,)).fetchone()[0])
   if value.get('delivery_fenced_at'):return self.read(operation)
   value.update(delivery_fenced_at=time.time());db.execute('update jobs set payload=? where id=?',(core.canonical(value).decode(),operation))
  try:
   receipt=self.transport('draft_package',operation,dispatch,timeout=120);result=receipt['result']
   if result.get('id')!=operation or result.get('dispatch_id')!=dispatch or result.get('package_sha256')!=item['package_sha256']:raise core.Conflict('Uncorrelated draft actor reply')
  except Exception:
   with self.w.store.db() as db,db:
    value=json.loads(db.execute('select payload from jobs where id=?',(operation,)).fetchone()[0])
    if value['state']!='draft_ready':value.update(state='unknown',reason='Draft delivery/result uncertain; read existing outcome, never replay');db.execute('update jobs set payload=? where id=?',(core.canonical(value).decode(),operation))
  return self.read(operation)
 def reconcile(self,operation):
  value=self.read(operation)
  if value['state']!='unknown':return value
  policy(self.runtime,value['package'],value['session_binding'])
  self.transport('draft_package_observe',operation,value['dispatch_id'],timeout=30)
  return self.read(operation)
