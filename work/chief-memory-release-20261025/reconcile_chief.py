import json,urllib.request,urllib.error,datetime
from pathlib import Path
stage=Path('/Users/rick/hermes-webui/work/chief-memory-release-20261025')
rid='bb9cb617-90d3-4e20-92df-eaa6e3e8b07e';root='http://127.0.0.1:8790'
out={'request_id':rid,'attempted_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),
     'operation':'reconcile_existing_prequeue_receipt_only','resend':False,'submission':'attempting'}
target=stage/'chief-reconciliation-attempt.json'
assert not target.exists(),'Existing attempt must be traced, not repeated'
target.write_text(json.dumps(out,indent=2))
req=urllib.request.Request(root+'/api/chief-gui/reconcile-prequeue',
 data=json.dumps({'request_id':rid}).encode(),headers={'Origin':root,'Content-Type':'application/json'},method='POST')
try:
 with urllib.request.urlopen(req,timeout=12) as response:out.update(http=response.status,result=json.loads(response.read(65536)),submission='responded')
except urllib.error.HTTPError as error:
 out.update(http=error.code,result=json.loads(error.read(65536)),submission='responded')
except Exception as error:out.update(error_type=type(error).__name__,submission='uncertain_do_not_repeat')
target.write_text(json.dumps(out,indent=2));print(json.dumps(out,indent=2))
