"""Finite offline observer. Output proposals cannot enter existing Brain admission."""
import base64,datetime,hashlib,json,sys
from pathlib import Path
BASE=Path(__file__).resolve().parent
TASKS={'BIGGY-TRAINING-TRANSPORT-20261115-SOL-03':'training','BIGGY-BRAIN-AUTHORITY-20261115-SOL-04':'brain'}
def require(ok,code):
 if not ok:raise ValueError(code)
def sha(b):return hashlib.sha256(b).hexdigest()
def evaluate(status,report,manifest,pins,*,observed_at,now):
 try:
  require(isinstance(status,dict) and isinstance(pins,dict),'malformed_record')
  tid=status.get('task_id');require(tid in TASKS,'foreign_task')
  p=pins[tid];require(0<=now-observed_at<=300,'stale_or_future_observation')
  require(status.get('state')=='VERIFIED' and status.get('terminal') is True and status.get('verified') is True,'nonverified_source_state')
  admission=status['admission_receipt'];c=status['continuity']['completion'];ack=status['continuity']['ack'];receipt=status['receipt']
  require(admission['task_id']==tid and admission['spec_sha256']==p['spec_sha256'] and receipt['spec_sha256']==p['spec_sha256']==c['spec_sha256']==ack['admission_sha256'],'spec_correlation')
  require(admission['coordinator_admission']['assignment_sha256']==p['assignment_sha256'],'work_assignment_correlation')
  raw=base64.b64decode(receipt['content_b64'],validate=True);result=json.loads(raw)
  require(sha(raw)==status['result_sha256']==receipt['content_sha256']==c['result_sha256']==p['result_sha256'],'result_hash')
  require(result['task_id']==tid and result['host_work_binding']==p['host_work_binding'],'work_binding')
  require(result['status']==c['outcome']=='staged_partial' and result['production_changed'] is False,'outcome_scope')
  require(status['result_message_id']==c['result_message_id']==p['result_message_id'] and status['turn_id']==c['native_turn_id']==p['native_turn_id'],'immutable_receipt_identity')
  require(receipt['task_id']==tid and receipt['target']['id']==tid and receipt['status']=='FOUND' and receipt['complete'] is True and receipt['truncated'] is False and receipt['verified_by_read'] is True,'destination_receipt')
  require(status['destination_message_id']==receipt['message_id']==p['destination_message_id'],'destination_identity')
  require(result['report_path']==p['report_path'] and sha(report)==c['report']['sha256']==p['report_sha256'],'report_correlation')
  require(sha(manifest)==p['manifest_sha256'],'manifest_correlation')
  require(c['source_docs']==p['source_docs'],'source_doc_correlation')
  require(p['artifact_inventory_verified'] is True and p['source_docs_verified'] is True,'missing_artifact_verification')
  # No guessed topic, project entitlement, renderer node, semantic edge or skill.
  key=sha((tid+status['result_message_id']+p['report_sha256']).encode())
  return {'schema':'biggy.artifact-observation.proposal.v1','proposal_id':key,'observed_at':datetime.datetime.fromtimestamp(observed_at,datetime.timezone.utc).isoformat(),'source_task':tid,'source_system':'Temporal','source_state':'VERIFIED','observed_kind':'artifact_verification','execution_outcome':'staged_partial','artifact_verified':True,'evidence':{k:p[k] for k in ['spec_sha256','assignment_sha256','host_work_binding','result_message_id','native_turn_id','destination_message_id','result_sha256','report_sha256','manifest_sha256','source_docs']},'source_observation_sha256':sha(json.dumps(status,sort_keys=True).encode()),'limitations':list(result['limitations'])+list(p['completion_limitations']),'mapping':'UNRESOLVED','topic_id':None,'node_ids':[],'renderer_admissible':False,'skill_qualification':False,'lesson_delivered':False,'action_success':False,'owner_approval':False,'publish':False}
 except (ValueError,KeyError,TypeError) as exc:
  return {'schema':'biggy.artifact-observation.refusal.v1','source_task':status.get('task_id') if isinstance(status,dict) else None,'artifact_verified':False,'reason':str(exc),'renderer_admissible':False,'owner_attention':False,'publish':False}
def main():
 pins=json.loads((BASE/'observer-pins.json').read_text());events=[]
 for tid,label in TASKS.items():
  folder=BASE/'live-observations'/label;status=json.loads((folder/'status.json').read_text());process=json.loads((folder/'process.json').read_text())
  observed=datetime.datetime.fromisoformat(process['final_wait']).timestamp()
  # Historical replay must be explicit; default never refreshes an old read.
  replay='--historical-replay' in sys.argv
  events.append(evaluate(status,(folder/'canonical-report.md').read_bytes(),(folder/('MANIFEST.sha256' if label=='training' else 'manifest.json')).read_bytes(),pins,observed_at=observed,now=observed if replay else datetime.datetime.now(datetime.timezone.utc).timestamp()))
 print(json.dumps({'mode':'historical_replay_not_current' if replay else 'freshness_checked_pinned_live_read','proposals':events},indent=2))
if __name__=='__main__':main()
