"""Trace the already-delivered question. Never submit or retry a message."""
import json,urllib.request,time,hashlib
from pathlib import Path
origin='http://127.0.0.1:8790';room='212320ea54408196a7cdc61cb03f148a'
rid='4fa6d524-b3cf-4da9-a469-820e12209409'
owner_id=room+'~'+room+'~CalpicoMessage~Sentinel_cc4857501a6c8191b51dabf11eda18b6'
req=urllib.request.Request(origin+'/api/chief-gui/read',data=json.dumps({'schema':'chief.gui-relay.v1','room':room}).encode(),
 headers={'Origin':origin,'Content-Type':'application/json'},method='POST')
with urllib.request.urlopen(req,timeout=12) as response:raw=response.read(1_000_000)
data=json.loads(raw);rows=data.get('messages',[]);index=next((i for i,row in enumerate(rows) if row.get('id')==owner_id),None)
after=rows[index+1:] if index is not None else []
job=data.get('job')or{}
out={'request_id':rid,'observed_at_ms':int(time.time()*1000),'gateway_response_sha256':hashlib.sha256(raw).hexdigest(),
 'connection':data.get('connection'),'connection_verified':data.get('connection_verified'),'snapshot_fresh':data.get('snapshot_fresh'),
 'owner_anchor_present':index is not None,'intervening_owner_messages':sum(r.get('speaker')=='Rick' for r in after),
 'following_observed_messages':after[:12],'current_job_request_id':job.get('request_id'),'current_job_phase':job.get('phase'),
 'same_request_completion_receipt':job.get('completion_receipt') if job.get('request_id')==rid else None,
 'following_rows_are_observations_not_native_parent_linkage':True,'new_submission':False}
stage=Path('/Users/rick/hermes-webui/work/chief-memory-release-20261025')
target=stage/('qualification-read-'+str(out['observed_at_ms'])+'.json');target.write_text(json.dumps(out,indent=2,ensure_ascii=False))
print(json.dumps({'path':str(target),'following_count':len(after),'intervening_owner_messages':out['intervening_owner_messages'],
 'chief_rows':[dict(id=r.get('id'),text=r.get('text','')[:600]) for r in after if r.get('speaker')=='Chief'],
 'formal_completion':bool(out['same_request_completion_receipt'])},ensure_ascii=False))
