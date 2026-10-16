"""One historical prequeue identity-conflict proof. No import I/O or replay."""
import copy,hashlib,json,time
REQUEST_ID = 'bb9cb617-90d3-4e20-92df-eaa6e3e8b07e'
PRIOR_REQUEST_ID = '823f126e-056d-4bdf-a660-07119ffca71b'
ROW_HASH = '5527a15e2013b67c46ee7478d319cab72fab19e5210eb5665bde51d31d4900a1'
PRIOR_ROW_HASH = '7cc0bc429f11057832111af3845fb7a24cccd633b15df2de93ce3c9efbf52754'
PRIOR_JOB_HASH = '95ac8c84b43ebf027b7477a3d8190eac105b4c170ac25c0cac3fc1f59e0e5d02'
GUI_OWNER_HASH = '75709d5f7e07f02961bdf358a4e1b04a81f34fb08b3be3d6f57b94ef2f97f50a'
ORIGINAL_SOURCE_HASHES = {'api/chief_gui/local_runtime.py': 'cc13cae01ab12824b5b0d1cf6037cd8a3ef89d26e6a995394a2c3a3d3141c2eb', 'api/chief_gui/gui_relay.py': '766b83059935fe9c7bbeee4d9e6118f492d7138552d7ef58294c3936a1b72f3d'}

SCHEMA='chief.historical-prequeue-proof.v1'
def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,allow_nan=False).encode()).hexdigest()
def proven_not_dispatched(row):
    if not isinstance(row,dict):return False
    proof=row.get('not_dispatched_evidence');original={k:v for k,v in row.items() if k!='not_dispatched_evidence'}
    return bool(isinstance(proof,dict) and proof.get('schema')==SCHEMA and proof.get('request_id')==REQUEST_ID
        and proof.get('validated')is True and proof.get('original_row_hash')==ROW_HASH and digest(original)==ROW_HASH
        and proof.get('original_source_hashes')==ORIGINAL_SOURCE_HASHES and proof.get('queue_entered')is False)
def append_exact_proof(relay,request_id):
    # Caller: existing owner+CSRF gateway. No caller-supplied proof, scope, hashes or text.
    if request_id!=REQUEST_ID:raise ValueError('Historical request is not allowlisted')
    with relay.lock:
        row=relay.receipts.get(REQUEST_ID)
        if proven_not_dispatched(row):return copy.deepcopy(row['not_dispatched_evidence'])
        if (not row or digest(row)!=ROW_HASH or digest(relay.receipts.get(PRIOR_REQUEST_ID))!=PRIOR_ROW_HASH
            or digest(relay.job)!=PRIOR_JOB_HASH or digest(relay.gui_owner)!=GUI_OWNER_HASH
            or row.get('job') is not None or row.get('send_fence')is not True
            or not isinstance(relay.gui_owner,tuple)):
            raise ValueError('Historical evidence changed; request remains locked')
        if relay.gui_owner==(relay.gui_origin,str(row['owner_scope'])):raise ValueError('No prequeue owner conflict')
        # Source/version hashes bind the reviewed original branch: identity check precedes every queue operation.
        proof={'schema':SCHEMA,'request_id':REQUEST_ID,'validated':True,'queue_entered':False,
            'original_row_hash':ROW_HASH,'original_source_hashes':copy.deepcopy(ORIGINAL_SOURCE_HASHES),
            'prior_request_id':PRIOR_REQUEST_ID,'prior_job_hash':PRIOR_JOB_HASH,'prior_archive_hash':PRIOR_ROW_HASH,
            'prior_gui_binding_hash':GUI_OWNER_HASH,'recorded_at_ms':int(time.time()*1000),
            'reason':'reviewed_owner_identity_conflict_before_queue','delivery_status':'not_dispatched','work_status':'unconfirmed'}
        row['not_dispatched_evidence']=proof
        try:relay._persist()
        except Exception:
            del row['not_dispatched_evidence'];raise RuntimeError('Historical proof persistence failed; request remains locked')
        return copy.deepcopy(proof)
