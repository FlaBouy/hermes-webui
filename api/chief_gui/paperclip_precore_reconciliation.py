"""Exact reviewed pre-Core reconciliation. Never retries, approves or queues.
All facts are re-read by the existing authenticated gateway, never caller JSON.
"""
import copy,hashlib,json,time
REQUEST_ID='2b25d790-a546-4f65-9bb7-95cafd7332f5'
ROW_SHA='b831ec4bc20959eb2ddedce8427cdbef61a98d9e7f41d48f9e34b88e8ed972b3'
APPROVAL_SHA='49485b9152aff3b7df6693ad3c815ceca78a22da7bdca6edd32a01ee24bb1134'
ORIGINAL_SOURCES={'api/chief_gui/terminal_unknown.py': 'b845f6ea9387c4e7c70fd5a7905532c21ffc6228ccbac2489058c200794a4a53', 'api/chief_gui/local_runtime.py': '92909e18a6b343343feeb214e2f673c25ff834c0bb4e097bc2fcdf042efaa0de', 'api/chief_gui/gui_relay.py': '766b83059935fe9c7bbeee4d9e6118f492d7138552d7ef58294c3936a1b72f3d'}
CANONICAL_ID='armory-production-acceptance-20261025'
WORKER_ID='paperclip-binding-t_e87709d4-20261029'
SCHEMA='chief.reviewed-approval-present-precore.v1'
def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,allow_nan=False).encode()).hexdigest()
def build_proof(row,state,worker,current_job):
 if not isinstance(row,dict)or digest(row)!=ROW_SHA:raise ValueError('Exact original row changed')
 receipt=row.get('receipt')or{};action=row.get('owner_action')or{}
 if (action.get('request_id')!=REQUEST_ID or row.get('job')is not None or row.get('send_fence') or row.get('core_binding') or row.get('core_qualification') or row.get('core_grant') or receipt.get('request_id')!=REQUEST_ID or receipt.get('accepted')is not False or receipt.get('outcome')!='unknown' or receipt.get('capability_gap')!='exact_owner_approval_unknown_no_retry' or current_job and current_job.get('request_id')==REQUEST_ID):raise ValueError('Pre-Core/prequeue exclusion not established')
 approval=(state.get('independent_transport_approvals')or{}).get(REQUEST_ID)
 if (state.get('id')!=CANONICAL_ID or not isinstance(approval,dict)or digest(approval)!=APPROVAL_SHA or approval.get('request_id')!=REQUEST_ID or approval.get('input_sha256')!=hashlib.sha256(action['text'].encode()).hexdigest() or approval.get('execution_authorized')is not False or approval.get('normal_gates_required')is not True or approval.get('dependent_replay_permitted')is not False):raise ValueError('Exact non-execution canonical approval not established')
 if worker.get('id')!=WORKER_ID or worker.get('phase')!='request' or worker.get('revision')!=1 or worker.get('operations')!={}:raise ValueError('Current worker request changed; hold')
 return {'schema':SCHEMA,'request_id':REQUEST_ID,'original_row_hash':ROW_SHA,'validated':True,'core_started':False,'queue_entered':False,'canonical_approval_present':True,'canonical_approval_sha256':APPROVAL_SHA,'canonical_id':CANONICAL_ID,'canonical_revision':state['revision'],'worker_request_id':WORKER_ID,'worker_request_revision':1,'original_source_hashes':copy.deepcopy(ORIGINAL_SOURCES),'recorded_at_ms':int(time.time()*1000),'retry_permitted':False,'delivery_status':'not_dispatched','work_status':'unconfirmed','original_approval_outcome':'unknown','reason':'reviewed_exact_approval_exception_returned_before_Core_and_queue; original receipt/challenge remain non-replayable'}
def stored_proof_valid(row):
 if not isinstance(row,dict):return False
 proof=row.get('not_dispatched_evidence');original={k:v for k,v in row.items()if k!='not_dispatched_evidence'}
 return bool(isinstance(proof,dict)and proof.get('schema')==SCHEMA and proof.get('request_id')==REQUEST_ID and proof.get('original_row_hash')==ROW_SHA and digest(original)==ROW_SHA and proof.get('validated')is True and proof.get('core_started')is False and proof.get('queue_entered')is False and proof.get('canonical_approval_present')is True and proof.get('canonical_approval_sha256')==APPROVAL_SHA and proof.get('original_source_hashes')==ORIGINAL_SOURCES and proof.get('retry_permitted')is False and proof.get('delivery_status')=='not_dispatched')
def append_proof(relay,request_id):
 if request_id!=REQUEST_ID:raise ValueError('Wrong reviewed request')
 from api.chief_agent_operations.canonical_fence import read_existing_request
 with relay.lock:
  row=relay.receipts.get(REQUEST_ID)
  if stored_proof_valid(row):return copy.deepcopy(row['not_dispatched_evidence'])
  proof=build_proof(row,read_existing_request(CANONICAL_ID),read_existing_request(WORKER_ID),relay.job)
  # Preserve the original receipt/outcome, frozen input and all existing fences.
  row['not_dispatched_evidence']=proof
  try:relay._persist()
  except Exception:
   del row['not_dispatched_evidence'];raise RuntimeError('Proof persistence uncertain; no replay')
  return copy.deepcopy(proof)
