import sys,tempfile,pathlib,json,shutil,uuid,importlib.util,hashlib
sys.path.insert(0,'/Users/rick/hermes-webui/work/opencode-live-harness/app')
from api import opencode_recovery as new, opencode_transport as transport
from api.opencode_start_fence import StartFence
spec=importlib.util.spec_from_file_location('old_recovery','/Users/rick/hermes-webui/api/opencode_recovery.py')
old=importlib.util.module_from_spec(spec); spec.loader.exec_module(old)
class Native:
 busy=True
 def __init__(self,**kwargs):pass
 def request(self,method,path,body=None):
  if path.endswith('/children'):return []
  if path.endswith('/message'):
   m=[{'info':{'id':'u','role':'user'},'parts':[]}]
   if not Native.busy:m.append({'info':{'id':'a','role':'assistant','parentID':'u','time':{'completed':1}},'parts':[{'type':'text','text':'Synthetic result'}]})
   return m
  if path=='/session/status':return {'native':{'type':'busy'}} if Native.busy else {}
  raise RuntimeError(path)
 def close(self):pass
with tempfile.TemporaryDirectory() as tmp:
 root=pathlib.Path(tmp); records=root/'recovery'; records.mkdir(); fence=StartFence(root/'admission.db')
 new._directory=lambda profile:records; old._directory=lambda profile:records; transport.OpenCodeProcess=Native
 new._restore_history=lambda row,evidence:None
 new._settle_saved_request=lambda profile,row:fence.settle(profile,row['request_id'],row['stream_id'],True)
 request=str(uuid.uuid4()); profile='test'; sid='conversation'; stream='stream'; fence.prepare(profile,sid,request,'a'*64);fence.start(profile,sid,request,'a'*64,stream)
 assert new.reserve(profile,sid,stream,'/synthetic',request);new.update(profile,stream,session_id=sid,native_id='native',settings={'profile_home':'/synthetic'},before=[]);new.worker_finished(stream)
 # Test-only admission barrier models quiescence; it is not a product feature.
 admission_paused=True
 def attempt_start():
  if admission_paused: raise RuntimeError('test admissions paused')
 try:attempt_start();raise AssertionError('admission not blocked')
 except RuntimeError:pass
 snapshot=root/'preserved';shutil.copytree(records,snapshot);shutil.copy2(root/'admission.db',root/'admission-preserved.db')
 active=next(snapshot.glob('sessions/*/active.json')); snapshot_hash=hashlib.sha256(active.read_bytes()).hexdigest()
 assert new.status(profile,sid)['held'] and not old.status(profile)['held']
 assert new.reconcile(profile,session_id=sid)['held'] and fence.observe(profile,request)['state']=='started'
 assert active.exists() and next(records.glob('sessions/*/active.json')).exists()
 # Simulated terminal native evidence; candidate reconciliation settles the real test fence.
 Native.busy=False; result=new.reconcile(profile,session_id=sid)
 assert not result['held'] and fence.observe(profile,request)['state']=='settled'
 assert not list(records.glob('sessions/*/active.json')) and list(records.glob('sessions/*/resolved-*.json'))
 assert not old.status(profile)['held'] and active.exists()
 print(json.dumps({'test_admission_barrier':'paused','preserved_active_sha256':snapshot_hash,'old_reader_before_reconcile':'incorrectly_free','candidate_while_busy':'held','fence_while_busy':'started','candidate_after_terminal':'cleared','fence_after_terminal':'settled','resolved_record_preserved':True,'preserved_snapshot_exists':True,'old_reader_after_reconcile':'free','native':'simulated','history_restore':'mocked'},indent=2))
