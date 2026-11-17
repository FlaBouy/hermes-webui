"""Persistent Biggy-owned stdio bridge; no hosted worker/Goal is required."""
import json,threading,time,uuid,os
from pathlib import Path
from rpc import Rpc
from biggy_workspace.private_spool import PrivateSpool
from biggy_workspace.chief_outbox import CHIEF_TARGET_ID
ROOT=Path(__file__).parent
class ProductBridge:
 def __init__(self,state,boot_rpc=None):
  self.root=ROOT;self.state=state;self.stop=threading.Event();self.thread=None;self.spool=PrivateSpool(state,self.root/'private-product',CHIEF_TARGET_ID);self.rpc=boot_rpc;self.booted=boot_rpc is not None
 def pulse(self,phase='waiting'):
  with self.state.chief_events:
   self.state.chief_worker_lease={'relay_id':CHIEF_TARGET_ID,'deadline':time.monotonic()+5,'phase':phase}
 def record(self,row,snapshot):
  frozen={k:row[k] for k in ['request_id','payload_hash','target_chief_id']}
  result=self.spool.command({'action':'record','relay_id':CHIEF_TARGET_ID,**frozen,'native_snapshot':snapshot,'recovery':True})
  self.spool.prune_confirmed();return result
 def loop(self):
  with (self.root/'product-stderr.log').open('ab') as err:
   try:
    if self.rpc is None:self.rpc=Rpc(err,experimental=True)
    def approval_needed(obj):
     self.state.chief_approval_needed=True
     self.state.chief_worker_error='Owner approval needed for '+str(obj.get('method'))+'; bridge cannot authorize it.'
    self.rpc.on_request=approval_needed
    if not self.booted:
     resumed=self.rpc.call('thread/resume',{'threadId':CHIEF_TARGET_ID})
     if resumed['thread']['id']!=CHIEF_TARGET_ID or resumed['thread'].get('historyMode')!='legacy':raise RuntimeError('own legacy product conversation resume mismatch')
    self.state.chief_product_transport={'ready':False};self.rpc.events.clear()
    while not self.stop.is_set():
     if self.rpc.p.poll() is not None:raise RuntimeError('Chief transport exited; reconnect required')
     if getattr(self.state,'chief_approval_needed',False):raise RuntimeError(self.state.chief_worker_error)
     # Observe EOF/approval even when no owner request is queued; never pulse a dead channel.
     try:idle=self.rpc.read(time.monotonic()+.01)
     except TimeoutError:idle=None
     if idle and 'id' in idle and 'method' in idle:
      approval_needed(idle)
      self.rpc.write({'id':idle['id'],'error':{'code':-32601,'message':self.state.chief_worker_error}})
      raise RuntimeError(self.state.chief_worker_error)
     self.pulse();event=self.spool.snapshot()
     if event['unresolved']:
      row=event['unresolved'][0]
      # Never send an unresolved row. Recover only a real exact existing final.
      self.spool.command({'action':'recover','relay_id':CHIEF_TARGET_ID,**{k:row[k] for k in ['request_id','payload_hash','target_chief_id']}})
      raw=self.rpc.call('thread/read',{'threadId':CHIEF_TARGET_ID,'includeTurns':True})
      snap={'thread':{'id':raw['thread']['id']},'turns':raw['thread']['turns']}
      from biggy_workspace.native_bridge import recovery_projection
      projection=recovery_projection(row,CHIEF_TARGET_ID,snap)
      if projection is None:raise RuntimeError('uncertain native delivery: owner reconciliation required; no resend')
      recovered=self.record(row,projection)
      with (self.root/'recovery-receipts.jsonl').open('a') as out:out.write(json.dumps({'request_id':row['request_id'],'payload_hash':row['payload_hash'],'native_turn_id':recovered['request']['native_turn_id'],'response_id':recovered['request']['response_id'],'native_send_count':0,'source':'actual_app_server_thread_read'})+'\n')
      continue
     with self.state.lock:
      self.state.chief_worker_error=None;self.state.chief_product_transport={'ready':True}
     if not event['requests']:
      with self.state.chief_events:self.state.chief_events.wait(timeout=.1)
      continue
     queued=event['requests'][0];frozen={k:queued[k] for k in ['request_id','payload_hash','target_chief_id']}
     prepared=self.spool.command({'action':'prepare','relay_id':CHIEF_TARGET_ID,**frozen})
     permit=str(uuid.uuid4())+'.response.json';self.spool.write(permit,{'ok':True,'result':prepared});owned=self.spool.consume(permit)['result']
     if not owned.get('send_allowed'):raise RuntimeError('no fresh once-only permit')
     row=owned['request'];started=time.time_ns();self.pulse('awaiting_reply');self.rpc.events.clear()
     turn=self.rpc.call('turn/start',{'threadId':CHIEF_TARGET_ID,'input':[{'type':'text','text':owned['prompt']}],'effort':'low'},10)['turn'];ident=turn['id'];items=[];done=None;first_output_ns=None;terminal_ns=None;end=time.monotonic()+60
     while time.monotonic()<end and not self.stop.is_set():
      self.pulse('awaiting_reply')
      try:msg=self.rpc.events.pop(0) if self.rpc.events else self.rpc.read(min(end,time.monotonic()+1))
      except TimeoutError:continue
      if 'id' in msg and 'method' in msg:
       self.rpc.on_request(msg);self.rpc.write({'id':msg['id'],'error':{'code':-32601,'message':'Owner approval required; bridge cannot authorize operation'}});raise RuntimeError(self.state.chief_worker_error)
      params=msg.get('params',{})
      if msg.get('method')=='item/agentMessage/delta' and first_output_ns is None:first_output_ns=time.time_ns()
      if params.get('threadId') not in (None,CHIEF_TARGET_ID) or params.get('turnId') not in (None,ident):continue
      if msg.get('method')=='item/completed':items.append(params['item'])
      if msg.get('method')=='turn/completed' and params['turn']['id']==ident:done=params['turn'];terminal_ns=time.time_ns();break
     if not done or done['status']!='completed':raise RuntimeError('native terminal failure or deadline; no resend')
     finals=[i for i in items if i.get('type')=='agentMessage' and i.get('phase')=='final_answer']
     inputs=[i for i in items if i.get('type')=='userMessage']
     if len(finals)!=1 or len(inputs)!=1:raise RuntimeError('genuine terminal input/final events missing')
     snapshot={'thread':{'id':CHIEF_TARGET_ID},'turns':[{'id':ident,'status':'completed','items':[inputs[0],finals[0]]}]}
     (self.root/'last-native-terminal.json').write_text(json.dumps(snapshot,indent=2))
     result=self.record(row,snapshot)
     with (self.root/'product-receipts.jsonl').open('a') as out:out.write(json.dumps({'request':frozen,'native_turn_id':ident,'response_id':finals[0]['id'],'reply':finals[0]['text'],'turn_start_ns':started,'first_output_ns':first_output_ns,'terminal_ns':terminal_ns,'product_reasoning_effort':'low','recorded_ns':time.time_ns(),'source':'actual_app_server_terminal_events'})+'\n')
   except Exception as e:
    if not self.stop.is_set():self.state.chief_worker_error=str(e);(self.root/'product-error.json').write_text(json.dumps({'error':str(e)}))
   finally:
    self.state.chief_product_transport={'ready':False};self.state.chief_worker_lease=None
    if self.rpc:self.rpc.close()
 def start(self):self.thread=threading.Thread(target=self.loop,daemon=True);self.thread.start()
 def close(self):
  self.stop.set()
  if self.rpc:self.rpc.close()
  self.thread.join(timeout=3)
  if self.thread.is_alive():raise RuntimeError('bridge cleanup incomplete; private spool remains owned')
  self.spool.close()
